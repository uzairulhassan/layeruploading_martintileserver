"""Tile authorization for the shared Nginx (``auth_request``).

Nginx on :8081 asks ``validate_tile_request`` before serving these tile URLs:

* ``/tiles/geolayers_tile/{z}/{x}/{y}?layer=layer_<hex>``: the in-app map builder.
  Allowed for the layer owner, users it is shared with, users with an in-app
  share of a map that still carries it, and superusers (session or Bearer JWT).
* ``/s/<token>/<layer_id>/{z}/{x}/{y}.pbf``: share link tiles. The layer must be
  the link's layer, or a layer the link's map currently publishes.

On success Django returns 204 plus ``X-Tile-Layer: <table>``, and Nginx proxies
to Martin with *that* table. The client never names a table for share tiles.
Refusals return 401/403 with ``X-Tile-Deny-Reason``, which Nginx turns into
404 / 410 / 403 for share links.
"""
from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.http import HttpResponse
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.maps.access import publishable_map_layers, user_sees_layer_through_map_share
from apps.shares.models import ShareLink
from apps.shares.policy import check_link_status, record_usage

from .models import LayerInfo, LayerShare

logger = logging.getLogger(__name__)

# Keep in sync with geo_infra/nginx/templates/geolayers.conf.template
SHARE_TILE_RE = re.compile(
    r"^/s/(?P<token>[A-Za-z0-9_-]+)/(?P<layer>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
    r"/\d+/\d+/\d+\.pbf$"
)
APP_TILE_RE = re.compile(r"^/tiles/(?P<source>[A-Za-z0-9_]+)/\d+/\d+/\d+(?:\.pbf|\.mvt)?$")
LAYER_TABLE_RE = re.compile(r"^layer_[0-9a-f]{32}$")


@dataclass(frozen=True)
class TileDecision:
    status: int  # 204 allow, 401 sign-in required, 403 refused
    reason: str = ""  # X-Tile-Deny-Reason
    layer_table: str = ""  # X-Tile-Layer (only when allowed)
    token_label: str = "-"  # logged by Nginx as tile_token=...


def share_tile_table(link: ShareLink, layer_id: uuid.UUID) -> str | None:
    """PostGIS table of ``layer_id`` when ``link`` exposes it, else ``None``."""
    if link.layer_id:
        return link.layer.table_name if link.layer_id == layer_id else None
    map_layer = (
        publishable_map_layers(link.map, include_hidden=link.editable).filter(layer_id=layer_id).first()
    )
    return map_layer.layer.table_name if map_layer else None


def _authorize_share_tile(token: str, layer_id: str) -> TileDecision:
    link = ShareLink.objects.select_related("layer", "map").filter(token=token).first()
    # Log the link's id, never any part of the secret token.
    label = f"link:{str(link.pk)[:8]}" if link else "-"
    deny = check_link_status(link)
    if deny:
        return TileDecision(403, deny, token_label=label)
    table = share_tile_table(link, uuid.UUID(layer_id))
    if table is None:
        return TileDecision(403, "forbidden", token_label=label)
    record_usage(link)
    return TileDecision(204, layer_table=table, token_label=label)


def _request_user(request):
    """Session user, else a valid ``Authorization: Bearer <JWT>`` user, else None."""
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return user
    try:
        from rest_framework_simplejwt.authentication import JWTAuthentication

        result = JWTAuthentication().authenticate(request)
    except Exception:
        return None
    return result[0] if result else None


def user_can_view_layer(user, layer: LayerInfo) -> bool:
    """True when the signed-in user may load this layer's app tiles."""
    if not user.is_active:
        return False
    if user.is_superuser or layer.owner_id == user.id:
        return True
    if LayerShare.objects.filter(layer=layer, shared_with=user).exists():
        return True
    return user_sees_layer_through_map_share(user, layer)


def authorize_tile_request(request, original_uri: str) -> TileDecision:
    parts = urlsplit(original_uri or "")

    share = SHARE_TILE_RE.match(parts.path)
    if share:
        return _authorize_share_tile(share.group("token"), share.group("layer"))

    app_tile = APP_TILE_RE.match(parts.path)
    if not app_tile or app_tile.group("source") != settings.MARTIN_LAYER_FUNCTION:
        return TileDecision(403, "malformed")

    table = (parse_qs(parts.query).get("layer") or [""])[0]
    if not LAYER_TABLE_RE.match(table):
        return TileDecision(403, "malformed")

    user = _request_user(request)
    if user is None:
        return TileDecision(401, "login_required")

    layer = LayerInfo.objects.filter(table_name=table).first()
    if layer is None or not user_can_view_layer(user, layer):
        return TileDecision(403, "forbidden", token_label="session")
    return TileDecision(204, layer_table=layer.table_name, token_label="session")


def _shared_secret_ok(request) -> bool:
    expected = getattr(settings, "TILE_AUTH_SHARED_SECRET", "") or ""
    if not expected:
        return bool(settings.DEBUG)
    return constant_time_compare(request.headers.get("X-Tile-Auth-Secret", ""), expected)


@never_cache
@require_GET
def validate_tile_request(request):
    """Nginx ``auth_request`` target. 204 allow / 401 sign-in required / 403 refused."""
    if not _shared_secret_ok(request):
        logger.warning("Tile auth called without a valid shared secret from %s", request.META.get("REMOTE_ADDR"))
        return HttpResponse(status=403, content_type="text/plain")

    decision = authorize_tile_request(request, request.headers.get("X-Original-URI", ""))
    # These are Nginx subrequests. DEBUG's branded HTML pages would discard the deny header.
    response = HttpResponse(status=decision.status, content_type="text/plain")
    response["X-Tile-Token-Id"] = decision.token_label
    if decision.layer_table:
        response["X-Tile-Layer"] = decision.layer_table
    if decision.reason:
        response["X-Tile-Deny-Reason"] = decision.reason
    return response
