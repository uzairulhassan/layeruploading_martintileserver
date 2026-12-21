from rest_framework import serializers

from apps.accounts.serializers import UserSummarySerializer
from apps.layers.models import LayerGroup, LayerInfo
from apps.layers.serializers import LayerInfoSerializer
from apps.layers.share_style import (
    MAPBOX_LABEL_FONT,
    build_layer_paint_layers,
    build_style_legend,
    effective_opacity,
    layer_capabilities,
)

from .access import map_owner_can_view
from .models import MapLayer, MapProject, MapShare


class MapLayerSerializer(serializers.ModelSerializer):
    layer_detail = LayerInfoSerializer(source="layer", read_only=True)
    style_layers = serializers.SerializerMethodField()
    required_icons = serializers.SerializerMethodField()
    legend = serializers.SerializerMethodField()
    effective_opacity = serializers.SerializerMethodField()
    has_labels = serializers.SerializerMethodField()
    has_icons = serializers.SerializerMethodField()
    available = serializers.SerializerMethodField()

    class Meta:
        model = MapLayer
        fields = [
            "id",
            "layer",
            "layer_detail",
            "order",
            "visible",
            "show_labels",
            "show_icons",
            "opacity",
            "effective_opacity",
            "has_labels",
            "has_icons",
            "available",
            "style_override",
            "style_layers",
            "required_icons",
            "legend",
        ]
        read_only_fields = fields

    def _merged_style(self, obj):
        return {**(obj.layer.style or {}), **(obj.style_override or {})}

    def _capabilities(self, obj):
        return layer_capabilities(obj.layer, self._merged_style(obj), obj.layer.label_config or {})

    def _paint_bundle(self, obj):
        cache = self.context.setdefault("_map_layer_paint", {})
        key = obj.pk
        if key not in cache:
            cache[key] = build_layer_paint_layers(
                layer=obj.layer,
                source_id=f"src-{obj.layer_id}",
                style=obj.style_override or {},
                opacity=obj.opacity,
                display={"visible": obj.visible, "show_labels": obj.show_labels, "show_icons": obj.show_icons},
                id_prefix=f"layer-{obj.id}",
                label_font=MAPBOX_LABEL_FONT,
            )
        return cache[key]

    def get_style_layers(self, obj):
        layers, _needs_glyphs, _required_icons = self._paint_bundle(obj)
        return layers

    def get_required_icons(self, obj):
        _layers, _needs_glyphs, required_icons = self._paint_bundle(obj)
        return required_icons

    def get_effective_opacity(self, obj):
        """Map opacity when set, else the layer's own style opacity (what the map draws)."""
        return effective_opacity(obj.opacity, obj.layer.style)

    def get_has_labels(self, obj):
        return self._capabilities(obj)["has_labels"]

    def get_has_icons(self, obj):
        return self._capabilities(obj)["has_icons"]

    def get_available(self, obj):
        """False once the layer is no longer shared with the map owner (its tiles stop)."""
        return map_owner_can_view(obj.map, obj.layer)

    def get_legend(self, obj):
        """Same ``build_style_legend`` payload as share links (``/s/<token>``)."""
        cache = self.context.setdefault("_map_layer_legend", {})
        key = obj.pk
        if key not in cache:
            cache[key] = build_style_legend(
                self._merged_style(obj),
                title=obj.layer.name or "",
                geometry_type=obj.layer.geometry_type or "",
            )
        return cache[key]


class MapShareSerializer(serializers.ModelSerializer):
    shared_with_detail = UserSummarySerializer(source="shared_with", read_only=True)

    class Meta:
        model = MapShare
        fields = [
            "id", "map", "shared_with", "shared_with_detail",
            "permission", "created_at",
        ]
        read_only_fields = ["id", "created_at"]
        extra_kwargs = {"map": {"write_only": True}}
        # Sharing again with the same user updates the share (the view upserts).
        validators = []


class MapProjectSerializer(serializers.ModelSerializer):
    owner_detail = UserSummarySerializer(source="owner", read_only=True)
    my_permission = serializers.SerializerMethodField()
    map_layers = MapLayerSerializer(many=True, read_only=True)
    shares = MapShareSerializer(many=True, read_only=True)

    class Meta:
        model = MapProject
        fields = [
            "id", "name", "description", "owner", "owner_detail",
            "basemap_style", "center_lng", "center_lat", "zoom",
            "map_layers", "shares", "my_permission", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "owner", "created_at", "updated_at"]

    def get_my_permission(self, obj):
        request = self.context.get("request")
        if request is None:
            return None
        user = request.user
        if obj.owner_id == user.id:
            return "owner"
        share = next((s for s in obj.shares.all() if s.shared_with_id == user.id), None)
        return share.permission if share else None


def _validate_style_override(value):
    if value is not None and not isinstance(value, dict):
        raise serializers.ValidationError("style_override must be an object or null.")
    return value or None


class MapLayerUpdateSerializer(serializers.ModelSerializer):
    """Fields of one map layer that the builder (and share-link edits) may change."""

    opacity = serializers.FloatField(required=False, allow_null=True, min_value=0, max_value=1)
    order = serializers.IntegerField(required=False, min_value=0)

    class Meta:
        model = MapLayer
        fields = ["order", "visible", "show_labels", "show_icons", "opacity", "style_override"]

    def validate_style_override(self, value):
        return _validate_style_override(value)


class AddMapLayerSerializer(serializers.Serializer):
    """Add one ``layer``, or every layer of a KML/KMZ ``group`` (polygons to lines to points)."""

    layer = serializers.PrimaryKeyRelatedField(queryset=LayerInfo.objects.all(), required=False)
    group = serializers.PrimaryKeyRelatedField(queryset=LayerGroup.objects.all(), required=False)
    order = serializers.IntegerField(required=False)
    visible = serializers.BooleanField(required=False, default=True)
    opacity = serializers.FloatField(required=False, allow_null=True, default=None, min_value=0, max_value=1)
    style_override = serializers.JSONField(required=False, allow_null=True, default=None)

    def validate_style_override(self, value):
        return _validate_style_override(value)

    def validate(self, attrs):
        if bool(attrs.get("layer")) == bool(attrs.get("group")):
            raise serializers.ValidationError("Send exactly one of 'layer' or 'group'.")
        return attrs


class ReorderMapLayersSerializer(serializers.Serializer):
    order = serializers.ListField(child=serializers.IntegerField(), allow_empty=False)
