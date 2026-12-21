from django.contrib import admin

from .models import ShareLink, ShareLinkChange, ShareLinkUsage


class ShareLinkUsageInline(admin.TabularInline):
    model = ShareLinkUsage
    extra = 0
    can_delete = False
    readonly_fields = ("date", "request_count", "last_request_at")

    def has_add_permission(self, request, obj=None):
        return False


class ShareLinkChangeInline(admin.TabularInline):
    model = ShareLinkChange
    extra = 0
    can_delete = False
    readonly_fields = ("created_at", "layer", "field", "old_value", "new_value", "remote_addr")
    fields = readonly_fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(ShareLink)
class ShareLinkAdmin(admin.ModelAdmin):
    list_display = (
        "target_name", "kind", "label", "created_by", "token_preview", "editable_display",
        "expires_at", "is_blocked", "last_used_at", "created_at",
    )
    list_display_links = ("target_name",)
    list_editable = ("is_blocked",)
    list_filter = ("is_blocked",)
    list_select_related = ("layer", "map", "created_by")
    search_fields = ("token", "label", "layer__name", "map__name", "created_by__username")
    readonly_fields = ("token", "layer", "map", "created_by", "edit_key_hint", "created_at", "last_used_at")
    exclude = ("edit_key_hash",)
    inlines = [ShareLinkChangeInline, ShareLinkUsageInline]
    actions = ["block_links", "unblock_links"]

    @admin.display(description="Token")
    def token_preview(self, obj):
        return f"{obj.token[:6]}…"

    @admin.display(description="Edit key", boolean=True)
    def editable_display(self, obj):
        return obj.editable

    @admin.action(description="Block selected share links")
    def block_links(self, request, queryset):
        queryset.update(is_blocked=True)

    @admin.action(description="Unblock selected share links")
    def unblock_links(self, request, queryset):
        queryset.update(is_blocked=False)
