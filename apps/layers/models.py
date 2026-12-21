import uuid

from django.conf import settings
from django.db import models


class LayerGroup(models.Model):
    """One KML/KMZ upload, split into up to three layers (points, lines, polygons).

    A KML document mixes geometry types, but each ``LayerInfo`` table holds one,
    so the import creates one ``LayerInfo`` per type present and links them here.
    Shapefile uploads are never grouped (``LayerInfo.group`` stays null).
    """

    class SourceFormat(models.TextChoices):
        KML = "kml", "KML"
        KMZ = "kmz", "KMZ"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="layer_groups")

    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)

    source_format = models.CharField(max_length=10, choices=SourceFormat.choices)
    source_filename = models.CharField(max_length=255, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name


class LayerInfo(models.Model):
    """Metadata for an uploaded layer imported into its own PostGIS table.

    Features live in ``schema_name.table_name`` (not a Django model) because
    each upload has its own attribute schema. Martin serves every table via
    ``layers_data.geolayers_tile(?layer=...)``. This row tracks ownership, style,
    labels and sharing. Layers split out of one KML/KMZ share a ``group``.
    """

    class GeometryType(models.TextChoices):
        POINT = "Point", "Point"
        MULTIPOINT = "MultiPoint", "MultiPoint"
        LINESTRING = "LineString", "LineString"
        MULTILINESTRING = "MultiLineString", "MultiLineString"
        POLYGON = "Polygon", "Polygon"
        MULTIPOLYGON = "MultiPolygon", "MultiPolygon"
        GEOMETRY = "Geometry", "Geometry"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="layers")

    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)

    schema_name = models.CharField(max_length=63)
    table_name = models.CharField(max_length=63, unique=True)

    geometry_type = models.CharField(max_length=30, choices=GeometryType.choices, default=GeometryType.GEOMETRY)
    srid = models.IntegerField(default=4326)
    feature_count = models.IntegerField(default=0)
    bounds = models.JSONField(null=True, blank=True, help_text="[minx, miny, maxx, maxy] in EPSG:4326")

    attribute_schema = models.JSONField(default=list, blank=True, help_text="[{name, type}] of imported columns")

    style = models.JSONField(
        default=dict,
        blank=True,
        help_text="Paint JSON: color, stroke*, opacity, colorBy, marker{type,size,icon,iconBy{field,categories:{v:{icon,size}}}}",
    )
    label_config = models.JSONField(default=dict, blank=True, help_text="{field, color, size}")

    source_filename = models.CharField(max_length=255, blank=True)

    group = models.ForeignKey(
        LayerGroup,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="layers",
        help_text="Set for layers split out of one KML/KMZ upload; null for shapefiles.",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [
            ("upload_layerinfo", "Can upload new layers"),
            ("share_layerinfo", "Can share layers with other users"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["group", "geometry_type"], name="layerinfo_one_geometry_type_per_group"),
        ]

    def __str__(self):
        return self.name


class LayerShare(models.Model):
    class Permission(models.TextChoices):
        VIEW = "view", "View only"
        EDIT = "edit", "Can edit style & labels"

    layer = models.ForeignKey(LayerInfo, on_delete=models.CASCADE, related_name="shares")
    shared_with = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="shared_layers")
    shared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="layer_shares_granted"
    )
    permission = models.CharField(max_length=10, choices=Permission.choices, default=Permission.VIEW)
    allow_public_maps = models.BooleanField(
        default=False,
        help_text="Let this user publish the layer in their maps' public share links.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("layer", "shared_with")

    def __str__(self):
        return f"{self.layer.name} -> {self.shared_with} ({self.permission})"
