"""Which layers a map may show, checked live on every request.

A map can only carry layers its *owner* can see: their own layers, or layers
currently shared with them. Public share links go one step further: a layer
owned by someone else is published only if that owner allowed it
(``LayerShare.allow_public_maps``). Unsharing therefore takes effect at once,
in the map builder and in every public link.
"""
from __future__ import annotations

from django.db.models import F, Q, QuerySet

from apps.layers.models import LayerInfo, LayerShare

from .models import MapLayer, MapProject


def map_owner_can_view(map_project: MapProject, layer: LayerInfo) -> bool:
    if layer.owner_id == map_project.owner_id:
        return True
    return LayerShare.objects.filter(layer=layer, shared_with_id=map_project.owner_id).exists()


def viewable_map_layers(map_project: MapProject) -> QuerySet[MapLayer]:
    """Map layers whose layer the map owner can still see."""
    return (
        map_project.map_layers.filter(
            Q(layer__owner_id=map_project.owner_id)
            | Q(layer__shares__shared_with_id=map_project.owner_id)
        )
        .distinct()
        .select_related("layer")
        .order_by("order", "id")
    )


def publishable_map_layers(map_project: MapProject, *, include_hidden: bool) -> QuerySet[MapLayer]:
    """Map layers a public link may expose (hidden ones only for editable links)."""
    qs = map_project.map_layers.filter(
        Q(layer__owner_id=map_project.owner_id)
        | Q(
            layer__shares__shared_with_id=map_project.owner_id,
            layer__shares__allow_public_maps=True,
        )
    )
    if not include_hidden:
        qs = qs.filter(visible=True)
    return qs.distinct().select_related("layer").order_by("order", "id")


def user_sees_layer_through_map_share(user, layer: LayerInfo) -> bool:
    """True when ``user`` has an in-app share of a map that still carries ``layer``."""
    return (
        MapLayer.objects.filter(layer=layer, map__shares__shared_with=user)
        .filter(
            Q(layer__owner_id=F("map__owner_id"))
            | Q(layer__shares__shared_with_id=F("map__owner_id"))
        )
        .exists()
    )
