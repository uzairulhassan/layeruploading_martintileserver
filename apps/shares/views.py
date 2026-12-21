"""Owner API for share links: ``/api/share-links/``.

* ``GET ?layer=<id>`` / ``?map=<id>``: links of one layer or map
* ``POST {layer|map, label, expires_at, editable}``: create (returns ``edit_key`` once)
* ``PATCH {label}``: rename; ``DELETE``: revoke
* ``POST .../edit-key/``: issue or replace the edit key (returned once); ``DELETE``: remove it
"""
from django.db.models import Q
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from .models import ShareLink
from .policy import EDIT_KEY_HINT_LENGTH, generate_edit_key, hash_edit_key
from .serializers import ShareLinkSerializer

SHARE_PERMISSION = {"layer": "layers.share_layerinfo", "map": "maps.share_mapproject"}


def _set_edit_key(link: ShareLink) -> str:
    key = generate_edit_key()
    link.edit_key_hash = hash_edit_key(key)
    link.edit_key_hint = key[:EDIT_KEY_HINT_LENGTH]
    link.save(update_fields=["edit_key_hash", "edit_key_hint"])
    return key


class ShareLinkViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = ShareLinkSerializer
    pagination_class = None
    http_method_names = ["get", "post", "patch", "delete"]

    def get_queryset(self):
        user = self.request.user
        qs = ShareLink.objects.filter(Q(layer__owner=user) | Q(map__owner=user)).select_related("layer", "map")
        params = self.request.query_params
        if params.get("layer"):
            qs = qs.filter(layer_id=params["layer"])
        if params.get("map"):
            qs = qs.filter(map_id=params["map"])
        return qs

    def perform_create(self, serializer):
        data = serializer.validated_data
        kind = "layer" if data.get("layer") else "map"
        target = data.get(kind)
        user = self.request.user
        if target.owner_id != user.id:
            raise PermissionDenied(f"Only the {kind} owner can create links.")
        if not user.has_role_permission(SHARE_PERMISSION[kind]):
            raise PermissionDenied(f"Your role can't share {kind}s.")
        editable = data.pop("editable", False)
        link = serializer.save(created_by=user)
        if editable:
            self._issued_key = _set_edit_key(link)

    def create(self, request, *args, **kwargs):
        self._issued_key = None
        response = super().create(request, *args, **kwargs)
        if self._issued_key:
            response.data["edit_key"] = self._issued_key
            response.data["editable"] = True
            response.data["edit_key_hint"] = self._issued_key[:EDIT_KEY_HINT_LENGTH]
        return response

    @action(detail=True, methods=["post", "delete"], url_path="edit-key")
    def edit_key(self, request, pk=None):
        link = self.get_object()
        if request.method == "DELETE":
            link.edit_key_hash = ""
            link.edit_key_hint = ""
            link.save(update_fields=["edit_key_hash", "edit_key_hint"])
            return Response(status=status.HTTP_204_NO_CONTENT)
        key = _set_edit_key(link)
        data = self.get_serializer(link).data
        data["edit_key"] = key
        return Response(data, status=status.HTTP_201_CREATED)
