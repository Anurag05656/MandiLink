"""Known-data verification for the commodity-page sell-signal card."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from html import unescape

import pytest
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.prices.models import Commodity, Market, PriceRecord, SourceChoices

TODAY = timezone.localdate()


@pytest.fixture(autouse=True)
def fresh_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def market(db):
    return Market.objects.create(
        state="Maharashtra", district="Nashik", name="Nashik APMC"
    )


def add_series(commodity, market, modals, *, source=SourceChoices.API):
    """One price per day, so the daily average is the supplied modal price."""
    for days_ago, modal in enumerate(reversed(modals)):
        value = Decimal(str(modal))
        PriceRecord.objects.create(
            commodity=commodity,
            market=market,
            variety="Bold",
            grade="FAQ",
            arrival_date=TODAY - timedelta(days=days_ago),
            min_price=value - Decimal("50"),
            modal_price=value,
            max_price=value + Decimal("50"),
            source=source,
        )


SEVEN_DAY_CASES = [
    ("above", [1000] * 6 + [1060], "Above average", "105%"),
    ("near", [1000] * 7, "Near average", "100%"),
    ("below", [1000] * 6 + [940], "Below average", "95%"),
]


@pytest.mark.parametrize(("slug", "modals", "chip", "pct"), SEVEN_DAY_CASES)
@override_settings(DEBUG=False)
def test_known_seven_day_history_sets_signal(client, market, slug, modals, chip, pct):
    commodity = Commodity.objects.create(name=slug.title(), slug=slug)
    add_series(commodity, market, modals)

    response = client.get(reverse("explorer:detail", args=[slug]))
    html = unescape(response.content.decode())

    assert response.status_code == 200
    assert chip in html
    assert f"Today's average is {pct} of the 30-day average" in html
    assert "Not financial advice." in html
    assert "Informational only. Not financial advice." in html


@pytest.mark.parametrize("days", [1, 6])
@override_settings(DEBUG=False)
def test_short_history_is_insufficient(client, market, days):
    commodity = Commodity.objects.create(name="Onion", slug="onion")
    add_series(commodity, market, [1000] * days)

    response = client.get(reverse("explorer:detail", args=["onion"]))
    html = unescape(response.content.decode())

    assert response.status_code == 200
    assert "Not enough history" in html
    assert "Not enough price history yet" in html
    assert "Not financial advice." in html
    assert "Informational only. Not financial advice." in html


@pytest.mark.parametrize(("slug", "modals", "chip", "pct"), SEVEN_DAY_CASES)
@override_settings(DEBUG=True)
def test_seeded_demo_history_sets_signal_and_shows_badge(
    client, market, slug, modals, chip, pct
):
    commodity = Commodity.objects.create(name=slug.title(), slug=slug)
    add_series(commodity, market, modals, source=SourceChoices.DEMO)

    response = client.get(reverse("explorer:detail", args=[slug]))
    html = unescape(response.content.decode())

    assert response.status_code == 200
    assert "Demo data" in html
    assert chip in html
    assert f"Today's average is {pct} of the 30-day average" in html
    assert "Not financial advice." in html


@override_settings(DEBUG=False)
def test_disclaimer_is_present_even_with_no_price_history(client, db):
    Commodity.objects.create(name="Empty Crop", slug="empty-crop")

    response = client.get(reverse("explorer:detail", args=["empty-crop"]))
    html = unescape(response.content.decode())

    assert response.status_code == 200
    assert "Not enough history" in html
    assert "Informational only. Not financial advice." in html
