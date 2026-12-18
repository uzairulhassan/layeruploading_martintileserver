"""Authorize and meter external map share tile requests (``/m/<token>/...``)."""
from __future__ import annotations

import re

from apps.layers.share_policy import check_link_status

from .models import MapLayer, MapShareLink

# Keep in sync with geo-infra/nginx/templates/geolayers.conf.template
MAP_SHARE_TILE_RE = re.compile(
    r"^/m/(?P<token>[A-Za-z0-9_-]+)/(?P<table>layer_[0-9a-f]{32})/\d+/\d+/\d+\.pbf$"
)


def check_map_share_link(token: str) -> tuple[MapShareLink | None, str]:
    """Return ``(link, "")`` when usable, else ``(None|link, deny_code)``."""
    link = MapShareLink.objects.select_related("map").filter(token=token).first()
    return check_link_status(link)


def map_share_allows_table(link: MapShareLink, table: str) -> bool:
    """True when ``table`` is currently on the map and visible in the composition.

    External Map URLs only expose visible layers. Hidden layers are omitted from
    the public style and must not be fetchable by crafting a tile URL.
    """
    return MapLayer.objects.filter(
        map_id=link.map_id,
        layer__table_name=table,
        visible=True,
    ).exists()
