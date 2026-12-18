"""Share-link policy helpers (capability URLs; revoke/block/expiry remain the controls)."""
from __future__ import annotations

import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import connection
from django.utils import timezone
from rest_framework import serializers


logger = logging.getLogger(__name__)
LAST_USED_RESOLUTION = timedelta(seconds=60)


def generate_share_token() -> str:
    """URL-safe token (~256 bits). Length fits ``CharField(max_length=64)``."""
    return secrets.token_urlsafe(32)


def share_link_max_ttl() -> timedelta:
    days = max(1, int(getattr(settings, "SHARE_LINK_MAX_TTL_DAYS", 365) or 365))
    return timedelta(days=days)


def validate_share_expires_at(value):
    """Validate share-link expiry.

    ``None`` = no expiry (permanent until revoked/blocked). That path is intentional for
    long-lived embeds; the UI warns owners to treat the URL like a secret.

    Finite values must be in the future and within ``SHARE_LINK_MAX_TTL_DAYS``.
    """
    if value is None:
        return value
    now = timezone.now()
    if value <= now:
        raise serializers.ValidationError("Pick an expiry date in the future.")
    max_ttl = share_link_max_ttl()
    if value > now + max_ttl:
        raise serializers.ValidationError(
            f"Expiry cannot be more than {max_ttl.days} days from now."
        )
    return value


def check_link_status(link):
    """Return the resolved link and its denial code, if any."""
    if link is None:
        return None, "not_found"
    if link.is_blocked:
        return link, "blocked"
    if link.is_expired:
        return link, "expired"
    return link, ""


def record_share_link_usage(link) -> None:
    """One atomic upsert per tile, plus a throttled last_used_at. Never blocks tiles."""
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
    except Exception:  # pragma: no cover - logging must not take tiles down
        logger.exception("Could not record usage for share link %s", link.pk)
