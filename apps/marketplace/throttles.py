"""Cache-backed throttle for offer creation (architecture §11)."""

from __future__ import annotations

import hashlib

from django.core.cache import cache

INQUIRY_LIMIT = 10
INQUIRY_WINDOW_SECONDS = 60 * 60


def _key(user) -> str:
    raw = f"inquiry|{getattr(user, 'pk', 'anonymous')}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"marketplace:inquiry:{digest}"


def is_inquiry_throttled(user) -> bool:
    return int(cache.get(_key(user), 0)) >= INQUIRY_LIMIT


def record_inquiry(user) -> int:
    key = _key(user)
    if cache.add(key, 1, INQUIRY_WINDOW_SECONDS) is True:
        return 1
    try:
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, INQUIRY_WINDOW_SECONDS)
        return 1


__all__ = ["INQUIRY_LIMIT", "INQUIRY_WINDOW_SECONDS", "is_inquiry_throttled", "record_inquiry"]
