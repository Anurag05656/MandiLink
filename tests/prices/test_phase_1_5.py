"""Phase 1.5 verification: demo-history command guarantees."""

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.utils import timezone

from apps.prices.models import Commodity, Market, PriceRecord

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
        min_price=1250,
        max_price=1550,
        modal_price=1400,
    )


# ------------------------------------------------------------------- check 1
@override_settings(DEBUG=False)
def test_debug_false_refuses_and_creates_nothing(real_row):
    with pytest.raises(CommandError):
        call_command("seed_demo_history", "--days", "5")

    assert PriceRecord.objects.count() == 1
    assert PriceRecord.objects.filter(source="api").count() == 1
    assert PriceRecord.objects.filter(source="demo").count() == 0


# ------------------------------------------------------------------- check 2
@override_settings(DEBUG=True)
def test_debug_true_creates_only_demo_rows_and_preserves_api_rows(real_row):
    call_command("seed_demo_history", "--days", "5")

    assert PriceRecord.objects.filter(source="demo").count() == 5
    assert PriceRecord.objects.filter(source="api").count() == 1
    assert PriceRecord.objects.exclude(source="api").count() == 5

    real_row.refresh_from_db()
    assert real_row.modal_price == 1400
    assert real_row.source == "api"


# ------------------------------------------------------------------- check 3
@override_settings(DEBUG=True)
def test_generated_rows_are_past_dated_and_well_ordered_prices(real_row):
    call_command("seed_demo_history", "--days", "5")

    demo = list(PriceRecord.objects.filter(source="demo"))
    assert demo
    for row in demo:
        assert row.arrival_date < timezone.localdate()
        assert row.min_price is not None
        assert row.modal_price is not None
        assert row.max_price is not None
        assert row.min_price <= row.modal_price <= row.max_price


# ------------------------------------------------------------------- check 4
@override_settings(DEBUG=True)
def test_clear_removes_only_demo_rows(real_row):
    call_command("seed_demo_history", "--days", "5")
    call_command("seed_demo_history", "--clear")

    assert PriceRecord.objects.filter(source="demo").count() == 0
    assert PriceRecord.objects.filter(source="api").count() == 1
    assert PriceRecord.objects.count() == 1


# ------------------------------------------------------------------- check 5
@override_settings(DEBUG=True)
def test_running_twice_does_not_create_duplicates(real_row):
    call_command("seed_demo_history", "--days", "5")
    call_command("seed_demo_history", "--days", "5")

    demo = PriceRecord.objects.filter(source="demo")
    identities = set(
        demo.values_list("market", "commodity", "variety", "grade", "arrival_date")
    )
    assert demo.count() == 5
    assert len(identities) == 5
    assert PriceRecord.objects.filter(source="api").count() == 1
