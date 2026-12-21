"""Build Mapbox Style Spec paint/layout for GeoLayers layers.

Single source of truth for:
* Layer URL ``/x/<token>/style.json``
* Map URL ``/m/<token>/style.json``
* In-app map builder via ``MapLayerSerializer.style_layers``

Style JSON (backward compatible)::

    {
      "color": "#0F2D53",
      "strokeColor": "#0a2140",
      "strokeWidth": 1,
      "opacity": 0.6,
      "useSourceColors": false,
      "colorBy": {
        "field": "<any attribute from this layer>",
        "default": "#888888",
        "categories": {"value_a": "#2563eb", "value_b": "#16a34a"}
      },
      "marker": {
        "type": "circle" | "icon",
        "size": 1.0,
        "icon": "gl-poi",
        "iconBy": {
          "field": "<any attribute from this layer>",
          "default": "gl-poi",
          "defaultSize": 1.0,
          "categories": {
            "value_a": {"icon": "gl-square", "size": 1.0},
            "value_b": {"icon": "gl-triangle", "size": 1.5}
          }
        }
      }
    }

Editor writes ``categories`` as ``{icon, size}``. Readers still accept legacy string
values (``"gl-square"`` to icon + ``marker.size`` / ``defaultSize``).

``marker.size`` scales density zoom curves for circles and for icons when Icon by is
off (same icon for all). With ``iconBy``, each category uses its own ``size``.
Lines/polygons use ``strokeWidth``.

Categorical colors become MapLibre ``match`` expressions. Point icons use
``symbol`` layers with SDF ``icon-image`` ids registered by GeoLayers clients
(``map_builder`` and ``geotrak-maps-component``).

Professional defaults (any layer, not dataset-specific):
* Icon markers are small unlabelled dots in the icon colour when zoomed out, and
  crossfade into the real icon (with its label) once the map is close enough to
  read its shape
* Circles and line widths scale with zoom (thin/small at city overview)
* Labels declutter (collision) and appear only once zoomed in enough to read them
"""
from __future__ import annotations

import math

from .models import LayerInfo

# Label fonts depend on which glyph server renders the style. A fontstack must exist
# on that server, and both stacks below cover Latin and Arabic.
# Share styles (MapLibre viewers): free public glyphs, no Mapbox token needed.
MAPLIBRE_GLYPHS = "https://demotiles.maplibre.org/font/{fontstack}/{range}.pbf"
MAPLIBRE_LABEL_FONT = ["Noto Sans Regular"]
# In-app map builder and style preview (Mapbox GL on Mapbox basemaps, Mapbox glyphs).
MAPBOX_LABEL_FONT = ["Open Sans Regular", "Arial Unicode MS Regular"]
_DEFAULT_COLOR = "#0F2D53"
_DEFAULT_STROKE = "#0a2140"
_SOURCE_ID = "geolayers"

# Labels are available from city overview; collision + small size keep them tidy.
_LABEL_MINZOOM = 9

_CIRCLE_RADIUS_CURVES = {
    "sparse": (8, 3.75, 11, 5.0, 14, 6.5, 16, 7.75),
    "medium": (8, 3.0, 11, 4.2, 14, 5.75, 16, 7.0),
    "dense": (8, 2.2, 11, 3.4, 14, 5.25, 16, 6.75),
    "very_dense": (8, 1.9, 11, 2.9, 14, 4.9, 16, 6.5),
}

# Icon markers are drawn as small dots when zoomed out and switch to the real icon
# once the map is close enough to read the shape. The switch is a one-zoom crossfade
# ending at this zoom; busier layers stay as dots longer.
_ICON_ZOOM = {"sparse": 14, "medium": 14, "dense": 15, "very_dense": 16}
_ICON_FADE_ZOOMS = 1
# Dot radius (px) while zoomed out, the same for every tier so overviews stay calm.
_DOT_RADIUS_CURVE = (8, 2.25, 11, 3.0, 14, 4.0)
# Icon scale of the 64px SDF bitmap, relative to the icon zoom: ~19px as it fades
# in, ~27px at the switch, ~45px four zooms closer.
_ICON_SIZE_STEPS = ((-_ICON_FADE_ZOOMS, 0.3), (0, 0.42), (2, 0.58), (4, 0.7))


def _zoom_interpolate(*stops: float) -> list:
    """Build MapLibre linear zoom interpolate from flat zoom/value pairs."""
    expr: list = ["interpolate", ["linear"], ["zoom"]]
    expr.extend(stops)
    return expr


# (max feature_count, tier, line_scale, point_opacity_far, point_opacity_near,
#  line_opacity, extra label minzoom). Generic tiers, never dataset-specific names.
_DENSITY_TIERS = (
    (100, "sparse", 1.2, 1.0, 1.0, 0.95, 0),
    (400, "medium", 0.85, 0.88, 0.95, 0.88, 1),
    (2000, "dense", 0.65, 0.48, 0.9, 0.8, 2),
    (None, "very_dense", 0.55, 0.4, 0.88, 0.75, 3),
)


def _density_profile(feature_count: object) -> dict:
    """Size, opacity and zoom thresholds for a layer, picked from its feature_count."""
    try:
        count = max(0, int(feature_count or 0))
    except (TypeError, ValueError):
        count = 0
    for limit, tier, line_scale, far, near, line_opacity, label_extra in _DENSITY_TIERS:
        if limit is None or count <= limit:
            break
    return {
        "tier": tier,
        "circle_radius": _zoom_interpolate(*_CIRCLE_RADIUS_CURVES[tier]),
        "icon_zoom": _ICON_ZOOM[tier],
        "line_scale": line_scale,
        "point_opacity_far": far,
        "point_opacity_near": near,
        "line_opacity": line_opacity,
        "label_minzoom": _LABEL_MINZOOM + label_extra,
    }


def _point_opacity_bounds(layer_opacity: object, density: dict) -> tuple[float, float]:
    """``(far, near)`` point opacity, capped by the layer's own opacity when set."""
    near = density["point_opacity_near"]
    far = density["point_opacity_far"]
    if layer_opacity is not None:
        try:
            cap = max(0.0, min(1.0, float(layer_opacity)))
        except (TypeError, ValueError):
            cap = near
        near = min(near, cap)
        far = min(far, cap)
    return round(far, 3), round(near, 3)


def _point_opacity_paint(layer_opacity: object, density: dict):
    """Softer at city overview for dense tiers; full (capped) strength when zoomed in."""
    far, near = _point_opacity_bounds(layer_opacity, density)
    if density["tier"] in ("sparse", "medium") or abs(near - far) < 0.02:
        return near
    return _zoom_interpolate(8, far, 11, round((far + near) / 2, 3), 14, near)


def _dot_opacity_paint(layer_opacity: object, density: dict):
    """Dot opacity: overview strength, then fade out as the icon fades in."""
    far, near = _point_opacity_bounds(layer_opacity, density)
    icon_zoom = density["icon_zoom"]
    return _zoom_interpolate(8, far, icon_zoom - _ICON_FADE_ZOOMS, near, icon_zoom, 0)


def _icon_opacity_paint(layer_opacity: object, density: dict):
    """Icon opacity: fade in over the switch window, then hold full (capped) strength."""
    _far, near = _point_opacity_bounds(layer_opacity, density)
    icon_zoom = density["icon_zoom"]
    return _zoom_interpolate(icon_zoom - _ICON_FADE_ZOOMS, 0, icon_zoom, near)


def _icon_size_curve(icon_zoom: int) -> list:
    stops: list[float] = []
    for offset, scale in _ICON_SIZE_STEPS:
        stops.extend([icon_zoom + offset, scale])
    return _zoom_interpolate(*stops)


# Built-in SDF icon ids. Keep aligned with static/js/geolayers_icons.js ICON_OPTIONS.
GEOLAYERS_ICON_IDS = (
    "gl-poi",
    "gl-station",
    "gl-underground",
    "gl-elevated",
    "gl-bus",
    "gl-metro",
    "gl-square",
    "gl-triangle",
    "gl-diamond",
)
_DEFAULT_ICON = "gl-poi"


def _as_dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _normalize_hex(value: object, fallback: str) -> str:
    text = str(value or "").strip()
    if len(text) == 7 and text.startswith("#"):
        try:
            int(text[1:], 16)
            return text
        except ValueError:
            return fallback
    return fallback


def _safe_icon_id(value: object, fallback: str = _DEFAULT_ICON) -> str:
    if isinstance(value, dict):
        value = value.get("icon")
    text = str(value or "").strip()
    return text if text in GEOLAYERS_ICON_IDS else fallback


def _clamp_marker_size(value: object, fallback: float = 1.0) -> float:
    try:
        scale = float(fallback if value is None else value)
    except (TypeError, ValueError):
        scale = float(fallback)
    return max(0.25, min(4.0, scale))


def _icon_category_spec(
    raw: object, *, default_icon: str = _DEFAULT_ICON, default_size: float = 1.0
) -> tuple[str, float]:
    """Normalize iconBy category values: legacy string or ``{icon, size}``."""
    if isinstance(raw, dict):
        return (
            _safe_icon_id(raw.get("icon"), default_icon),
            _clamp_marker_size(raw.get("size"), default_size),
        )
    return _safe_icon_id(raw, default_icon), _clamp_marker_size(default_size, 1.0)


def _match_expression(field: str, categories: dict, default, *, coerce_icon: bool = False):
    """Build ``["match", ["to-string", ["get", field]], key, val, ..., default]``.

    ``to-string`` keeps numeric MVT attributes comparable to string category keys.
    """
    field = (field or "").strip()
    if not field:
        return default
    expr: list = ["match", ["to-string", ["get", field]]]
    for raw_key, raw_val in (categories or {}).items():
        key = str(raw_key)
        if key == "":
            continue
        if coerce_icon:
            val = _safe_icon_id(raw_val)
        else:
            val = _normalize_hex(raw_val, str(default))
        expr.extend([key, val])
    if len(expr) == 2:
        return default
    expr.append(default)
    return expr


def _color_expression(style: dict, *, fallback: str, kml_column: str | None = None):
    """Resolve paint color: colorBy to KML source colour to fixed fallback."""
    color_by = _as_dict(style.get("colorBy"))
    field = (color_by.get("field") or "").strip()
    if field:
        default = _normalize_hex(color_by.get("default"), fallback)
        categories = _as_dict(color_by.get("categories"))
        return _match_expression(field, categories, default)
    if kml_column and style.get("useSourceColors"):
        return ["to-color", ["get", kml_column], fallback]
    return fallback


def _feature_width(style: dict, fallback: float):
    if style.get("useSourceColors"):
        return ["case", ["has", "kml_width"], ["to-number", ["get", "kml_width"]], fallback]
    return fallback


# (zoom, share of the authored width, minimum width) for line widths.
_LINE_WIDTH_STOPS = ((8, 0.45, 0.55), (11, 0.7, 0.85), (14, 0.9, 1.1), (16, 1.0, 0.0))


def _zoom_scaled_line_width(base_width: object, *, density_scale: float = 1.0):
    """Keep corridors tidy at city zoom; grow toward the authored width when close.

    ``base_width`` is a number or a per-feature expression (KML ``kml_width``).
    Mapbox only accepts ``zoom`` as the input of a top-level ``interpolate``, so a
    per-feature width is scaled inside each zoom stop rather than wrapped around it.
    """
    density_scale = max(0.35, float(density_scale or 1.0))
    expr: list = ["interpolate", ["linear"], ["zoom"]]
    for zoom, share, minimum in _LINE_WIDTH_STOPS:
        if isinstance(base_width, (int, float)):
            value = round(max(minimum, float(base_width) * density_scale * share), 2)
        else:
            value = ["max", minimum, ["*", base_width, round(density_scale * share, 4)]]
        expr.extend([zoom, value])
    return expr


def _label_text_size(label_config: dict):
    size = label_config.get("size") or 12
    try:
        size = float(size)
    except (TypeError, ValueError):
        size = 12.0
    return [
        "interpolate",
        ["linear"],
        ["zoom"],
        9,
        max(9.0, round(size * 0.72, 1)),
        12,
        max(10.0, round(size * 0.9, 1)),
        15,
        size,
        17,
        size + 1,
    ]


def _point_label_layout(
    *, label_field: str, label_config: dict, label_font: list[str], icon_zoom: int | None
) -> dict:
    """Point labels: try alternate anchors so names avoid markers and each other.

    With icon markers (``icon_zoom`` set) labels appear as the icon fades in, and the
    offset grows with the icon so the name keeps clear of it.
    """
    radial = 0.95
    if icon_zoom is not None:
        radial = _zoom_interpolate(icon_zoom - _ICON_FADE_ZOOMS, 0.95, icon_zoom, 1.35)
    return {
        "text-field": ["get", label_field],
        "text-size": _label_text_size(label_config),
        "text-font": label_font,
        "text-variable-anchor": [
            "top",
            "bottom",
            "left",
            "right",
            "top-left",
            "top-right",
            "bottom-left",
            "bottom-right",
        ],
        "text-radial-offset": radial,
        "text-justify": "auto",
        "text-max-width": 9,
        "text-optional": True,
        "text-allow-overlap": False,
        "text-ignore-placement": False,
        "text-padding": 6,
        "symbol-z-order": "viewport-y",
    }


def _line_label_layout(*, label_field: str, label_config: dict, label_font: list[str]) -> dict:
    """Line labels follow the path and space out so they do not stack."""
    return {
        "symbol-placement": "line",
        "symbol-spacing": 280,
        "text-field": ["get", label_field],
        "text-size": _label_text_size(label_config),
        "text-font": label_font,
        "text-rotation-alignment": "map",
        "text-pitch-alignment": "viewport",
        "text-max-angle": 25,
        "text-keep-upright": True,
        "text-max-width": 12,
        "text-optional": True,
        "text-allow-overlap": False,
        "text-ignore-placement": False,
        "text-padding": 10,
    }


def _fill_label_layout(*, label_field: str, label_config: dict, label_font: list[str]) -> dict:
    """Polygon labels sit in free space around the feature center."""
    return {
        "text-field": ["get", label_field],
        "text-size": _label_text_size(label_config),
        "text-font": label_font,
        "text-variable-anchor": ["center", "top", "bottom", "left", "right"],
        "text-radial-offset": 0.4,
        "text-justify": "auto",
        "text-max-width": 10,
        "text-optional": True,
        "text-allow-overlap": False,
        "text-ignore-placement": False,
        "text-padding": 8,
    }


def _marker_config(style: dict) -> dict:
    return _as_dict(style.get("marker"))


def _marker_size_scale(style: dict) -> float:
    """User size multiplier for circles / same-for-all icons (1 = density default)."""
    return _clamp_marker_size(_marker_config(style).get("size"), 1.0)


def _scale_paint_expr(curve: list, scale: float) -> list:
    """Scale a zoom ``interpolate`` curve without nesting ``zoom`` under ``*``.

    Mapbox requires ``["zoom"]`` only as the input of a top-level ``interpolate``,
    so we multiply stop values in place instead of wrapping the curve.
    """
    if abs(scale - 1.0) < 0.001:
        return curve
    scale = round(float(scale), 3)
    # ["interpolate", type, input, z1, v1, z2, v2, ...]
    out = list(curve)
    for i in range(4, len(out), 2):
        out[i] = round(float(out[i]) * scale, 4)
    return out


def _icon_size_expression(style: dict, base_curve: list):
    """Point icon-size: global ``marker.size``, or per ``iconBy`` category size.

    Per-value sizes stay Mapbox-valid by putting ``match`` *inside* each zoom stop
    of the icon zoom curve (``zoom`` remains the top-level input).
    """
    marker = _marker_config(style)
    icon_by = _as_dict(marker.get("iconBy"))
    field = (icon_by.get("field") or "").strip()
    global_size = _marker_size_scale(style)
    if not field:
        return _scale_paint_expr(base_curve, global_size)

    default_icon = _safe_icon_id(icon_by.get("default"), _safe_icon_id(marker.get("icon")))
    default_size = _clamp_marker_size(icon_by.get("defaultSize"), global_size)
    size_by_key: dict[str, float] = {}
    for raw_key, raw_val in _as_dict(icon_by.get("categories")).items():
        key = str(raw_key)
        if key == "":
            continue
        _icon, size = _icon_category_spec(
            raw_val, default_icon=default_icon, default_size=default_size
        )
        size_by_key[key] = size

    if not size_by_key or all(abs(size - default_size) < 0.001 for size in size_by_key.values()):
        return _scale_paint_expr(base_curve, default_size)

    out = list(base_curve)
    for i in range(4, len(out), 2):
        base_val = out[i]
        match_expr: list = ["match", ["to-string", ["get", field]]]
        for key, size in size_by_key.items():
            match_expr.extend([key, round(float(base_val) * size, 4)])
        match_expr.append(round(float(base_val) * default_size, 4))
        out[i] = match_expr
    return out


def _uses_point_icons(style: dict) -> bool:
    """Icons only when the user explicitly chose marker type ``icon``."""
    return str(_marker_config(style).get("type") or "circle").lower() == "icon"


def _color_by_active(style: dict) -> bool:
    return bool((_as_dict(style.get("colorBy")).get("field") or "").strip())


def _icon_image_expression(style: dict):
    marker = _marker_config(style)
    icon_by = _as_dict(marker.get("iconBy"))
    default_icon = _safe_icon_id(marker.get("icon"), _DEFAULT_ICON)
    field = (icon_by.get("field") or "").strip()
    if not field:
        return default_icon
    categories = _as_dict(icon_by.get("categories"))
    default = _safe_icon_id(icon_by.get("default"), default_icon)
    return _match_expression(field, categories, default, coerce_icon=True)


def _collect_required_icons(style: dict) -> list[str]:
    if not _uses_point_icons(style):
        return []
    marker = _marker_config(style)
    icons = {_safe_icon_id(marker.get("icon"), _DEFAULT_ICON)}
    icon_by = _as_dict(marker.get("iconBy"))
    if icon_by:
        icons.add(_safe_icon_id(icon_by.get("default"), _DEFAULT_ICON))
        for value in _as_dict(icon_by.get("categories")).values():
            icons.add(_safe_icon_id(value))
    return sorted(icons)


def _legend_swatch(geometry_type: str = "", *, marker_icons: bool = False) -> str:
    """How the viewer should draw each legend row (matches map paint)."""
    if marker_icons:
        return "icon"
    geom = (geometry_type or "").lower()
    if "line" in geom:
        return "line"
    if "polygon" in geom:
        return "fill"
    return "circle"


def _legend_item(
    *,
    label: str,
    color: str,
    swatch: str,
    icon: str | None = None,
) -> dict:
    item = {
        "label": str(label),
        "color": color,
        "swatch": swatch,
    }
    if icon:
        item["icon"] = icon
    return item


def build_style_legend(
    style: dict | None,
    *,
    title: str = "",
    geometry_type: str = "",
) -> dict | None:
    """Build an end-user legend from categorical ``colorBy`` / ``iconBy`` style.

    Returns ``None`` when there are no attribute categories. Icon markers use glyph
    swatches (never circles). Split ``colorBy`` / ``iconBy`` fields to icon-shape
    rows only (colors stay on the color-coded layer or the same-field section).
    """
    style = style if isinstance(style, dict) else {}
    color_by = _as_dict(style.get("colorBy"))
    marker = _marker_config(style)
    uses_icons = _uses_point_icons(style)
    icon_by = _as_dict(marker.get("iconBy")) if uses_icons else {}

    color_field = (color_by.get("field") or "").strip()
    icon_field = (icon_by.get("field") or "").strip()
    if not color_field and not icon_field:
        return None

    color_cats = _as_dict(color_by.get("categories")) if color_field else {}
    icon_cats = _as_dict(icon_by.get("categories")) if icon_field else {}
    default_color = _normalize_hex(
        color_by.get("default") if color_field else style.get("color"),
        _normalize_hex(style.get("color"), _DEFAULT_COLOR),
    )
    default_icon = _safe_icon_id(
        icon_by.get("default") if icon_field else marker.get("icon"),
        _safe_icon_id(marker.get("icon"), _DEFAULT_ICON),
    )

    if color_field and icon_field and color_field == icon_field:
        keys = list(dict.fromkeys([*color_cats.keys(), *icon_cats.keys()]))
        items = [
            _legend_item(
                label=key,
                color=_normalize_hex(color_cats.get(key), default_color),
                swatch="icon",
                icon=_safe_icon_id(icon_cats.get(key), default_icon),
            )
            for key in keys
        ]
        if not items:
            return None
        return {
            "title": (title or "").strip(),
            "field": color_field,
            "caption": f"By {color_field}",
            "items": items,
        }

    groups: list[dict] = []
    # Split fields: color rows only when there is no iconBy; icon rows = glyph only.
    if color_field and color_cats and not icon_field:
        color_swatch = _legend_swatch(geometry_type, marker_icons=uses_icons)
        groups.append(
            {
                "field": color_field,
                "caption": f"Colored by {color_field}",
                "items": [
                    _legend_item(
                        label=key,
                        color=_normalize_hex(color_cats.get(key), default_color),
                        swatch=color_swatch,
                        icon=default_icon if uses_icons else None,
                    )
                    for key in color_cats.keys()
                ],
            }
        )
    if icon_field and icon_cats:
        groups.append(
            {
                "field": icon_field,
                "caption": f"Icons by {icon_field}",
                "items": [
                    _legend_item(
                        label=key,
                        color=default_color,
                        swatch="icon",
                        icon=_safe_icon_id(icon_cats.get(key), default_icon),
                    )
                    for key in icon_cats.keys()
                ],
            }
        )
    if not groups:
        return None
    if len(groups) == 1:
        group = groups[0]
        return {
            "title": (title or "").strip(),
            "field": group["field"],
            "caption": group["caption"],
            "items": group["items"],
        }
    return {"title": (title or "").strip(), "sections": groups}


def build_layer_paint_layers(
    *,
    layer: LayerInfo,
    source_id: str,
    style: dict | None = None,
    label_config: dict | None = None,
    opacity: float | None = None,
    visibility: str = "visible",
    id_prefix: str | None = None,
    replace_style: bool = False,
    replace_label_config: bool = False,
    label_font: list[str] | None = None,
) -> tuple[list[dict], bool, list[str]]:
    """Return ``(style_layers, needs_glyphs, required_icons)``.

    ``style`` / ``label_config`` default to the layer's saved values. Callers may
    pass a merged style (e.g. map ``style_override``) or a map-level opacity.
    ``id_prefix`` defaults to the PostGIS table name (share links); the in-app map
    builder passes ``layer-<map_layer_id>``.

    Style modal live preview passes ``replace_style`` / ``replace_label_config`` so
    the draft form fully replaces saved paint (merge would keep stale colorBy etc.).

    ``label_font`` defaults to ``MAPLIBRE_LABEL_FONT`` (share styles with
    ``MAPLIBRE_GLYPHS``); Mapbox clients pass ``MAPBOX_LABEL_FONT``.
    """
    if replace_style:
        style = dict(style or {})
    else:
        style = {**(layer.style or {}), **(style or {})}
    if replace_label_config:
        label_config = dict(label_config or {})
    else:
        label_config = label_config if label_config is not None else (layer.label_config or {})
    table = layer.table_name
    prefix = id_prefix or table
    geom = layer.geometry_type or ""
    density = _density_profile(getattr(layer, "feature_count", 0))
    color = _normalize_hex(style.get("color"), _DEFAULT_COLOR)
    stroke_color = _normalize_hex(style.get("strokeColor"), _DEFAULT_STROKE)
    stroke_width = style.get("strokeWidth")
    # Map-level opacity wins when provided. KML source colours already include alpha,
    # so skip layer opacity on top of them unless the map sets opacity explicitly.
    if opacity is not None:
        layer_opacity = opacity
    elif style.get("useSourceColors") and not _color_by_active(style):
        layer_opacity = 1
    elif style.get("opacity") is not None:
        layer_opacity = style.get("opacity")
    else:
        layer_opacity = None

    fill_color = _color_expression(style, fallback=color, kml_column="kml_color")
    outline_color = _color_expression(style, fallback=stroke_color, kml_column="kml_stroke")
    layout = {"visibility": visibility}
    layers: list[dict] = []
    required_icons: list[str] = []
    line_density = density["line_scale"]

    if geom in (LayerInfo.GeometryType.POINT, LayerInfo.GeometryType.MULTIPOINT):
        if _uses_point_icons(style):
            required_icons = _collect_required_icons(style)
            icon_zoom = density["icon_zoom"]
            fade_start = icon_zoom - _ICON_FADE_ZOOMS
            # Zoomed out: a small dot in the icon's colour. ``maxzoom`` drops it once
            # the icon has fully faded in.
            layers.append(
                {
                    "id": f"{prefix}-dot",
                    "type": "circle",
                    "source": source_id,
                    "source-layer": table,
                    "maxzoom": icon_zoom,
                    "layout": layout,
                    "paint": {
                        "circle-color": fill_color,
                        "circle-radius": _zoom_interpolate(*_DOT_RADIUS_CURVE),
                        "circle-stroke-color": "#ffffff",
                        "circle-stroke-width": 1,
                        "circle-opacity": _dot_opacity_paint(layer_opacity, density),
                        "circle-stroke-opacity": _zoom_interpolate(fade_start, 1, icon_zoom, 0),
                    },
                }
            )
            # Zoomed in: the real icon, crossfading in over the dot.
            layers.append(
                {
                    "id": f"{prefix}-symbol",
                    "type": "symbol",
                    "source": source_id,
                    "source-layer": table,
                    "minzoom": fade_start,
                    "layout": {
                        **layout,
                        "icon-image": _icon_image_expression(style),
                        "icon-size": _icon_size_expression(style, _icon_size_curve(icon_zoom)),
                        "icon-allow-overlap": True,
                        "icon-ignore-placement": True,
                    },
                    "paint": {
                        "icon-color": fill_color,
                        "icon-opacity": _icon_opacity_paint(layer_opacity, density),
                        "icon-halo-color": "#ffffff",
                        "icon-halo-width": _zoom_interpolate(fade_start, 0.8, icon_zoom + 2, 1.4),
                        "icon-halo-blur": 0.35,
                    },
                }
            )
        else:
            point_opacity = _point_opacity_paint(layer_opacity, density)
            circle_radius = _scale_paint_expr(density["circle_radius"], _marker_size_scale(style))
            layers.append(
                {
                    "id": f"{prefix}-circle",
                    "type": "circle",
                    "source": source_id,
                    "source-layer": table,
                    "layout": layout,
                    "paint": {
                        "circle-color": fill_color,
                        "circle-radius": circle_radius,
                        # White ring keeps categorical colours readable on any basemap.
                        "circle-stroke-color": "#ffffff",
                        "circle-stroke-width": stroke_width if stroke_width is not None else 1.25,
                        "circle-opacity": point_opacity,
                        "circle-stroke-opacity": 1,
                    },
                }
            )
    elif geom in (LayerInfo.GeometryType.LINESTRING, LayerInfo.GeometryType.MULTILINESTRING):
        line_opacity = (
            layer_opacity if layer_opacity is not None else density["line_opacity"]
        )
        base_width = _feature_width(style, stroke_width if stroke_width is not None else 2)
        layers.append(
            {
                "id": f"{prefix}-line",
                "type": "line",
                "source": source_id,
                "source-layer": table,
                "layout": {
                    **layout,
                    "line-cap": "round",
                    "line-join": "round",
                },
                "paint": {
                    "line-color": fill_color,
                    "line-width": _zoom_scaled_line_width(
                        base_width, density_scale=line_density
                    ),
                    "line-opacity": line_opacity,
                },
            }
        )
    else:
        layers.append(
            {
                "id": f"{prefix}-fill",
                "type": "fill",
                "source": source_id,
                "source-layer": table,
                "layout": layout,
                "paint": {
                    "fill-color": fill_color,
                    "fill-opacity": layer_opacity if layer_opacity is not None else 0.45,
                },
            }
        )
        outline_base = _feature_width(style, stroke_width if stroke_width is not None else 1)
        layers.append(
            {
                "id": f"{prefix}-outline",
                "type": "line",
                "source": source_id,
                "source-layer": table,
                "layout": {
                    **layout,
                    "line-cap": "round",
                    "line-join": "round",
                },
                "paint": {
                    "line-color": outline_color,
                    "line-width": _zoom_scaled_line_width(
                        outline_base, density_scale=line_density
                    ),
                    "line-opacity": 0.85,
                },
            }
        )
        if geom in (LayerInfo.GeometryType.GEOMETRY, ""):
            fallback_width = stroke_width if stroke_width is not None else 2
            layers.append(
                {
                    "id": f"{prefix}-line-fallback",
                    "type": "line",
                    "source": source_id,
                    "source-layer": table,
                    "layout": {
                        **layout,
                        "line-cap": "round",
                        "line-join": "round",
                    },
                    "paint": {
                        "line-color": fill_color,
                        "line-width": _zoom_scaled_line_width(
                            fallback_width, density_scale=line_density
                        ),
                        "line-opacity": layer_opacity
                        if layer_opacity is not None
                        else density["line_opacity"],
                    },
                }
            )

    label_field = (label_config.get("field") or "").strip()
    needs_glyphs = bool(label_field)
    if label_field:
        font = list(label_font or MAPLIBRE_LABEL_FONT)
        is_point = geom in (LayerInfo.GeometryType.POINT, LayerInfo.GeometryType.MULTIPOINT)
        is_line = geom in (
            LayerInfo.GeometryType.LINESTRING,
            LayerInfo.GeometryType.MULTILINESTRING,
        )
        label_minzoom = density["label_minzoom"]
        if is_point:
            label_icon_zoom = density["icon_zoom"] if required_icons else None
            if label_icon_zoom is not None:
                # Dots stay unlabelled; the name arrives with the icon.
                label_minzoom = max(label_minzoom, label_icon_zoom - _ICON_FADE_ZOOMS)
            label_layout = _point_label_layout(
                label_field=label_field,
                label_config=label_config,
                label_font=font,
                icon_zoom=label_icon_zoom,
            )
        elif is_line:
            label_layout = _line_label_layout(
                label_field=label_field,
                label_config=label_config,
                label_font=font,
            )
        else:
            label_layout = _fill_label_layout(
                label_field=label_field,
                label_config=label_config,
                label_font=font,
            )
        layers.append(
            {
                "id": f"{prefix}-label",
                "type": "symbol",
                "source": source_id,
                "source-layer": table,
                "minzoom": label_minzoom,
                "layout": {
                    **layout,
                    **label_layout,
                },
                "paint": {
                    "text-color": label_config.get("color") or _DEFAULT_COLOR,
                    "text-halo-color": "#ffffff",
                    "text-halo-width": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        9,
                        1.1,
                        14,
                        1.5,
                        17,
                        1.75,
                    ],
                    "text-halo-blur": 0.25,
                    "text-opacity": [
                        "interpolate",
                        ["linear"],
                        ["zoom"],
                        9,
                        0.88,
                        12,
                        0.95,
                        15,
                        1,
                    ],
                },
            }
        )

    return layers, needs_glyphs, required_icons


def viewport_from_bounds(bounds: object) -> dict | None:
    """Derive MapLibre ``center`` / ``zoom`` plus normalized bounds from layer extents."""
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
        return None
    try:
        minx, miny, maxx, maxy = (float(v) for v in bounds)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (minx, miny, maxx, maxy)):
        return None
    if maxx <= minx or maxy <= miny:
        return None
    center_lng = (minx + maxx) / 2.0
    center_lat = (miny + maxy) / 2.0
    lng_span = max(maxx - minx, 1e-6)
    lat_span = max(maxy - miny, 1e-6)
    # Rough web-mercator zoom from the larger geographic span.
    zoom = math.floor(math.log2(360.0 / max(lng_span, lat_span * 1.25)))
    zoom = float(max(1, min(14, zoom)))
    return {
        "center": [round(center_lng, 6), round(center_lat, 6)],
        "zoom": zoom,
        "bounds": [minx, miny, maxx, maxy],
    }


def build_share_style(*, layer: LayerInfo, tiles_url: str) -> dict:
    """Return a Mapbox Style Spec v8 document for a single shared ``layer``.

    ``tiles_url`` must be an absolute XYZ template ending in ``{z}/{x}/{y}.pbf``
    for this share token. Style is read live from the layer so edits propagate
    without recreating the share link. When ``layer.bounds`` is known, ``center``,
    ``zoom``, and ``metadata.geolayers:bounds`` are set so viewers can fit the layer.
    """
    paint_layers, needs_glyphs, required_icons = build_layer_paint_layers(
        layer=layer, source_id=_SOURCE_ID
    )
    style = layer.style or {}
    label_config = layer.label_config or {}
    table = layer.table_name
    geom = layer.geometry_type or ""

    legend = build_style_legend(
        style, title=layer.name, geometry_type=layer.geometry_type or ""
    )
    metadata = {
        "geolayers:source_layer": table,
        "geolayers:geometry_type": geom,
        "geolayers:style": style,
        "geolayers:label_config": label_config,
        "geolayers:attribute_schema": layer.attribute_schema or [],
        "geolayers:required_icons": required_icons,
        "geolayers:legend": [legend] if legend else [],
        "geolayers:kind": "layer",
    }
    doc: dict = {
        "version": 8,
        "name": layer.name,
        "metadata": metadata,
        "sources": {
            _SOURCE_ID: {
                "type": "vector",
                "tiles": [tiles_url],
                "minzoom": 0,
                "maxzoom": 22,
            }
        },
        "layers": paint_layers,
    }
    viewport = viewport_from_bounds(layer.bounds)
    if viewport:
        doc["center"] = viewport["center"]
        doc["zoom"] = viewport["zoom"]
        metadata["geolayers:bounds"] = viewport["bounds"]
    if needs_glyphs:
        doc["glyphs"] = MAPLIBRE_GLYPHS
    return doc
