"""Phase 3.1 verification: selectors, demo visibility, trend API and N+1."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.prices.models import Commodity, Market, PriceRecord, SourceChoices
from apps.prices.selectors import daily_average_series, latest_prices, top_movers

TODAY = timezone.localdate()


def add(
    commodity,
    market,
    days_ago,
    modal,
    *,
    variety="Bold",
    grade="FAQ",
    source=SourceChoices.API,
):
    return PriceRecord.objects.create(
        commodity=commodity,
        market=market,
        variety=variety,
        grade=grade,
        arrival_date=TODAY - timedelta(days=days_ago),
        modal_price=Decimal(modal),
        min_price=Decimal(modal) - 50,
        max_price=Decimal(modal) + 50,
        source=source,
    )


@pytest.fixture(autouse=True)
def fresh_cache():
    cache.clear()
    yield
    cache.clear()


# --------------------------------------------------------------- check 1
@pytest.fixture
def identity_data(db):
    onion = Commodity.objects.create(name="Onion")
    nashik = Market.objects.create(state="Maharashtra", district="Nashik", name="Nashik")
    pune = Market.objects.create(state="Maharashtra", district="Pune", name="Pune")
    add(onion, nashik, 1, 2000)
    add(onion, nashik, 0, 2200)
    add(onion, nashik, 0, 2300, variety="Small")
    add(onion, nashik, 0, 2400, grade="A")
    add(onion, pune, 1, 1900)
    add(onion, pune, 0, 2100)


@override_settings(DEBUG=False)
def test_latest_prices_one_row_per_market_commodity_variety_grade(identity_data):
    rows = list(latest_prices())
    identities = {(row.market_id, row.commodity_id, row.variety, row.grade) for row in rows}

    assert len(rows) == 4
    assert len(identities) == 4
    assert {row.arrival_date for row in rows} == {TODAY}
    assert {row.modal_price for row in rows} == {
        Decimal("2200.00"),
        Decimal("2300.00"),
        Decimal("2400.00"),
        Decimal("2100.00"),
    }
    # select_related must make these lookups free (see the N+1 check below).
    assert {row.market.name for row in rows} == {"Nashik", "Pune"}
    assert {row.commodity.name for row in rows} == {"Onion"}


# --------------------------------------------------------------- check 2
@pytest.fixture
def demo_data(db):
    onion = Commodity.objects.create(name="Onion")
    tomato = Commodity.objects.create(name="Tomato")
    nashik = Market.objects.create(state="MH", district="Nashik", name="Nashik")
    pune = Market.objects.create(state="MH", district="Pune", name="Pune")
    add(onion, nashik, 1, 3000)
    add(onion, nashik, 0, 9000, source=SourceChoices.DEMO)
    add(onion, pune, 0, 3100)
    add(tomato, nashik, 0, 100, source=SourceChoices.DEMO)


@override_settings(DEBUG=False)
def test_demo_rows_excluded_in_production(demo_data):
    rows = list(latest_prices())

    assert {row.modal_price for row in rows} == {Decimal("3000.00"), Decimal("3100.00")}
    assert all(row.source == SourceChoices.API for row in rows)
    assert not any(row.commodity.name == "Tomato" for row in rows)
    assert daily_average_series("tomato") == []


@override_settings(DEBUG=True)
def test_demo_rows_included_in_debug(demo_data):
    rows = list(latest_prices())

    assert any(
        row.source == SourceChoices.DEMO and row.modal_price == Decimal("9000.00")
        for row in rows
    )
    assert any(row.commodity.name == "Tomato" for row in rows)
    assert [row["avg_modal"] for row in daily_average_series("tomato")] == [
        Decimal("100.00")
    ]


# --------------------------------------------------------------- check 3
@pytest.fixture
def series_data(db):
    onion = Commodity.objects.create(name="Onion")
    m1 = Market.objects.create(state="S", district="D", name="M1")
    m2 = Market.objects.create(state="S", district="D", name="M2")
    m3 = Market.objects.create(state="S", district="D", name="M3")
    # Hand-computed daily averages: (100+200)/2=150, (200+300+400)/3=300,
    # (300+500)/2=400. Prices are deliberately not sequential across dates.
    add(onion, m1, 2, 100)
    add(onion, m2, 2, 200)
    add(onion, m1, 1, 200)
    add(onion, m2, 1, 300)
    add(onion, m3, 1, 400)
    add(onion, m1, 0, 300)
    add(onion, m3, 0, 500)


@override_settings(DEBUG=False)
def test_daily_average_series_sorted_ascending_with_hand_computed_averages(series_data):
    series = daily_average_series("onion", days=5)

    assert [row["date"] for row in series] == [
        TODAY - timedelta(days=2),
        TODAY - timedelta(days=1),
        TODAY,
    ]
    assert [(row["avg_modal"], row["min"], row["max"]) for row in series] == [
        (Decimal("150.00"), Decimal("100.00"), Decimal("200.00")),
        (Decimal("300.00"), Decimal("200.00"), Decimal("400.00")),
        (Decimal("400.00"), Decimal("300.00"), Decimal("500.00")),
    ]
    assert len(daily_average_series("onion", days=2)) == 2


# --------------------------------------------------------------- check 4
@pytest.fixture
def movers_data(db):
    m = Market.objects.create(state="S", district="D", name="M")
    onion = Commodity.objects.create(name="Onion")
    wheat = Commodity.objects.create(name="Wheat")
    bajra = Commodity.objects.create(name="Bajra")
    maize = Commodity.objects.create(name="Maize")
    add(onion, m, 1, 1000)
    add(onion, m, 0, 1100)  # +10.00%
    add(wheat, m, 1, 2000)
    add(wheat, m, 0, 1800)  # -10.00%
    add(bajra, m, 0, 500)  # only one date -> skip
    add(maize, m, 1, 4000)
    add(maize, m, 0, 4000)  # 0% -> neither gainer nor loser


@override_settings(DEBUG=False)
def test_top_movers_skips_short_history_and_computes_percentages(movers_data):
    movers = top_movers(days=1, limit=5)

    assert [(row["slug"], row["change_pct"]) for row in movers["gainers"]] == [
        ("onion", Decimal("10.00"))
    ]
    assert [(row["slug"], row["change_pct"]) for row in movers["losers"]] == [
        ("wheat", Decimal("-10.00"))
    ]
    seen = {row["slug"] for row in movers["gainers"] + movers["losers"]}
    assert "bajra" not in seen  # insufficient history
    assert "maize" not in seen  # no movement
    assert movers["gainers"][0]["previous_date"] == TODAY - timedelta(days=1)


# --------------------------------------------------------------- check 5
@override_settings(DEBUG=False)
def test_trend_api_validation_status_codes_and_cache(
    client, series_data, django_assert_num_queries
):
    url = reverse("prices:trend")
    params = {"commodity": "onion", "days": "5"}

    with django_assert_num_queries(3):
        first = client.get(url, params)
    assert first.status_code == 200
    payload = first.json()
    assert payload == {
        "labels": [
            (TODAY - timedelta(days=2)).isoformat(),
            (TODAY - timedelta(days=1)).isoformat(),
            TODAY.isoformat(),
        ],
        "avg": [150.0, 300.0, 400.0],
        "min": [100.0, 200.0, 300.0],
        "max": [200.0, 400.0, 500.0],
    }

    with django_assert_num_queries(0):
        second = client.get(url, params)
    assert second.json() == payload

    for bad_days in ("abc", "-1", "0", "366"):
        assert client.get(url, {"commodity": "onion", "days": bad_days}).status_code == 400
    assert client.get(url, {"commodity": "no-such-crop"}).status_code == 404


# --------------------------------------------------------------- check 6
@pytest.mark.parametrize("row_count", [10, 100])
@override_settings(DEBUG=False)
def test_latest_prices_query_count_is_constant(
    db, django_assert_num_queries, row_count
):
    onion = Commodity.objects.create(name="Onion")
    markets = [
        Market.objects.create(state="S", district="D", name=f"M{i}") for i in range(5)
    ]
    for i in range(row_count):
        market = markets[i % 5]
        add(onion, market, 1, 1000 + i, variety=f"V{i // 5}")
        add(onion, market, 0, 1100 + i, variety=f"V{i // 5}")

    with django_assert_num_queries(1):
        rows = list(latest_prices())
        assert len(rows) == row_count
        assert all(row.market.name and row.commodity.name for row in rows)
