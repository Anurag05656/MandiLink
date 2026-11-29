"""Phase 1 demo-history service, command and DEBUG guard tests."""

import random
from datetime import timedelta
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.prices.models import Commodity, Market, PriceRecord
from apps.prices.selectors import include_demo
from apps.prices.services.demo import DemoHistoryError, clear_demo_history, seed_demo_history

# Relative to "now": the command under test uses timezone.localdate(), so a
# fixed calendar date here breaks as soon as the real date rolls over.
TODAY = timezone.localdate()


@pytest.fixture
def real_row(db):
    commodity = Commodity.objects.create(name="Onion")
    market = Market.objects.create(
        state="Maharashtra", district="Nashik", name="Nashik APMC"
    )
    return PriceRecord.objects.create(
        commodity=commodity,
        market=market,
        variety="Bold",
        grade="FAQ",
        arrival_date=TODAY,
        min_price=Decimal("2900.00"),
        max_price=Decimal("3100.00"),
        modal_price=Decimal("3000.00"),
    )


def test_include_demo_only_in_debug(settings):
    settings.DEBUG = True
    assert include_demo() is True
    settings.DEBUG = False
    assert include_demo() is False


def test_command_refuses_when_debug_is_false(settings):
    settings.DEBUG = False
    with pytest.raises(CommandError, match="DEBUG=False"):
        call_command("seed_demo_history", "--days", "5")
    with pytest.raises(CommandError, match="DEBUG=False"):
        call_command("seed_demo_history", "--clear")
    with pytest.raises(DemoHistoryError):
        seed_demo_history(days=5)


def test_seed_generates_past_demo_rows_without_touching_real_data(settings, real_row):
    settings.DEBUG = True
    stats = seed_demo_history(days=5, rng=random.Random(7), today=TODAY)

    assert stats == {"combinations": 1, "created": 5, "updated": 0, "skipped": 0}
    demo = list(
        PriceRecord.objects.filter(source="demo").order_by("arrival_date")
    )
    assert [row.arrival_date for row in demo] == [
        TODAY - timedelta(days=offset) for offset in range(5, 0, -1)
    ]
    assert all(row.min_price <= row.modal_price <= row.max_price for row in demo)
    assert all(row.modal_price > 0 for row in demo)

    real_row.refresh_from_db()
    assert real_row.source == "api"
    assert real_row.modal_price == Decimal("3000.00")
    assert real_row.arrival_date == TODAY


def test_demo_prices_are_a_bounded_random_walk(settings, real_row):
    settings.DEBUG = True
    seed_demo_history(days=10, rng=random.Random(11), today=TODAY)
    prices = [
        row.modal_price
        for row in PriceRecord.objects.filter(source="demo").order_by("arrival_date")
    ]

    # Adjacent days (including the final step up to the real price) differ by <=2%.
    series = [*prices, real_row.modal_price]
    for previous, current in zip(series, series[1:], strict=False):
        assert abs(current / previous - Decimal("1")) <= Decimal("0.021")


def test_seed_skips_dates_that_already_have_real_rows(settings, real_row):
    settings.DEBUG = True
    past_day = TODAY - timedelta(days=2)
    past_real = PriceRecord.objects.create(
        commodity=real_row.commodity,
        market=real_row.market,
        variety=real_row.variety,
        grade=real_row.grade,
        arrival_date=past_day,
        modal_price=Decimal("2750.00"),
    )
    stats = seed_demo_history(days=3, rng=random.Random(3), today=TODAY)

    assert stats["skipped"] == 1
    assert PriceRecord.objects.filter(source="demo").count() == 2
    past_real.refresh_from_db()
    assert past_real.source == "api"
    assert past_real.modal_price == Decimal("2750.00")


def test_clear_removes_only_demo_rows(settings, real_row):
    settings.DEBUG = True
    seed_demo_history(days=4, rng=random.Random(2), today=TODAY)
    output = StringIO()
    call_command("seed_demo_history", "--clear", stdout=output)

    assert "Deleted 4 demo price rows." in output.getvalue()
    assert PriceRecord.objects.filter(source="demo").count() == 0
    assert PriceRecord.objects.filter(source="api").count() == 1
    assert clear_demo_history() == 0


def test_command_seeds_with_default_days_and_bounds_input(settings, real_row):
    settings.DEBUG = True
    output = StringIO()
    call_command("seed_demo_history", stdout=output)

    assert "45 created" in output.getvalue()
    assert PriceRecord.objects.filter(source="demo").count() == 45
    with pytest.raises(CommandError, match="between 1 and 365"):
        call_command("seed_demo_history", "--days", "0")


def test_no_real_rows_means_no_demo_rows(settings, db):
    settings.DEBUG = True
    assert seed_demo_history(days=5)["combinations"] == 0
    assert PriceRecord.objects.count() == 0
