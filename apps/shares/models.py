import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .policy import generate_share_token


class ShareLink(models.Model):
    """Revocable public link ``/s/<token>`` to one layer or one map.

    * Document (MapLibre style): ``/s/<token>``
    * Tiles: ``/s/<token>/<layer_id>/{z}/{x}/{y}.pbf`` (Nginx + Martin, Django authorizes)
    * Display switches: ``/s/<token>/display`` (needs the edit key to save)

    Map links write switches to the map itself (``MapLayer``), so GeoLayers and every
    viewer stay in sync. Layer links keep their labels/icons switches here, so the
    layer's appearance in maps is untouched.
    """

    class Kind(models.TextChoices):
        LAYER = "layer", "Layer"
        MAP = "map", "Map"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    token = models.CharField(max_length=32, unique=True, editable=False, default=generate_share_token)
    layer = models.ForeignKey(
        "layers.LayerInfo", on_delete=models.CASCADE, null=True, blank=True, related_name="share_links"
    )
    map = models.ForeignKey(
        "maps.MapProject", on_delete=models.CASCADE, null=True, blank=True, related_name="share_links"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="share_links")
    label = models.CharField(max_length=100, blank=True, help_text="Who or what this link is for.")
    expires_at = models.DateTimeField(null=True, blank=True, help_text="Blank = never expires (still revocable).")
    is_blocked = models.BooleanField(default=False, help_text="Admins can block a link without deleting it.")

    edit_key_hash = models.CharField(max_length=64, blank=True, editable=False)
    edit_key_hint = models.CharField(max_length=16, blank=True, editable=False)

    # Layer links only: the link's own display switches.
    show_labels = models.BooleanField(default=True)
    show_icons = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(layer__isnull=False, map__isnull=True) | Q(layer__isnull=True, map__isnull=False)),
                name="share_link_exactly_one_target",
            ),
        ]

    def __str__(self):
        return f"{self.kind} link to {self.target_name} ({self.token[:6]}…)"

    @property
    def kind(self) -> str:
        return self.Kind.MAP if self.map_id else self.Kind.LAYER

    @property
    def target(self):
        return self.map if self.map_id else self.layer

    @property
    def target_name(self) -> str:
        target = self.target
        return target.name if target else ""

    @property
    def owner_id(self):
        target = self.target
        return target.owner_id if target else None

    @property
    def editable(self) -> bool:
        return bool(self.edit_key_hash)

    @property
    def is_expired(self) -> bool:
        return self.expires_at is not None and timezone.now() >= self.expires_at


class ShareLinkUsage(models.Model):
    """Per-day tile request counter for one share link."""

    link = models.ForeignKey(ShareLink, on_delete=models.CASCADE, related_name="usage")
    date = models.DateField()
    request_count = models.PositiveBigIntegerField(default=0)
    last_request_at = models.DateTimeField()

    class Meta:
        ordering = ["-date"]
        constraints = [models.UniqueConstraint(fields=["link", "date"], name="share_link_usage_unique")]

    def __str__(self):
        return f"{self.link} {self.date}: {self.request_count}"


class ShareLinkChange(models.Model):
    """Audit row for one display switch saved through an edit key."""

    link = models.ForeignKey(ShareLink, on_delete=models.CASCADE, related_name="changes")
    layer = models.ForeignKey("layers.LayerInfo", on_delete=models.SET_NULL, null=True, blank=True)
    field = models.CharField(max_length=20)
    old_value = models.JSONField(null=True)
    new_value = models.JSONField(null=True)
    remote_addr = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.field}: {self.old_value} → {self.new_value}"
