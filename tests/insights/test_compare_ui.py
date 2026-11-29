"""UI-level checks for the Best Market Finder and commodity-page CTA."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.prices.models import (
    MSP,
    Commodity,
    Market,
    PriceRecord,
    SourceChoices,
    SyncLog,
    SyncStatus,
)

TODAY = timezone.localdate()


@pytest.fixture(autouse=True)
def fresh_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def compare_data(db):
    onion = Commodity.objects.create(name="Onion")
    Market.objects.create(state="Maharashtra", district="Nashik", name="Nashik APMC")
    Market.objects.create(state="Maharashtra", district="Pune", name="Pune APMC")
    Market.objects.create(state="Karnataka", district="Bengaluru", name="Bengaluru APMC")

    for market, modal in (
        ("Nashik APMC", Decimal("2000")),
        ("Pune APMC", Decimal("2500")),
        ("Bengaluru APMC", Decimal("3000")),
    ):
        PriceRecord.objects.create(
            commodity=onion,
            market=Market.objects.get(name=market),
            variety="Bold",
            grade="FAQ",
            arrival_date=TODAY - timedelta(days=1),
            min_price=modal - Decimal("100"),
            modal_price=modal,
            max_price=modal + Decimal("100"),
            source=SourceChoices.API,
        )

    SyncLog.objects.create(
        status=SyncStatus.SUCCESS, finished_at=timezone.now(), rows_fetched=3
    )
    return onion


def compare_url(**params):
    return reverse("insights:compare") + "?" + "&".join(
        f"{key}={value}" for key, value in params.items()
    )


@override_settings(DEBUG=False)
def test_direct_get_renders_shareable_ranked_results(client, compare_data):
    response = client.get(
        compare_url(
            submitted=1,
            commodity="onion",
            district="Nashik",
            quantity_qtl=10,
            transport_cost_per_qtl=100,
        )
    )
    html = response.content.decode()

    assert response.status_code == 200
    assert "<!DOCTYPE html>" in html
    assert "Top 3 mandis for Onion" in html
    assert "Best option" in html
    # Hand-calculated with a ₹100/qtl transport estimate and Nashik as local.
    # Bengaluru: 3000−100=2900/qtl, ×10=29000, gain +900.
    # Pune:      2500−100=2400/qtl, ×10=24000, gain +400.
    # Nashik:    2000 local       =2000/qtl, ×10=20000, gain ₹0.00.
    for value in (
        "₹2,900.00",
        "₹29,000.00",
        "+₹900.00",
        "₹2,400.00",
        "₹24,000.00",
        "+₹400.00",
        "₹2,000.00",
        "₹20,000.00",
        "₹0.00",
    ):
        assert value in html
    assert "Transport is a user-provided estimate" in html
    assert "Latest recorded prices:" in html
    # The shareable URL must keep the form in sync with the results heading.
    assert 'name="commodity" value="onion"' in html
    assert 'value="Onion" x-model="query"' in html


@override_settings(DEBUG=False)
def test_htmx_submit_returns_only_results_fragment(client, compare_data):
    response = client.get(
        compare_url(submitted=1, commodity="onion", quantity_qtl=5),
        HTTP_HX_REQUEST="true",
    )
    html = response.content.decode()

    assert response.status_code == 200
    assert "<!DOCTYPE html>" not in html
    assert "<form" not in html
    assert "Top 3 mandis for Onion" in html
    assert "Best option" in html


@override_settings(DEBUG=False)
def test_distance_mode_shows_measured_km_and_rate(client, compare_data, monkeypatch):
    from apps.insights import distance

    monkeypatch.setattr(
        distance,
        "road_distances",
        lambda *_args, **_kwargs: {
            ("Pune", "Maharashtra"): Decimal("100"),
            ("Bengaluru", "Karnataka"): Decimal("500"),
        },
    )

    response = client.get(
        compare_url(
            submitted=1,
            commodity="onion",
            district="Nashik",
            quantity_qtl=10,
            rate_per_qtl_km=2,
            transport_cost_per_qtl=100,
        )
    )
    html = response.content.decode()

    assert response.status_code == 200
    assert "₹2/qtl/km × road km" in html
    assert "Road distances come from OpenStreetMap and OSRM" in html
    assert "Approx. road distance: 100.00 km" in html
    assert "Approx. road distance: 500.00 km" in html
    # Pune: 2500 − (2 × 100) = ₹2300/qtl. Bengaluru: 3000 − (2 × 500) = ₹2000/qtl.
    assert "₹2,300.00" in html
    assert "₹2,000.00" in html
    assert "Transport is a user-provided estimate" not in html


@override_settings(DEBUG=False)
def test_distance_failures_fall_back_and_are_explained(client, compare_data, monkeypatch):
    from apps.insights import distance

    monkeypatch.setattr(
        distance,
        "road_distances",
        lambda *_args, **_kwargs: {
            ("Pune", "Maharashtra"): Decimal("100"),
            ("Bengaluru", "Karnataka"): None,
        },
    )

    html = client.get(
        compare_url(
            submitted=1,
            commodity="onion",
            district="Nashik",
            quantity_qtl=5,
            rate_per_qtl_km=2,
            transport_cost_per_qtl=100,
        )
    ).content.decode()

    assert "Distance was unavailable for 1 mandi(s)" in html
    assert "Distance unavailable; flat estimate used." in html
    # Bengaluru uses the ₹100/qtl fallback: 3000 − 100 = ₹2900/qtl.
    assert "₹2,900.00" in html


@pytest.mark.parametrize(
    ("rate", "message"),
    [
        ("-1", "Transport rate cannot be negative."),
        ("100", "Enter a smaller transport rate."),
        ("abc", "Enter a transport rate as a number, for example 2."),
    ],
)
@override_settings(DEBUG=False)
def test_invalid_transport_rate_shows_friendly_error(client, compare_data, rate, message):
    html = client.get(
        compare_url(
            submitted=1,
            commodity="onion",
            quantity_qtl=5,
            rate_per_qtl_km=rate,
        )
    ).content.decode()

    assert message in html
    assert "Top 3 mandis" not in html


@pytest.mark.parametrize(
    ("quantity", "message"),
    [
        ("0", "Quantity must be at least 0.1 quintal."),
        ("-1", "Quantity must be at least 0.1 quintal."),
        ("abc", "Enter quantity as a number, for example 5 or 2.5."),
        ("100000", "Quantity cannot be more than 10,000 quintals."),
    ],
)
@override_settings(DEBUG=False)
def test_invalid_quantity_shows_friendly_error(client, compare_data, quantity, message):
    response = client.get(
        compare_url(submitted=1, commodity="onion", quantity_qtl=quantity)
    )
    html = response.content.decode()

    assert response.status_code == 200
    assert message in html
    assert "Please check these details" in html
    assert "Top 3 mandis" not in html


@override_settings(DEBUG=False)
def test_negative_transport_is_rejected(client, compare_data):
    response = client.get(
        compare_url(
            submitted=1,
            commodity="onion",
            quantity_qtl=5,
            transport_cost_per_qtl=-5,
        )
    )
    html = response.content.decode()

    assert response.status_code == 200
    assert "Transport cost cannot be negative." in html
    assert "Top 3 mandis" not in html


@override_settings(DEBUG=False)
def test_unknown_commodity_is_rejected_without_500(client, compare_data):
    response = client.get(
        compare_url(submitted=1, commodity="not-a-crop", quantity_qtl=5)
    )
    html = response.content.decode()

    assert response.status_code == 200
    assert "Choose a commodity from the suggestions." in html


@override_settings(DEBUG=False)
def test_commodity_page_cta_prefills_without_showing_errors(client, compare_data):
    response = client.get(compare_url(commodity="onion", state="Maharashtra"))
    html = response.content.decode()

    assert response.status_code == 200
    assert 'name="commodity" value="onion"' in html
    assert 'value="Onion" x-model="query"' in html
    assert '<option value="Maharashtra" selected>' in html
    assert "Choose a crop to compare mandis" in html
    assert "Please check these details" not in html


@override_settings(DEBUG=False)
def test_suggestions_and_district_fragments(client, compare_data):
    suggestions = client.get(reverse("insights:suggestions"), {"commodity_query": "on"})
    assert suggestions.status_code == 200
    assert 'data-slug="onion"' in suggestions.content.decode()

    districts = client.get(
        reverse("insights:districts"), {"state": "Maharashtra", "district": "Nashik"}
    )
    html = districts.content.decode()
    assert "<!DOCTYPE html>" not in html
    assert '<option value="Nashik" selected>' in html
    assert '<option value="Pune"' in html
    assert "My district (optional)" in html


@override_settings(DEBUG=False)
def test_no_local_market_explains_missing_baseline(client, compare_data):
    response = client.get(
        compare_url(
            submitted=1,
            commodity="onion",
            district="Delhi",
            quantity_qtl=2,
            transport_cost_per_qtl=50,
        )
    )
    html = response.content.decode()

    assert response.status_code == 200
    assert "No market found in Delhi" in html
    assert "Gain vs local" in html


@override_settings(DEBUG=False)
def test_commodity_page_shows_msp_value_gap_and_source(client, compare_data):
    MSP.objects.create(
        commodity=compare_data,
        season="Kharif",
        marketing_year="2026-27",
        price_per_quintal=Decimal("2100"),
        source_url="https://example.gov.in/msp",
    )

    response = client.get(reverse("explorer:detail", args=["onion"]))
    html = response.content.decode()

    assert response.status_code == 200
    assert "₹2,100.00" in html
    assert "Above MSP" in html
    assert "Kharif, 2026-27" in html
    assert "19.05%" in html
    assert 'href="https://example.gov.in/msp"' in html


@pytest.mark.parametrize(
    ("msp", "chip", "gap"),
    [
        (Decimal("2100"), "Above MSP", "+19.05%"),
        (Decimal("2500"), "Near MSP", "0.00%"),
        (Decimal("3000"), "Below MSP", "−16.67%"),
    ],
)
@override_settings(DEBUG=False)
def test_msp_gap_chip_matches_hand_calculated_gap(client, compare_data, msp, chip, gap):
    MSP.objects.create(
        commodity=compare_data,
        season="Rabi",
        marketing_year="2026-27",
        price_per_quintal=msp,
        source_url="https://example.gov.in/msp",
    )

    html = client.get(reverse("explorer:detail", args=["onion"])).content.decode()

    assert chip in html
    assert gap in html
    assert "₹2,500.00" in html  # latest average modal from the three fixtures


@override_settings(DEBUG=False)
def test_commodity_page_links_to_prefilled_compare(client, compare_data):
    response = client.get(reverse("explorer:detail", args=["onion"]))
    html = response.content.decode()

    assert response.status_code == 200
    assert "/compare/?commodity=onion" in html
    assert "Find the best market for this crop" in html
    assert 'href="/compare/"' in html
    assert "MSP not available for this crop" in html
    assert "Informational only. Not financial advice." in html
