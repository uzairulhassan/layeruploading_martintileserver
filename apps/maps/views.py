from django.db.models import Q
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.permissions import CanCreateMaps, CanShareMaps
from apps.core.api_errors import ErrorCode, error_response
from apps.layers.models import LayerInfo
from apps.layers.serializers import sort_group_layers

from .models import MapLayer, MapProject, MapShare
from .permissions import IsMapOwnerOrSharedWithPermission
from .serializers import (
    AddMapLayerSerializer,
    MapLayerSerializer,
    MapLayerUpdateSerializer,
    MapProjectSerializer,
    MapShareSerializer,
    ReorderMapLayersSerializer,
)
from .revision import map_revision
from .stack_order import apply_recommended_stack_order, insert_map_layer_with_stack


class MapProjectViewSet(viewsets.ModelViewSet):
    serializer_class = MapProjectSerializer
    permission_classes = [IsMapOwnerOrSharedWithPermission, CanCreateMaps, CanShareMaps]

    def get_queryset(self):
        user = self.request.user
        return (
            MapProject.objects.filter(Q(owner=user) | Q(shares__shared_with=user))
            .distinct()
            .select_related("owner")
            .prefetch_related("map_layers__layer", "shares")
        )

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)

    def _accessible_layers(self, user):
        return LayerInfo.objects.filter(Q(owner=user) | Q(shares__shared_with=user)).distinct()

    def _addable_layers(self, map_project):
        """Layers both the requester and the map owner can see (a map only carries the owner's layers)."""
        requester = self._accessible_layers(self.request.user).values("id")
        return self._accessible_layers(map_project.owner).filter(id__in=requester)

    def _add_group_layers(self, map_project, group, data):
        """Add every layer of a KML/KMZ group the user can see, polygons at the bottom."""
        layers = sort_group_layers(self._addable_layers(map_project).filter(group=group))
        if not layers:
            return error_response(
                self.request,
                message="This group isn't shared with you and the map owner.",
                code=ErrorCode.PERMISSION_DENIED,
                status_code=status.HTTP_403_FORBIDDEN,
            )

        start = data.get("order")
        if start is None:
            start = map_project.map_layers.count()
        map_layers = []
        for offset, layer in enumerate(layers):
            map_layer, _ = MapLayer.objects.update_or_create(
                map=map_project,
                layer=layer,
                defaults={
                    "order": start + offset,
                    "visible": data.get("visible", True),
                    "opacity": data.get("opacity"),
                    "style_override": data.get("style_override"),
                },
            )
            map_layers.append(map_layer)
        # After a mixed KML group, normalize the whole map stack (zonestoroutestoPOIs).
        apply_recommended_stack_order(map_project)
        map_layers = list(map_project.map_layers.filter(id__in=[ml.id for ml in map_layers]).select_related("layer"))
        return Response(MapLayerSerializer(map_layers, many=True).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get", "post"], url_path="layers")
    def layers_collection(self, request, pk=None):
        map_project = self.get_object()

        if request.method == "GET":
            qs = map_project.map_layers.select_related("layer")
            return Response(MapLayerSerializer(qs, many=True).data)

        serializer = AddMapLayerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if group := serializer.validated_data.get("group"):
            return self._add_group_layers(map_project, group, serializer.validated_data)
        layer = serializer.validated_data["layer"]

        if not self._accessible_layers(request.user).filter(id=layer.id).exists():
            return error_response(
                request,
                message="You don't have access to this layer.",
                code=ErrorCode.PERMISSION_DENIED,
                status_code=status.HTTP_403_FORBIDDEN,
            )
        if not self._addable_layers(map_project).filter(id=layer.id).exists():
            return error_response(
                request,
                message="Share this layer with the map owner before adding it to their map.",
                code=ErrorCode.PERMISSION_DENIED,
                status_code=status.HTTP_403_FORBIDDEN,
            )

        map_layer = insert_map_layer_with_stack(
            map_project=map_project,
            layer=layer,
            visible=serializer.validated_data.get("visible", True),
            opacity=serializer.validated_data.get("opacity"),
            style_override=serializer.validated_data.get("style_override"),
            explicit_order=serializer.validated_data.get("order"),
        )
        return Response(MapLayerSerializer(map_layer).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["patch", "delete"], url_path=r"layers/(?P<map_layer_id>[^/.]+)")
    def layer_detail(self, request, pk=None, map_layer_id=None):
        map_project = self.get_object()
        map_layer = map_project.map_layers.filter(id=map_layer_id).first()
        if map_layer is None:
            return error_response(
                request,
                message="Not found.",
                code=ErrorCode.NOT_FOUND,
                status_code=status.HTTP_404_NOT_FOUND,
            )

        if request.method == "DELETE":
            map_layer.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)

        serializer = MapLayerUpdateSerializer(map_layer, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(MapLayerSerializer(map_layer).data)

    @action(detail=True, methods=["post"], url_path="reorder")
    def reorder(self, request, pk=None):
        map_project = self.get_object()
        serializer = ReorderMapLayersSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        id_to_order = {map_layer_id: idx for idx, map_layer_id in enumerate(serializer.validated_data["order"])}
        map_layers = list(map_project.map_layers.filter(id__in=id_to_order.keys()))
        for map_layer in map_layers:
            map_layer.order = id_to_order[map_layer.id]
        MapLayer.objects.bulk_update(map_layers, ["order"])

        qs = map_project.map_layers.select_related("layer")
        return Response(MapLayerSerializer(qs, many=True).data)

    @action(detail=True, methods=["get"])
    def revision(self, request, pk=None):
        """Cheap change marker the builder polls to pick up edits made elsewhere (share links, other users)."""
        return Response({"revision": map_revision(self.get_object())})

    @action(detail=True, methods=["post"], url_path="apply-recommended-order")
    def apply_recommended_order(self, request, pk=None):
        """Stack zones to routes/roads to POIs so upper layers stay clickable."""
        map_project = self.get_object()
        apply_recommended_stack_order(map_project)
        qs = map_project.map_layers.select_related("layer")
        return Response(MapLayerSerializer(qs, many=True).data)

    @action(detail=True, methods=["post"])
    def share(self, request, pk=None):
        map_project = self.get_object()
        if map_project.owner_id != request.user.id:
            return error_response(
                request,
                message="Only the owner can share this map.",
                code=ErrorCode.PERMISSION_DENIED,
                status_code=status.HTTP_403_FORBIDDEN,
            )

        serializer = MapShareSerializer(data={**request.data, "map": map_project.id})
        serializer.is_valid(raise_exception=True)

        shared_with = serializer.validated_data["shared_with"]
        if shared_with.id == map_project.owner_id:
            return error_response(
                request,
                message="You can't share a map with its owner.",
                code=ErrorCode.BAD_REQUEST,
            )

        share, _ = MapShare.objects.update_or_create(
            map=map_project,
            shared_with=shared_with,
            defaults={
                "permission": serializer.validated_data.get("permission", MapShare.Permission.VIEW),
                "shared_by": request.user,
            },
        )
        return Response(MapShareSerializer(share).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def unshare(self, request, pk=None):
        map_project = self.get_object()
        if map_project.owner_id != request.user.id:
            return error_response(
                request,
                message="Only the owner can change sharing.",
                code=ErrorCode.PERMISSION_DENIED,
                status_code=status.HTTP_403_FORBIDDEN,
            )

        user_id = request.data.get("user_id")
        deleted, _ = MapShare.objects.filter(map=map_project, shared_with_id=user_id).delete()
        if not deleted:
            return error_response(
                request,
                message="That share doesn't exist.",
                code=ErrorCode.NOT_FOUND,
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)
