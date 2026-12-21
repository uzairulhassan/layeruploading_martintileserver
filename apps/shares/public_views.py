"""Public share endpoints: ``/s/<token>`` (document) and ``/s/<token>/display`` (switches).

Tiles (``/s/<token>/<layer_id>/{z}/{x}/{y}.pbf``) never reach these views: Nginx
asks ``tiles-auth/validate/`` and then fetches the tile from Martin.

No cookies are used here, so CORS is open to any origin. The edit key in the
``X-GeoLayers-Edit-Key`` header is the only credential that can change anything.
"""
from __future__ import annotations

import json

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from .display import DisplayError, apply_display_changes, display_state
from .models import ShareLink
from .policy import DENY_MESSAGE, DENY_STATUS, check_link_status, edit_key_matches
from .style import build_share_document

EDIT_KEY_HEADER = "X-GeoLayers-Edit-Key"


def _cors(response: HttpResponse, *, methods: str = "GET, OPTIONS") -> HttpResponse:
    response["Access-Control-Allow-Origin"] = "*"
    response["Access-Control-Allow-Methods"] = methods
    response["Access-Control-Allow-Headers"] = f"Content-Type, {EDIT_KEY_HEADER}"
    response["Access-Control-Max-Age"] = "600"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def _resolve(token: str) -> tuple[ShareLink | None, str]:
    link = ShareLink.objects.select_related("layer", "map").filter(token=token).first()
    return link, check_link_status(link)


def _deny(code: str, **cors) -> HttpResponse:
    response = JsonResponse({"detail": DENY_MESSAGE[code], "code": code}, status=DENY_STATUS[code])
    response["Cache-Control"] = "no-store"
    return _cors(response, **cors)


def _tiles_url(request, token: str, layer_id: str) -> str:
    return request.build_absolute_uri(f"/s/{token}/{layer_id}/") + "{z}/{x}/{y}.pbf"


def _document(request, link: ShareLink) -> dict:
    return build_share_document(link, tiles_url_for_layer=lambda layer_id: _tiles_url(request, link.token, layer_id))


def share_document(request, token):
    """The style document. ``no-cache`` + ETag: clients revalidate cheaply and see edits at once."""
    if request.method == "OPTIONS":
        return _cors(HttpResponse(status=204))
    if request.method != "GET":
        return _cors(HttpResponse(status=405))
    link, deny = _resolve(token)
    if deny:
        return _deny(deny)

    doc = _document(request, link)
    etag = f'"{doc["metadata"]["geolayers:revision"]}"'
    if request.headers.get("If-None-Match") == etag:
        response = HttpResponse(status=304)
    else:
        response = HttpResponse(json.dumps(doc, separators=(",", ":")), content_type="application/json")
    response["ETag"] = etag
    response["Cache-Control"] = "no-cache"
    return _cors(response)


def _remote_addr(request) -> str | None:
    return request.META.get("HTTP_X_REAL_IP") or request.META.get("REMOTE_ADDR") or None


def _rate_limited(link: ShareLink) -> bool:
    limit = int(getattr(settings, "SHARE_EDIT_RATE_PER_MINUTE", 120) or 0)
    if limit <= 0:
        return False
    key = f"share-edit:{link.pk}:{timezone.now():%Y%m%d%H%M}"
    cache.add(key, 0, timeout=90)
    try:
        return cache.incr(key) > limit
    except ValueError:
        return False


@csrf_exempt
def share_display(request, token):
    """GET: current switches (also verifies the key). PATCH: save switches."""
    methods = "GET, PATCH, OPTIONS"
    if request.method == "OPTIONS":
        return _cors(HttpResponse(status=204), methods=methods)
    if request.method not in ("GET", "PATCH"):
        return _cors(HttpResponse(status=405), methods=methods)

    link, deny = _resolve(token)
    if deny:
        return _deny(deny, methods=methods)
    if not edit_key_matches(link, request.headers.get(EDIT_KEY_HEADER, "")):
        response = JsonResponse(
            {"detail": "This edit key is missing, wrong or was replaced.", "code": "edit_key_invalid"}, status=403
        )
        response["Cache-Control"] = "no-store"
        return _cors(response, methods=methods)

    if request.method == "PATCH":
        if _rate_limited(link):
            response = JsonResponse({"detail": "Too many changes. Try again in a minute.", "code": "throttled"}, status=429)
            return _cors(response, methods=methods)
        try:
            payload = json.loads(request.body or b"{}")
            apply_display_changes(link, payload, remote_addr=_remote_addr(request))
        except json.JSONDecodeError:
            return _cors(JsonResponse({"detail": "Send JSON.", "code": "invalid_json"}, status=400), methods=methods)
        except DisplayError as exc:
            return _cors(JsonResponse({"detail": str(exc), "code": "invalid"}, status=400), methods=methods)

    response = JsonResponse(
        {
            "kind": link.kind,
            "revision": _document(request, link)["metadata"]["geolayers:revision"],
            "layers": display_state(link),
        }
    )
    response["Cache-Control"] = "no-store"
    return _cors(response, methods=methods)
