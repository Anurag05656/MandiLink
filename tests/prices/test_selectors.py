"""Unit tests for read-only price selectors and the trend endpoint."""

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.prices.models import Commodity, Market, PriceRecord, SourceChoices, SyncLog, SyncStatus
from apps.prices.selectors import (
    commodities_list,
    commodity_snapshot,
    daily_average_series,
    distinct_states,
    districts_for,
    freshness_status,
    include_demo,
    latest_prices,
    latest_sync,
    top_movers,
)

TODAY = timezone.localdate()


def make_record(
    commodity,
    market,
    offset,
    modal,
    *,
    source=SourceChoices.API,
    variety="Bold",
    grade="FAQ",
):
    return PriceRecord.objects.create(
        commodity=commodity,
        market=market,
        variety=variety,
        grade=grade,
        arrival_date=TODAY - timedelta(days=offset),
        min_price=Decimal(modal) - 100,
        max_price=Decimal(modal) + 100,
        modal_price=Decimal(modal),
        source=source,
    )


@pytest.fixture
def price_data(db):
    onion = Commodity.objects.create(name="Onion")
    wheat = Commodity.objects.create(name="Wheat")
    bajra = Commodity.objects.create(name="Bajra")
    maize = Commodity.objects.create(name="Maize")
    tomato = Commodity.objects.create(name="Tomato")

    nashik = Market.objects.create(state="Maharashtra", district="Nashik", name="Nashik APMC")
    pune = Market.objects.create(state="Maharashtra", district="Pune", name="Pune APMC")
    indore = Market.objects.create(
        state="Madhya Pradesh", district="Indore", name="Indore APMC"
    )

    make_record(onion, nashik, 1, 3000)
    make_record(onion, nashik, 0, 3300)
    make_record(onion, indore, 1, 2600)
    make_record(onion, indore, 0, 2700)

    make_record(wheat, indore, 8, 1500)
    make_record(wheat, indore, 1, 1800)
    make_record(wheat, indore, 0, 2000)
    make_record(wheat, nashik, 0, 100, source=SourceChoices.DEMO, variety="Demo")

    make_record(bajra, pune, 0, 2500)
    make_record(maize, pune, 1, 2200)
    make_record(maize, pune, 0, 2000)
    make_record(tomato, pune, 0, 50, source=SourceChoices.DEMO)

    return {
        "onion": onion,
        "wheat": wheat,
        "bajra": bajra,
        "maize": maize,
        "tomato": tomato,
        "nashik": nashik,
        "pune": pune,
        "indore": indore,
    }


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()
    yield
    cache.clear()


# --------------------------------------------------------------- latest_prices
@override_settings(DEBUG=False)
def test_latest_prices_returns_one_row_per_identity(price_data):
    rows = list(latest_prices(commodity="onion"))

    assert len(rows) == 2  # Nashik + Indore, latest date only
    assert {row.market.name for row in rows} == {"Nashik APMC", "Indore APMC"}
    assert all(row.arrival_date == TODAY for row in rows)
    assert all(row.modal_price in (Decimal("3300.00"), Decimal("2700.00")) for row in rows)
    assert all(hasattr(row, "market") and hasattr(row, "commodity") for row in rows)


@override_settings(DEBUG=False)
def test_latest_prices_filters_and_ordering(price_data):
    assert len(list(latest_prices(state="maharashtra"))) == 3
    assert len(list(latest_prices(district="nashik"))) == 1
    assert [row.commodity.name for row in latest_prices(search="indore")] == ["Onion", "Wheat"]

    ascending = list(latest_prices(commodity="onion", ordering="modal_price"))
    assert ascending[0].modal_price < ascending[-1].modal_price
    with pytest.raises(ValueError, match="Unsupported ordering"):
        latest_prices(ordering="secret_field")


@override_settings(DEBUG=False)
def test_demo_rows_are_hidden_in_production(price_data):
    assert "tomato" not in [c.slug for c in commodities_list()]
    assert not list(latest_prices(commodity="tomato"))
    assert include_demo() is False


@override_settings(DEBUG=True)
def test_demo_rows_are_visible_in_debug(price_data):
    assert "tomato" in [c.slug for c in commodities_list()]
    assert list(latest_prices(commodity="tomato"))
    assert include_demo() is True


# ------------------------------------------------------------- filter helpers
@override_settings(DEBUG=False)
def test_state_district_and_commodity_lists(price_data):
    assert set(distinct_states()) == {"Maharashtra", "Madhya Pradesh"}
    assert set(districts_for("maharashtra")) == {"Nashik", "Pune"}
    assert set(districts_for("Madhya Pradesh")) == {"Indore"}
    assert {"wheat", "onion"} <= {c.slug for c in commodities_list("Madhya Pradesh")}
    assert "maize" not in [c.slug for c in commodities_list("Madhya Pradesh")]


# ------------------------------------------------------------------- snapshot
@override_settings(DEBUG=False)
def test_commodity_snapshot(price_data):
    snapshot = commodity_snapshot("onion")

    assert snapshot["latest_date"] == TODAY
    assert snapshot["market_count"] == 2
    assert snapshot["avg_modal"] == Decimal("3000.00")
    assert snapshot["min_modal"] == Decimal("2700.00")
    assert snapshot["max_modal"] == Decimal("3300.00")
    assert snapshot["cheapest_market"]["name"] == "Indore APMC"
    assert snapshot["highest_market"]["name"] == "Nashik APMC"
    assert snapshot["freshness"] in {"fresh", "aging", "stale"}

    only_one = commodity_snapshot("onion", state="Maharashtra")
    assert only_one["market_count"] == 1
    assert only_one["avg_modal"] == Decimal("3300.00")


@override_settings(DEBUG=False)
def test_commodity_snapshot_without_data(price_data):
    snapshot = commodity_snapshot("missing-commodity")
    assert snapshot["latest_date"] is None
    assert snapshot["market_count"] == 0
    assert snapshot["freshness"] == "stale"


# --------------------------------------------------------------------- series
@override_settings(DEBUG=False)
def test_daily_average_series(price_data):
    series = daily_average_series("onion", days=3)

    assert [row["date"] for row in series] == [TODAY - timedelta(days=1), TODAY]
    assert series[0]["avg_modal"] == Decimal("2800.00")
    assert series[0]["min"] == Decimal("2600.00")
    assert series[0]["max"] == Decimal("3000.00")
    assert series[1]["avg_modal"] == Decimal("3000.00")
    mh_series = daily_average_series("onion", state="Maharashtra", days=3)
    assert mh_series[0]["avg_modal"] == Decimal("3000.00")
    assert daily_average_series("missing", days=3) == []

    with pytest.raises(ValueError):
        daily_average_series("onion", days=0)


# -------------------------------------------------------------------- movers
@override_settings(DEBUG=False)
def test_top_movers_day_over_day(price_data):
    movers = top_movers(days=1, limit=5)

    assert [item["slug"] for item in movers["gainers"]] == ["wheat", "onion"]
    assert [item["slug"] for item in movers["losers"]] == ["maize"]
    assert movers["gainers"][0]["change_pct"] == Decimal("11.11")
    assert movers["losers"][0]["change_pct"] == Decimal("-9.09")
    assert "bajra" not in {item["slug"] for item in movers["gainers"] + movers["losers"]}

    with pytest.raises(ValueError):
        top_movers(days=30)


@override_settings(DEBUG=False)
def test_top_movers_week_over_week_and_limit(price_data):
    movers = top_movers(days=7, limit=1, state="Madhya Pradesh")
    assert [item["slug"] for item in movers["gainers"]] == ["wheat"]
    assert movers["gainers"][0]["previous_date"] == TODAY - timedelta(days=8)


# --------------------------------------------------------- sync and freshness
def test_latest_sync_only_returns_success(price_data):
    SyncLog.objects.create(status=SyncStatus.FAILED, error="network down")
    success = SyncLog.objects.create(status=SyncStatus.SUCCESS)
    assert latest_sync() == success

    SyncLog.objects.all().delete()
    assert latest_sync() is None


def test_freshness_status_thresholds(price_data):
    today = TODAY
    assert freshness_status(today, today=today) == "fresh"
    assert freshness_status(today - timedelta(days=1), today=today) == "fresh"
    assert freshness_status(today - timedelta(days=2), today=today) == "aging"
    assert freshness_status(today - timedelta(days=3), today=today) == "aging"
    assert freshness_status(today - timedelta(days=4), today=today) == "stale"
    assert freshness_status(None, today=today) == "stale"


# -------------------------------------------------------------- trend endpoint
@override_settings(DEBUG=False)
def test_trend_endpoint_returns_validated_series(client, price_data):
    url = reverse("prices:trend")
    response = client.get(url, {"commodity": "onion", "days": "3"})

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"labels", "avg", "min", "max"}
    assert payload["labels"] == [
        (TODAY - timedelta(days=1)).isoformat(),
        TODAY.isoformat(),
    ]
    assert payload["avg"] == [2800.0, 3000.0]
    assert payload["min"] == [2600.0, 2700.0]
    assert payload["max"] == [3000.0, 3300.0]


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"commodity": ""},
        {"commodity": "onion", "days": "abc"},
        {"commodity": "onion", "days": "0"},
        {"commodity": "onion", "days": "366"},
        {"commodity": "onion", "state": "x" * 101},
    ],
)
@override_settings(DEBUG=False)
def test_trend_endpoint_bad_input_returns_400(client, price_data, params):
    assert client.get(reverse("prices:trend"), params).status_code == 400


@override_settings(DEBUG=False)
def test_trend_endpoint_unknown_commodity_returns_404(client, price_data):
    response = client.get(reverse("prices:trend"), {"commodity": "no-such-crop"})
    assert response.status_code == 404
    assert response.json()["error"] == "unknown commodity"
    assert client.post(reverse("prices:trend")).status_code == 405


@override_settings(DEBUG=False)
def test_trend_endpoint_caches_for_15_minutes(client, price_data):
    url = reverse("prices:trend")
    rows = [
        {
            "date": TODAY,
            "avg_modal": Decimal("1234.56"),
            "min": Decimal("1.00"),
            "max": Decimal("2.00"),
        }
    ]
    with patch("apps.prices.views.daily_average_series", return_value=rows) as mocked:
        client.get(url, {"commodity": "onion"})
        client.get(url, {"commodity": "onion"})
    assert mocked.call_count == 1


@override_settings(DEBUG=False)
def test_trend_endpoint_hides_demo_in_production_but_shows_in_debug(client, price_data):
    url = reverse("prices:trend")
    assert client.get(url, {"commodity": "tomato"}).json()["labels"] == []

    with override_settings(DEBUG=True):
        payload = client.get(url, {"commodity": "tomato"}).json()
    assert payload["labels"] == [TODAY.isoformat()]
