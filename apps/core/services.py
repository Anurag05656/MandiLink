"""Operational health checks used by ``/healthz`` and ``manage.py healthcheck``."""

from __future__ import annotations

import secrets
import time
from contextlib import suppress
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.utils import timezone

from apps.prices.selectors import latest_sync

CACHE_PROBE_KEY = "healthcheck:probe"
CACHE_PROBE_TTL = 30


def _database_check() -> dict[str, Any]:
    started = time.perf_counter()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception as exc:  # noqa: BLE001 - health checks must report any DB failure
        return {
            "ok": False,
            "error": type(exc).__name__,
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        }
    return {"ok": True, "latency_ms": round((time.perf_counter() - started) * 1000, 2)}


def _cache_check() -> dict[str, Any]:
    started = time.perf_counter()
    token = secrets.token_hex(8)
    ok = False
    error: str | None = None
    try:
        cache.set(CACHE_PROBE_KEY, token, CACHE_PROBE_TTL)
        ok = cache.get(CACHE_PROBE_KEY) == token
    except Exception as exc:  # noqa: BLE001 - a broken cache must not take down the page
        error = type(exc).__name__
    finally:
        with suppress(Exception):  # cleanup failures are not health failures
            cache.delete(CACHE_PROBE_KEY)
    result = {"ok": ok, "latency_ms": round((time.perf_counter() - started) * 1000, 2)}
    if error:
        result["error"] = error
    return result


def _sync_threshold(max_age_hours: float | None = None) -> float:
    threshold = max_age_hours
    if threshold is None:
        threshold = getattr(settings, "HEALTH_MAX_SYNC_AGE_HOURS", 36)
    try:
        threshold = float(threshold)
    except (TypeError, ValueError):
        threshold = 36.0
    return threshold if threshold > 0 else 36.0


def _sync_check(max_age_hours: float | None = None) -> dict[str, Any]:
    threshold = _sync_threshold(max_age_hours)
    try:
        sync = latest_sync()
    except Exception as exc:  # noqa: BLE001 - health checks must never raise
        return {
            "status": "unavailable",
            "age_hours": None,
            "last_sync_at": None,
            "max_age_hours": threshold,
            "error": type(exc).__name__,
        }
    if sync is None:
        return {
            "status": "missing",
            "age_hours": None,
            "last_sync_at": None,
            "max_age_hours": threshold,
        }

    finished = sync.finished_at or sync.started_at
    age = timezone.now() - finished
    age_hours = round(max(0.0, age.total_seconds() / 3600), 2)
    return {
        "status": "ok" if age <= timedelta(hours=threshold) else "stale",
        "age_hours": age_hours,
        "last_sync_at": finished.isoformat(),
        "max_age_hours": threshold,
        "rows_created": sync.rows_created,
        "rows_updated": sync.rows_updated,
    }


def system_health(*, max_sync_age_hours: float | None = None) -> dict[str, Any]:
    """Return a JSON-serialisable report for the DB, cache and last successful sync.

    A stale or missing sync is reported but does not mark the process unhealthy:
    the site intentionally keeps serving the last stored prices. Database and
    cache failures mark the process unhealthy.
    """
    database = _database_check()
    cache_status = _cache_check()
    if database["ok"]:
        sync = _sync_check(max_sync_age_hours)
    else:
        # Skip the ORM query when the DB probe already failed; /healthz must be
        # able to return 503 with a report instead of raising a second error.
        sync = {
            "status": "unavailable",
            "age_hours": None,
            "last_sync_at": None,
            "max_age_hours": _sync_threshold(max_sync_age_hours),
        }
    healthy = database["ok"] and cache_status["ok"]
    return {
        "status": "ok" if healthy else "error",
        "database": database,
        "cache": cache_status,
        "sync": sync,
        "checked_at": timezone.now().isoformat(),
    }
