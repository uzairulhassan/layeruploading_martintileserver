"""Share link secrets, expiry and usage.

A share link is a capability URL ``/s/<token>``: anyone holding it can view.
An optional edit key (sent as ``X-GeoLayers-Edit-Key``) additionally allows the
display switches (layer on/off, labels, icons, opacity) to be saved back.
Only a SHA-256 hash of the edit key is stored.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import connection
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from rest_framework import serializers

logger = logging.getLogger(__name__)

EDIT_KEY_PREFIX = "glk_"
EDIT_KEY_HINT_LENGTH = len(EDIT_KEY_PREFIX) + 4
LAST_USED_RESOLUTION = timedelta(seconds=60)

DENY_STATUS = {"not_found": 404, "blocked": 403, "expired": 410}
DENY_MESSAGE = {
    "not_found": "This share link doesn't exist or was revoked.",
    "blocked": "This share link has been blocked.",
    "expired": "This share link has expired.",
}


def generate_share_token() -> str:
    """22 URL-safe characters (128 bits of randomness)."""
    return secrets.token_urlsafe(16)


def generate_edit_key() -> str:
    return EDIT_KEY_PREFIX + secrets.token_urlsafe(24)


def hash_edit_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def edit_key_matches(link, provided: str) -> bool:
    if not link.edit_key_hash or not provided:
        return False
    return constant_time_compare(hash_edit_key(provided), link.edit_key_hash)


def share_link_max_ttl() -> timedelta:
    days = max(1, int(getattr(settings, "SHARE_LINK_MAX_TTL_DAYS", 365) or 365))
    return timedelta(days=days)


def validate_share_expires_at(value):
    """``None`` never expires (still revocable). Finite values: future, within the max TTL."""
    if value is None:
        return value
    now = timezone.now()
    if value <= now:
        raise serializers.ValidationError("Pick an expiry date in the future.")
    max_ttl = share_link_max_ttl()
    if value > now + max_ttl:
        raise serializers.ValidationError(f"Expiry cannot be more than {max_ttl.days} days from now.")
    return value


def check_link_status(link) -> str:
    """Return a deny code (``not_found`` / ``blocked`` / ``expired``) or ``""`` when usable."""
    if link is None:
        return "not_found"
    if link.is_blocked:
        return "blocked"
    if link.is_expired:
        return "expired"
    return ""


def record_usage(link) -> None:
    """One atomic upsert per tile, plus a throttled ``last_used_at``. Never blocks tiles."""
    now = timezone.now()
    table = link.usage.model._meta.db_table
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO {table} (link_id, date, request_count, last_request_at)
                VALUES (%s, %s, 1, %s)
                ON CONFLICT (link_id, date)
                DO UPDATE SET request_count = {table}.request_count + 1,
                              last_request_at = EXCLUDED.last_request_at
                """,
                [link.pk, timezone.localdate(now), now],
            )
        if link.last_used_at is None or now - link.last_used_at >= LAST_USED_RESOLUTION:
            type(link).objects.filter(pk=link.pk).update(last_used_at=now)
    except Exception:  # pragma: no cover - usage logging must not take tiles down
        logger.exception("Could not record usage for share link %s", link.pk)


def public_share_url(request, token: str) -> str:
    """Absolute ``/s/<token>`` for copying. ``SHARE_PUBLIC_BASE_URL`` wins over the request host."""
    base = (getattr(settings, "SHARE_PUBLIC_BASE_URL", "") or "").strip()
    if not base:
        base = request.build_absolute_uri("/") if request is not None else "/"
    return f"{base.rstrip('/')}/s/{token}"
