"""Tests that the insight services read through prices selectors before delegating."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.insights import distance, services
from apps.prices.models import MSP, Commodity, Market, PriceRecord


@pytest.fixture(autouse=True)
def production_data_only(settings):
    settings.DEBUG = False


@pytest.fixture
def onion_data(db):
    onion = Commodity.objects.create(name="Onion")
    pune = Market.objects.create(state="Maharashtra", district="Pune", name="Pune APMC")
    delhi = Market.objects.create(state="Delhi", district="Delhi", name="Delhi APMC")
    return onion, pune, delhi


def record(commodity, market, days_ago, modal, *, source="api", variety=""):
    return PriceRecord.objects.create(
        commodity=commodity,
        market=market,
        arrival_date=timezone.localdate() - timedelta(days=days_ago),
        modal_price=Decimal(str(modal)),
        source=source,
        variety=variety,
    )


def test_price_change_uses_nearest_earlier_date(onion_data):
    onion, pune, _ = onion_data
    record(onion, pune, 7, 1000)
    record(onion, pune, 1, 1050)
    record(onion, pune, 0, 1100)

    assert services.price_change(onion, days=7) == pytest.approx(10.0)
    assert services.price_change(onion, days=1) == pytest.approx(50 / 1050 * 100)


def test_spread_reads_latest_market_prices(onion_data):
    onion, pune, delhi = onion_data
    record(onion, pune, 0, 1000)
    record(onion, delhi, 0, 1200)

    assert services.spread(onion) == Decimal("200.00")


def test_volatility_uses_daily_averages(onion_data):
    onion, pune, _ = onion_data
    record(onion, pune, 1, 100)
    record(onion, pune, 0, 110)

    assert services.volatility(onion, days=2) == pytest.approx(5 / 105)


def test_sell_signal_uses_stored_history(onion_data):
    onion, pune, _ = onion_data
    for days_ago in range(7):
        record(onion, pune, days_ago, 1000)

    result = services.sell_signal(onion, days=7)

    assert result["code"] == "near"
    assert result["ratio"] == pytest.approx(1.0)
    assert result["message"].endswith("Not financial advice.")


def test_sell_signal_becomes_above_with_a_spike(onion_data):
    onion, pune, _ = onion_data
    for days_ago in range(1, 8):
        record(onion, pune, days_ago, 1000)
    record(onion, pune, 0, 1100)

    assert services.sell_signal(onion, days=7)["code"] == "above"


def test_msp_gap_combines_selector_and_pure_function(onion_data):
    onion, pune, _ = onion_data
    record(onion, pune, 0, 1030)
    MSP.objects.create(
        commodity=onion,
        season="Rabi",
        marketing_year="2026-27",
        price_per_quintal=Decimal("1000.00"),
        source_url="https://example.gov.in/official",
    )

    result = services.msp_gap(onion)

    assert result["status"] == "above"
    assert result["pct"] == pytest.approx(3.0)


def test_best_markets_uses_latest_market_rows(onion_data):
    onion, pune, delhi = onion_data
    record(onion, pune, 0, 3000)
    record(onion, delhi, 0, 3200)

    ranked = services.best_markets(
        onion,
        quantity_qtl=2,
        own_district="Pune",
        transport_cost_per_qtl=100,
    )

    assert [row["name"] for row in ranked] == ["Delhi APMC", "Pune APMC"]
    assert ranked[0]["net_per_qtl"] == Decimal("3100.00")
    assert ranked[0]["total"] == Decimal("6200.00")
    assert ranked[0]["gain_vs_local"] == Decimal("100.00")


def test_best_markets_uses_real_distance_when_rate_supplied(onion_data, monkeypatch):
    onion, _pune, _delhi = onion_data
    record(onion, _pune, 0, 3000)
    record(onion, _delhi, 0, 3200)
    calls = {}

    def fake_distances(origin, origin_state, destinations):
        calls["args"] = (origin, origin_state, destinations)
        return {("Delhi", "Delhi"): Decimal("120.00")}

    monkeypatch.setattr(distance, "road_distances", fake_distances)

    ranked = services.best_markets(
        onion,
        quantity_qtl=2,
        own_district="Pune",
        transport_cost_per_qtl=100,
        rate_per_qtl_km=2,
    )
    delhi = next(row for row in ranked if row["name"] == "Delhi APMC")

    assert calls["args"] == (
        "Pune",
        None,
        [("Delhi", "Delhi")],
    )
    assert delhi["transport_per_qtl"] == Decimal("240.00")
    assert delhi["transport_basis"] == "distance"
    assert delhi["distance_km"] == Decimal("120.00")
    assert delhi["distance_source"] == distance.DISTANCE_SOURCE
    assert delhi["net_per_qtl"] == Decimal("2960.00")


def test_best_markets_falls_back_when_distance_is_unavailable(onion_data, monkeypatch):
    onion, _pune, _delhi = onion_data
    record(onion, _pune, 0, 3000)
    record(onion, _delhi, 0, 3200)
    monkeypatch.setattr(
        distance,
        "road_distances",
        lambda *_args, **_kwargs: {("Delhi", "Delhi"): None},
    )

    ranked = services.best_markets(
        onion,
        quantity_qtl=1,
        own_district="Pune",
        transport_cost_per_qtl=100,
        rate_per_qtl_km=2,
    )

    delhi = next(row for row in ranked if row["name"] == "Delhi APMC")
    assert delhi["transport_per_qtl"] == Decimal("100.00")
    assert delhi["transport_basis"] == "flat"
    assert delhi["distance_km"] is None


def test_demo_rows_are_ignored_in_production(onion_data):
    onion, pune, _ = onion_data
    record(onion, pune, 0, 9000, source="demo", variety="Demo")
    record(onion, pune, 0, 1000)

    assert services.spread(onion) == Decimal("0.00")
