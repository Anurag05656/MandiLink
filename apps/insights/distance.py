"""Free, fail-safe road-distance lookup for the Best Market Finder.

Geocoding uses OpenStreetMap Nominatim and routing uses OSRM's public demo
endpoint. Both are plain HTTP and need no API key, but they are shared services:
responses are cached and requests are throttled. A failed lookup returns
``None`` for that destination, so the caller can fall back to the farmer's flat
estimate instead of inventing a distance.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from hashlib import sha1
from typing import Any

import httpx
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

DISTANCE_SOURCE = "OpenStreetMap / OSRM"
CENT = Decimal("0.01")


class DistanceUnavailable(RuntimeError):
    """A provider call failed or returned an unusable value."""


def _setting(name: str, default: Any) -> Any:
    return getattr(settings, name, default)


def _decimal(value: Any, *, field: str) -> Decimal:
    """Parse a provider number; never guess a value when it is malformed."""
    if isinstance(value, bool) or value is None:
        raise DistanceUnavailable(f"{field} is missing")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise DistanceUnavailable(f"{field} is not numeric") from exc
    if not number.is_finite():
        raise DistanceUnavailable(f"{field} is not finite")
    return number


def _normalise(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


def _cache_key(prefix: str, *parts: Any) -> str:
    raw = "|".join(_normalise(part) for part in parts)
    digest = sha1(raw.encode("utf-8")).hexdigest()
    return f"mandilink:distance:{prefix}:{digest}"


def _wait_for_slot() -> None:
    """Keep shared public providers under one request per second by default."""
    interval = float(_setting("DISTANCE_MIN_INTERVAL_SECONDS", 1.0))
    if interval <= 0:
        return
    key = "mandilink:distance:last-request"
    while True:
        now = time.monotonic()
        last = cache.get(key)
        if last is None or now - float(last) >= interval:
            cache.set(key, now, int(interval) + 1)
            return
        time.sleep(min(interval - (now - float(last)), interval))


class DistanceLookup:
    """Geocode and route calls. ``http_client`` can be a fake in tests."""

    def __init__(self, http_client: Any | None = None) -> None:
        self._http_client = http_client
        self._owns_client = http_client is None

    def close(self) -> None:
        if self._owns_client and self._http_client is not None:
            self._http_client.close()

    def _fetch_json(self, url: str, params: dict[str, Any]) -> Any:
        headers = {
            "User-Agent": str(_setting("DISTANCE_USER_AGENT", "MandiLink/1.0")),
            "Accept": "application/json",
        }
        timeout = float(_setting("DISTANCE_TIMEOUT", 8.0))
        if self._http_client is None:
            self._http_client = httpx.Client(timeout=timeout, headers=headers)
        _wait_for_slot()
        try:
            response = self._http_client.get(
                url, params=params, headers=headers, timeout=timeout
            )
        except httpx.HTTPError as exc:
            # Log only the error type; provider URLs can contain place names.
            raise DistanceUnavailable(type(exc).__name__) from exc
        status = getattr(response, "status_code", None)
        if status != 200:
            raise DistanceUnavailable(f"HTTP {status}")
        try:
            return response.json()
        except ValueError as exc:
            raise DistanceUnavailable("non-JSON response") from exc

    def geocode(self, place: str, state: str | None = None) -> tuple[Decimal, Decimal]:
        """Return ``(latitude, longitude)`` for an Indian district or market."""
        place = _normalise(place)
        if not place:
            raise DistanceUnavailable("place is blank")
        state = _normalise(state)
        query = ", ".join(part for part in (place, state, "India") if part)
        key = _cache_key("geocode", query)
        cached = cache.get(key)
        if cached is not None:
            return Decimal(str(cached[0])), Decimal(str(cached[1]))

        payload = self._fetch_json(
            str(_setting("DISTANCE_GEOCODE_URL", "")),
            {
                "q": query,
                "format": "jsonv2",
                "limit": 1,
                "countrycodes": "in",
            },
        )
        if not isinstance(payload, list) or not payload:
            raise DistanceUnavailable("no geocode match")
        first = payload[0]
        if not isinstance(first, dict):
            raise DistanceUnavailable("unexpected geocode shape")
        latitude = _decimal(first.get("lat"), field="latitude")
        longitude = _decimal(first.get("lon"), field="longitude")
        if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
            raise DistanceUnavailable("coordinates out of range")

        result = (str(latitude), str(longitude))
        cache.set(key, result, int(_setting("DISTANCE_CACHE_TTL", 0)))
        return latitude, longitude

    def road_distance_km(
        self,
        origin: str,
        destination: str,
        *,
        origin_state: str | None = None,
        destination_state: str | None = None,
    ) -> Decimal:
        """Return a real road distance in km, rounded to two decimals."""
        origin_point = self.geocode(origin, origin_state)
        destination_point = self.geocode(destination, destination_state)
        key = _cache_key(
            "route",
            *origin_point,
            *destination_point,
        )
        cached = cache.get(key)
        if cached is not None:
            return Decimal(str(cached))

        origin_lon, origin_lat = origin_point[1], origin_point[0]
        destination_lon, destination_lat = destination_point[1], destination_point[0]
        coordinates = (
            f"{origin_lon},{origin_lat};{destination_lon},{destination_lat}"
        )
        base_url = str(_setting("DISTANCE_ROUTE_URL", "")).rstrip("/")
        payload = self._fetch_json(
            f"{base_url}/{coordinates}",
            {"overview": "false", "steps": "false", "alternatives": "false"},
        )
        routes = payload.get("routes") if isinstance(payload, dict) else None
        if not isinstance(routes, list) or not routes:
            raise DistanceUnavailable("no route found")
        first = routes[0]
        if not isinstance(first, dict):
            raise DistanceUnavailable("unexpected route shape")
        metres = _decimal(first.get("distance"), field="route distance")
        if metres < 0:
            raise DistanceUnavailable("negative route distance")
        km = (metres / Decimal(1000)).quantize(CENT, rounding=ROUND_HALF_UP)
        maximum = Decimal(str(_setting("DISTANCE_MAX_KM", 4000)))
        if km > maximum:
            raise DistanceUnavailable("route distance out of range")

        cache.set(key, str(km), int(_setting("DISTANCE_CACHE_TTL", 0)))
        return km


def road_distances(
    origin: str,
    origin_state: str | None,
    destinations: Iterable[tuple[str, str | None]],
) -> dict[tuple[str, str | None], Decimal | None]:
    """Look up each destination independently; one failure must not hide prices."""
    lookup = DistanceLookup()
    distances: dict[tuple[str, str | None], Decimal | None] = {}
    try:
        for destination, state in destinations:
            key = (destination, state)
            if key in distances:
                continue
            try:
                distances[key] = lookup.road_distance_km(
                    origin,
                    destination,
                    origin_state=origin_state,
                    destination_state=state,
                )
            except DistanceUnavailable as exc:
                logger.warning("Distance lookup failed for %s: %s", destination, exc)
                distances[key] = None
    finally:
        lookup.close()
    return distances


__all__ = [
    "DISTANCE_SOURCE",
    "DistanceLookup",
    "DistanceUnavailable",
    "road_distances",
]
