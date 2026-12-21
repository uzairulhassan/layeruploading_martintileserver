from django.db.models import Sum
from rest_framework import serializers

from apps.layers.models import LayerInfo
from apps.maps.access import publishable_map_layers
from apps.maps.models import MapProject

from .models import ShareLink
from .policy import public_share_url, validate_share_expires_at


class ShareLinkSerializer(serializers.ModelSerializer):
    """Owner-facing view of a share link. The edit key itself is only ever returned once."""

    layer = serializers.PrimaryKeyRelatedField(queryset=LayerInfo.objects.all(), required=False, allow_null=True)
    map = serializers.PrimaryKeyRelatedField(queryset=MapProject.objects.all(), required=False, allow_null=True)
    editable = serializers.BooleanField(required=False, default=False)
    kind = serializers.CharField(read_only=True)
    target_name = serializers.CharField(read_only=True)
    url = serializers.SerializerMethodField()
    never_expires = serializers.SerializerMethodField()
    is_expired = serializers.BooleanField(read_only=True)
    layer_count = serializers.SerializerMethodField()
    total_requests = serializers.SerializerMethodField()

    class Meta:
        model = ShareLink
        fields = [
            "id", "kind", "layer", "map", "target_name", "label", "url",
            "expires_at", "never_expires", "is_expired", "is_blocked",
            "editable", "edit_key_hint", "show_labels", "show_icons",
            "layer_count", "total_requests", "last_used_at", "created_at",
        ]
        read_only_fields = [
            "id", "is_blocked", "edit_key_hint", "show_labels", "show_icons", "last_used_at", "created_at",
        ]
        extra_kwargs = {"expires_at": {"required": False, "allow_null": True}}

    def validate_expires_at(self, value):
        return validate_share_expires_at(value)

    def validate_label(self, value):
        return (value or "").strip()

    def validate(self, attrs):
        if self.instance is None and bool(attrs.get("layer")) == bool(attrs.get("map")):
            raise serializers.ValidationError("Send exactly one of 'layer' or 'map'.")
        if self.instance is not None and ({"layer", "map", "expires_at", "editable"} & set(self.initial_data)):
            raise serializers.ValidationError("Only the label of an existing link can change.")
        return attrs

    def get_url(self, obj):
        return public_share_url(self.context.get("request"), obj.token)

    def get_never_expires(self, obj):
        return obj.expires_at is None

    def get_layer_count(self, obj):
        if obj.layer_id:
            return 1
        return publishable_map_layers(obj.map, include_hidden=obj.editable).count()

    def get_total_requests(self, obj):
        return obj.usage.aggregate(total=Sum("request_count"))["total"] or 0
