from django.contrib import admin

from .models import LayerGroup, LayerInfo, LayerShare


class LayerShareInline(admin.TabularInline):
    model = LayerShare
    extra = 0
    fk_name = "layer"


class GroupLayerInline(admin.TabularInline):
    model = LayerInfo
    extra = 0
    can_delete = False
    fields = ("name", "geometry_type", "feature_count", "table_name")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(LayerGroup)
class LayerGroupAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "source_format", "created_at")
    list_filter = ("source_format",)
    search_fields = ("name", "owner__username", "source_filename")
    readonly_fields = ("source_format", "source_filename")
    inlines = [GroupLayerInline]


@admin.register(LayerInfo)
class LayerInfoAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "group", "geometry_type", "feature_count", "created_at")
    list_filter = ("geometry_type",)
    list_select_related = ("owner", "group")
    search_fields = ("name", "table_name", "owner__username", "group__name")
    readonly_fields = (
        "table_name", "schema_name", "geometry_type", "srid", "feature_count",
        "bounds", "attribute_schema", "group", "source_filename",
    )
    inlines = [LayerShareInline]
