"""A short fingerprint of everything the map builder draws for one map."""
from __future__ import annotations

import hashlib
import json

from .access import viewable_map_layers
from .models import MapProject


def map_revision(map_project: MapProject) -> str:
    available = set(viewable_map_layers(map_project).values_list("id", flat=True))
    rows = [
        [
            ml.id, ml.order, ml.visible, ml.show_labels, ml.show_icons, ml.opacity, ml.style_override,
            str(ml.layer_id), ml.layer.updated_at.isoformat(), ml.id in available,
        ]
        for ml in map_project.map_layers.select_related("layer").order_by("id")
    ]
    shares = list(map_project.shares.order_by("id").values_list("shared_with_id", "permission"))
    payload = [
        map_project.name, map_project.basemap_style, map_project.center_lng, map_project.center_lat,
        map_project.zoom, rows, shares,
    ]
    return hashlib.sha256(json.dumps(payload, default=str).encode("utf-8")).hexdigest()[:16]
