"""The share document served at ``/s/<token>``: a MapLibre style.

Layer links and map links return the same shape. ``metadata["geolayers:layers"]``
lists every layer the link exposes with its display state and what can be
switched; each drawn layer carries ``geolayers:layer_id`` / ``geolayers:role``.
The document is rebuilt on every request, so edits in GeoLayers are live, and
``geolayers:revision`` (also the ETag) changes whenever anything visible changes.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable

from apps.layers.models import LayerInfo
from apps.layers.share_style import (
    MAPLIBRE_GLYPHS,
    build_layer_paint_layers,
    build_style_legend,
    effective_opacity,
    layer_capabilities,
)
from apps.maps.access import publishable_map_layers

from .models import ShareLink

_BASEMAP_SOURCE_ID = "basemap-osm"
_BASEMAP_LAYER = {
    "id": "basemap-osm",
    "type": "raster",
    "source": _BASEMAP_SOURCE_ID,
    "metadata": {"geolayers:role": "basemap"},
}
_BASEMAP_SOURCE = {
    "type": "raster",
    "tiles": [
        "https://a.tile.openstreetmap.org/{z}/{x}/{y}.png",
        "https://b.tile.openstreetmap.org/{z}/{x}/{y}.png",
        "https://c.tile.openstreetmap.org/{z}/{x}/{y}.png",
    ],
    "tileSize": 256,
    "attribution": "&copy; OpenStreetMap contributors",
}

# Matches the create-map defaults in GeoLayers (map_list.js).
_DEFAULT_MAP_VIEW = (0.0, 0.0, 2.0)


def viewport_from_bounds(bounds: object) -> dict | None:
    """``center`` / ``zoom`` / normalized ``bounds`` from an EPSG:4326 extent."""
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
        return None
    try:
        minx, miny, maxx, maxy = (float(v) for v in bounds)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (minx, miny, maxx, maxy)) or maxx <= minx or maxy <= miny:
        return None
    span = max(maxx - minx, (maxy - miny) * 1.25, 1e-6)
    zoom = float(max(1, min(14, math.floor(math.log2(360.0 / span)))))
    return {
        "center": [round((minx + maxx) / 2.0, 6), round((miny + maxy) / 2.0, 6)],
        "zoom": zoom,
        "bounds": [minx, miny, maxx, maxy],
    }


def _union_bounds(bounds_list) -> list[float] | None:
    boxes = []
    for raw in bounds_list:
        view = viewport_from_bounds(raw)
        if view:
            boxes.append(view["bounds"])
    if not boxes:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def basemap_hint(basemap_style: str) -> str:
    """GeoTrak Maps has Streets and Satellite; map the GeoLayers basemap onto them."""
    return "satellite" if "satellite" in (basemap_style or "") else "streets"


def _entries(link: ShareLink) -> list[dict]:
    """``[{layer, display, opacity, style_override, order}]`` exposed by ``link``."""
    if link.layer_id:
        return [
            {
                "layer": link.layer,
                "display": {"visible": True, "show_labels": link.show_labels, "show_icons": link.show_icons},
                "opacity": None,
                "style_override": None,
                "order": 0,
            }
        ]
    return [
        {
            "layer": ml.layer,
            "display": {"visible": ml.visible, "show_labels": ml.show_labels, "show_icons": ml.show_icons},
            "opacity": ml.opacity,
            "style_override": ml.style_override,
            "order": ml.order,
        }
        for ml in publishable_map_layers(link.map, include_hidden=link.editable)
    ]


def _layer_meta(layer: LayerInfo, entry: dict, style: dict, ids: list[str]) -> dict:
    label_config = layer.label_config or {}
    display = entry["display"]
    meta = {
        "id": str(layer.id),
        "name": layer.name,
        "geometry_type": layer.geometry_type or "",
        "order": entry["order"],
        **display,
        "opacity": entry["opacity"],
        "effective_opacity": effective_opacity(entry["opacity"], layer.style),
        **layer_capabilities(layer, style, label_config),
        "label_field": (label_config.get("field") or "").strip(),
        "attribute_schema": layer.attribute_schema or [],
        "bounds": layer.bounds,
        "style_layer_ids": ids,
    }
    legend = build_style_legend(style, title=layer.name, geometry_type=layer.geometry_type or "")
    if legend:
        meta["legend"] = legend
    return meta


def build_share_document(link: ShareLink, *, tiles_url_for_layer: Callable[[str], str]) -> dict:
    """Return the style document for ``link``. ``tiles_url_for_layer(layer_id)`` gives the XYZ template."""
    sources: dict = {_BASEMAP_SOURCE_ID: dict(_BASEMAP_SOURCE)}
    style_layers: list[dict] = [dict(_BASEMAP_LAYER)]
    layer_meta: list[dict] = []
    required_icons: list[str] = []
    needs_glyphs = False

    for entry in _entries(link):
        layer = entry["layer"]
        layer_id = str(layer.id)
        source_id = f"layer-{layer_id}"
        sources[source_id] = {
            "type": "vector",
            "tiles": [tiles_url_for_layer(layer_id)],
            "minzoom": 0,
            "maxzoom": 22,
        }
        override = entry["style_override"] or {}
        paint_layers, layer_needs_glyphs, layer_icons = build_layer_paint_layers(
            layer=layer,
            source_id=source_id,
            style=override,
            opacity=entry["opacity"],
            display=entry["display"],
        )
        style_layers.extend(paint_layers)
        needs_glyphs = needs_glyphs or layer_needs_glyphs
        for icon in layer_icons:
            if icon not in required_icons:
                required_icons.append(icon)
        merged_style = {**(layer.style or {}), **override}
        layer_meta.append(_layer_meta(layer, entry, merged_style, [spec["id"] for spec in paint_layers]))

    bounds = _union_bounds(meta["bounds"] for meta in layer_meta)
    data_view = viewport_from_bounds(bounds) if bounds else None
    target = link.target
    if link.map_id:
        saved = (target.center_lng, target.center_lat, target.zoom) != _DEFAULT_MAP_VIEW
        basemap = basemap_hint(target.basemap_style)
    else:
        saved = False
        basemap = "streets"
    if saved:
        viewport = {"center": [target.center_lng, target.center_lat], "zoom": target.zoom, "saved": True}
    elif data_view:
        viewport = {"center": data_view["center"], "zoom": data_view["zoom"], "saved": False}
    else:
        viewport = {"center": [0.0, 0.0], "zoom": 2.0, "saved": False}

    metadata = {
        "geolayers:kind": link.kind,
        "geolayers:editable": link.editable,
        "geolayers:basemap": basemap,
        "geolayers:viewport": viewport,
        "geolayers:bounds": bounds,
        "geolayers:layers": layer_meta,
        "geolayers:required_icons": required_icons,
    }
    doc = {
        "version": 8,
        "name": link.target_name,
        "center": viewport["center"],
        "zoom": viewport["zoom"],
        "metadata": metadata,
        "sources": sources,
        "layers": style_layers,
    }
    if needs_glyphs:
        doc["glyphs"] = MAPLIBRE_GLYPHS
    metadata["geolayers:revision"] = document_revision(doc)
    return doc


def document_revision(doc: dict) -> str:
    payload = json.dumps(doc, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
