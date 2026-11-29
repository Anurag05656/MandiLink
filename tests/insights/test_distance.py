"""Free distance provider: parsing, caching and fail-safe behaviour."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.core.cache import cache
from django.test import override_settings

from apps.insights.distance import (
    DISTANCE_SOURCE,
    DistanceLookup,
    DistanceUnavailable,
    road_distances,
)


class FakeResponse:
    def __init__(self, payload, status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code

    def json(self):
        return self.payload


class FakeClient:
    """Minimal httpx stand-in that records calls without touching the network."""

    def __init__(self, handler) -> None:
        self.handler = handler
        self.calls: list[tuple[str, dict]] = []
        self.closed = False

    def get(self, url, *, params=None, headers=None, timeout=None):
        self.calls.append((url, params or {}))
        return self.handler(url, params or {})

    def close(self) -> None:
        self.closed = True


@pytest.fixture(autouse=True)
def fresh_cache():
    cache.clear()
    yield
    cache.clear()


@override_settings(
    DISTANCE_GEOCODE_URL="https://geo.test/search",
    DISTANCE_ROUTE_URL="https://route.test/route/v1/driving",
    DISTANCE_USER_AGENT="MandiLink tests",
    DISTANCE_MIN_INTERVAL_SECONDS=0,
    DISTANCE_CACHE_TTL=600,
)
def test_road_distance_parses_provider_values_and_caches_them():
    points = {
        "nashik": ("19.9975", "73.7898"),
        "pune": ("18.5204", "73.8567"),
    }

    def handler(url, params):
        if url.endswith("/search"):
            place = params["q"].split(",")[0]
            latitude, longitude = points[place]
            return FakeResponse([{"lat": latitude, "lon": longitude}])
        assert url.startswith("https://route.test/route/v1/driving/")
        assert params["overview"] == "false"
        return FakeResponse({"routes": [{"distance": 119500}]})

    client = FakeClient(handler)
    lookup = DistanceLookup(client)

    first = lookup.road_distance_km(
        "Nashik", "Pune", origin_state="Maharashtra", destination_state="Maharashtra"
    )
    second = lookup.road_distance_km(
        "Nashik", "Pune", origin_state="Maharashtra", destination_state="Maharashtra"
    )

    assert first == Decimal("119.50")
    assert second == first
    assert len(client.calls) == 3  # two geocodes plus one route; both cached afterwards
    assert client.calls[0][1]["countrycodes"] == "in"
    assert client.calls[0][1]["limit"] == 1


@override_settings(
    DISTANCE_GEOCODE_URL="https://geo.test/search",
    DISTANCE_ROUTE_URL="https://route.test/route/v1/driving",
    DISTANCE_MIN_INTERVAL_SECONDS=0,
)
@pytest.mark.parametrize(
    ("payload", "needle"),
    [
        ({}, "no geocode match"),
        ([{"lat": "abc", "lon": "73.8"}], "not numeric"),
        ([{"lat": "19.9", "lon": "999"}], "out of range"),
    ],
)
def test_bad_geocode_payloads_raise_instead_of_guessing(payload, needle):
    lookup = DistanceLookup(FakeClient(lambda *_: FakeResponse(payload)))

    with pytest.raises(DistanceUnavailable, match=needle):
        lookup.geocode("Nashik", "Maharashtra")


@override_settings(
    DISTANCE_GEOCODE_URL="https://geo.test/search",
    DISTANCE_ROUTE_URL="https://route.test/route/v1/driving",
    DISTANCE_MIN_INTERVAL_SECONDS=0,
    DISTANCE_MAX_KM=4000,
)
def test_implausibly_long_route_is_rejected():
    points = {"nashik": ("19.9", "73.7"), "delhi": ("28.6", "77.2")}

    def handler(url, params):
        if url.endswith("/search"):
            latitude, longitude = points[params["q"].split(",")[0]]
            return FakeResponse([{"lat": latitude, "lon": longitude}])
        return FakeResponse({"routes": [{"distance": 9000000}]})

    lookup = DistanceLookup(FakeClient(handler))

    with pytest.raises(DistanceUnavailable, match="out of range"):
        lookup.road_distance_km("Nashik", "Delhi")


def test_road_distances_isolates_one_provider_failure(monkeypatch):
    def fake_route(self, origin, destination, **kwargs):
        if destination == "Pune":
            return Decimal("100.00")
        raise DistanceUnavailable("simulated outage")

    monkeypatch.setattr(DistanceLookup, "road_distance_km", fake_route)

    result = road_distances(
        "Nashik",
        "Maharashtra",
        [("Pune", "Maharashtra"), ("Delhi", "Delhi")],
    )

    assert result == {
        ("Pune", "Maharashtra"): Decimal("100.00"),
        ("Delhi", "Delhi"): None,
    }
    assert DISTANCE_SOURCE == "OpenStreetMap / OSRM"
