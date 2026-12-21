"""Read and save the display switches of a share link (``/s/<token>/display``).

Map links write to the map itself (``MapLayer``): GeoLayers, every viewer and the
app that saved the change all see the same state. Layer links write to the link,
so the layer's look inside maps is never changed from outside.
"""
from __future__ import annotations

from django.db import transaction

from apps.maps.access import publishable_map_layers

from .models import ShareLink, ShareLinkChange

MAP_FIELDS = ("visible", "show_labels", "show_icons", "opacity")
LAYER_FIELDS = ("show_labels", "show_icons")


class DisplayError(ValueError):
    """Client error in a display update; the message is safe to return."""


def _targets(link: ShareLink) -> dict:
    """``{layer_id: object holding the switches}`` for everything the link exposes."""
    if link.layer_id:
        return {str(link.layer_id): link}
    return {str(ml.layer_id): ml for ml in publishable_map_layers(link.map, include_hidden=True)}


def display_state(link: ShareLink) -> list[dict]:
    fields = LAYER_FIELDS if link.layer_id else MAP_FIELDS
    rows = []
    for layer_id, holder in _targets(link).items():
        row = {"id": layer_id, **{field: getattr(holder, field) for field in fields}}
        if link.layer_id:
            row["visible"] = True
        rows.append(row)
    return rows


def _clean_value(field: str, value):
    if field == "opacity":
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise DisplayError("opacity must be a number between 0 and 1, or null.")
        if not 0 <= value <= 1:
            raise DisplayError("opacity must be between 0 and 1.")
        return float(value)
    if not isinstance(value, bool):
        raise DisplayError(f"{field} must be true or false.")
    return value


def apply_display_changes(link: ShareLink, payload: object, *, remote_addr: str | None) -> int:
    """Validate and save ``{"layers": {layer_id: {field: value}}}``; return the number of changes."""
    if not isinstance(payload, dict) or not isinstance(payload.get("layers"), dict) or not payload["layers"]:
        raise DisplayError('Send {"layers": {"<layer id>": {"visible": true, ...}}}.')
    allowed = LAYER_FIELDS if link.layer_id else MAP_FIELDS
    targets = _targets(link)

    planned = []
    for layer_id, changes in payload["layers"].items():
        holder = targets.get(str(layer_id))
        if holder is None:
            raise DisplayError(f"Layer {layer_id} is not part of this link.")
        if not isinstance(changes, dict) or not changes:
            raise DisplayError(f"Send at least one switch for layer {layer_id}.")
        for field, value in changes.items():
            if field not in allowed:
                raise DisplayError(f"{field} can't be changed through this link.")
            planned.append((str(layer_id), holder, field, _clean_value(field, value)))

    changed = 0
    with transaction.atomic():
        dirty = {}
        for layer_id, holder, field, value in planned:
            old = getattr(holder, field)
            if old == value:
                continue
            setattr(holder, field, value)
            dirty.setdefault(id(holder), (holder, set()))[1].add(field)
            ShareLinkChange.objects.create(
                link=link,
                layer_id=layer_id,
                field=field,
                old_value=old,
                new_value=value,
                remote_addr=remote_addr,
            )
            changed += 1
        for holder, fields in dirty.values():
            holder.save(update_fields=sorted(fields))
    return changed
