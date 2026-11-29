"""Small cache-backed throttles for signup and failed logins."""

from __future__ import annotations

import hashlib

from django.core.cache import cache

LOGIN_LIMIT = 5
LOGIN_WINDOW_SECONDS = 10 * 60
SIGNUP_LIMIT = 10
SIGNUP_WINDOW_SECONDS = 60 * 60


def _key(prefix: str, *parts: str) -> str:
    raw = "|".join(parts)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"accounts:{prefix}:{digest}"


def _increment(key: str, timeout: int) -> int:
    """Add-or-increment without a separate race-prone get/set pair."""
    if cache.add(key, 1, timeout) is True:
        return 1
    try:
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout)
        return 1


def login_key(ip_address: str, username: str) -> str:
    return _key("login_fail", ip_address, (username or "").strip().lower())


def is_login_throttled(ip_address: str, username: str) -> bool:
    return int(cache.get(login_key(ip_address, username), 0)) >= LOGIN_LIMIT


def record_login_failure(ip_address: str, username: str) -> int:
    return _increment(login_key(ip_address, username), LOGIN_WINDOW_SECONDS)


def clear_login_failures(ip_address: str, username: str) -> None:
    cache.delete(login_key(ip_address, username))


def signup_key(ip_address: str) -> str:
    return _key("signup", ip_address)


def is_signup_throttled(ip_address: str) -> bool:
    return int(cache.get(signup_key(ip_address), 0)) >= SIGNUP_LIMIT


def record_signup(ip_address: str) -> int:
    return _increment(signup_key(ip_address), SIGNUP_WINDOW_SECONDS)


__all__ = [
    "LOGIN_LIMIT",
    "LOGIN_WINDOW_SECONDS",
    "SIGNUP_LIMIT",
    "SIGNUP_WINDOW_SECONDS",
    "clear_login_failures",
    "is_login_throttled",
    "is_signup_throttled",
    "login_key",
    "record_login_failure",
    "record_signup",
    "signup_key",
]
