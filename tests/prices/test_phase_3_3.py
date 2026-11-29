"""Phase 3.3 verification: public commodity detail page."""

import json
import re
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.prices.models import (
    Commodity,
    Market,
    PriceRecord,
    SourceChoices,
    SyncLog,
    SyncStatus,
)
from apps.prices.selectors import markets_for_commodity

TODAY = timezone.localdate()


def add_record(
    commodity,
    market,
    *,
    days_ago=0,
    modal=1000,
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
        min_price=Decimal(modal) - 100,
        modal_price=Decimal(modal),
        max_price=Decimal(modal) + 100,
        source=source,
    )


@pytest.fixture(autouse=True)
def fresh_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def price_data(db):
    onion = Commodity.objects.create(name="Onion")
    wheat = Commodity.objects.create(name="Wheat")
    tomato = Commodity.objects.create(name="Tomato")
    nashik = Market.objects.create(
        state="Maharashtra", district="Nashik", name="Nashik APMC"
    )
    pune = Market.objects.create(state="Maharashtra", district="Pune", name="Pune APMC")
    bengaluru = Market.objects.create(
        state="Karnataka", district="Bengaluru", name="Bengaluru APMC"
    )

    add_record(onion, nashik, days_ago=2, modal=3000)
    add_record(onion, nashik, days_ago=1, modal=3200)
    add_record(onion, pune, days_ago=1, modal=2800)
    add_record(onion, nashik, modal=3500)
    add_record(onion, pune, modal=2500)
    add_record(onion, bengaluru, modal=4000)
    add_record(onion, nashik, modal=9000, variety="Demo", source=SourceChoices.DEMO)
    add_record(wheat, nashik, modal=2000)
    add_record(tomato, pune, days_ago=1, modal=1000, source=SourceChoices.DEMO)
    SyncLog.objects.create(
        status=SyncStatus.SUCCESS, finished_at=timezone.now(), rows_fetched=9
    )
    return {
        "onion": onion,
        "wheat": wheat,
        "tomato": tomato,
        "nashik": nashik,
        "pune": pune,
        "bengaluru": bengaluru,
    }


def detail_url(slug="onion"):
    return reverse("explorer:detail", args=[slug])


def config_from(html):
    match = re.search(
        r'<script id="commodity-detail-config"[^>]*>(.*?)</script>', html, re.S
    )
    assert match, "chart config script is missing"
    return json.loads(match.group(1))


# ------------------------------------------------------------------ routing
@override_settings(DEBUG=False)
def test_unknown_commodity_slug_returns_404(client, price_data):
    assert client.get(detail_url("no-such-crop")).status_code == 404


@override_settings(DEBUG=False)
def test_detail_links_from_explorer_resolve(client, price_data):
    html = client.get(reverse("explorer:explore")).content.decode()
    assert f'href="{detail_url("onion")}"' in html


# ------------------------------------------------------------------- content
@override_settings(DEBUG=False, DEFAULT_STATE="")
def test_detail_renders_header_stats_table_chart_and_insights(client, price_data):
    response = client.get(detail_url())
    html = response.content.decode()

    assert response.status_code == 200
    assert html.count("<h1") == 1
    assert "<h1" in html and "Onion" in html
    assert "Fresh" in html
    assert 'value="" selected' in html  # All India is the default
    assert 'role="tablist"' in html
    for tab in ("7D", "30D", "90D"):
        assert f">{tab}</button>" in html
    assert 'id="chart-summary"' in html
    assert 'aria-live="polite"' in html
    assert config_from(html)["chartUrl"].endswith("chart.umd.min.js")
    assert "commodity_detail.js" in html
    assert '<script src="/static/vendor/js/chart.umd.min.js"' not in html

    # All-India stats exclude demo rows in production. ₹/kg values are passed
    # to the client-side formatter from the same DB numbers.
    for value in (
        "₹3333.33",  # average modal: (3500 + 2500 + 4000) / 3
        "formatPrice(3333.33, 33.33, unit)",
        "₹2500.00",  # lowest market
        "formatPrice(2500.00, 25.00, unit)",
        "₹4000.00",  # highest market
        "formatPrice(4000.00, 40.00, unit)",
        "₹1500.00",  # spread
        "formatPrice(1500.00, 15.00, unit)",
    ):
        assert value in html

    markets_html = html[html.index('id="markets-heading"'):]
    assert markets_html.index("Bengaluru APMC") < markets_html.index("Nashik APMC")
    assert markets_html.index("Nashik APMC") < markets_html.index("Pune APMC")
    for width in ("100.0%", "87.5%", "62.5%"):
        assert f"width: {width}" in html

    for section_id in ("msp-card", "signal-card"):
        assert f'id="{section_id}"' in html
    assert "Informational only. Not financial advice." in html
    assert "Not enough history" in html  # only one recorded date in this fixture
    assert "₹—" not in html  # no fake or empty price values on this page


# -------------------------------------------------------------------- config
@override_settings(DEBUG=False)
def test_chart_config_uses_real_series_and_local_api(client, price_data):
    config = config_from(client.get(detail_url()).content.decode())

    assert config["slug"] == "onion"
    assert config["state"] == ""
    assert config["apiUrl"] == reverse("prices:trend")
    assert config["range"] == 30
    assert len(config["series"]["labels"]) == 3
    assert config["series"]["avg"][-1] == 3333.33
    assert config["series"]["min"][-1] == 2500.0
    assert config["series"]["max"][-1] == 4000.0


@override_settings(DEBUG=False)
def test_state_selector_is_htmx_and_pushes_url(client, price_data):
    html = client.get(detail_url()).content.decode()

    assert 'hx-get="/prices/onion/"' in html
    assert 'hx-select="#commodity-page"' in html
    assert 'hx-target="#commodity-page"' in html
    assert 'hx-swap="outerHTML"' in html
    assert 'hx-push-url="true"' in html
    assert 'id="detail-state"' in html


# --------------------------------------------------------------------- state
@override_settings(DEBUG=False, DEFAULT_STATE="")
def test_state_filter_updates_stats_markets_and_chart_series(client, price_data):
    config = config_from(client.get(detail_url(), {"state": "Maharashtra"}).content.decode())

    assert config["state"] == "Maharashtra"
    assert config["series"]["avg"][-1] == 3000.0
    assert config["series"]["max"][-1] == 3500.0


@override_settings(DEBUG=False, DEFAULT_STATE="Maharashtra")
def test_default_state_comes_from_settings_and_can_be_cleared(client, price_data):
    html = client.get(detail_url()).content.decode()

    assert 'value="Maharashtra" selected' in html
    assert "₹3000.00" in html
    assert "formatPrice(3000.00, 30.00, unit)" in html
    assert "Bengaluru APMC" not in html

    cleared = client.get(detail_url(), {"state": ""}).content.decode()
    assert 'value="" selected' in cleared
    assert "₹3333.33" in cleared
    assert "Bengaluru APMC" in cleared


@override_settings(DEBUG=False, DEFAULT_STATE="")
def test_configured_default_state_stays_visible_without_rows(client, price_data):
    with override_settings(DEFAULT_STATE="Gujarat"):
        html = client.get(detail_url()).content.decode()
    assert 'value="Gujarat" selected' in html
    assert "No stored prices for this commodity yet" in html


# ---------------------------------------------------------------------- demo
@override_settings(DEBUG=False)
def test_demo_rows_are_hidden_in_production(client, price_data):
    html = client.get(detail_url()).content.decode()
    assert "Demo data" not in html
    assert "₹3333.33" in html


@override_settings(DEBUG=True)
def test_demo_rows_are_labelled_in_debug(client, price_data):
    html = client.get(detail_url()).content.decode()
    assert "Demo data" in html
    assert "₹4750.00" in html  # includes the extra ₹9000 demo row
    assert client.get(detail_url("tomato")).status_code == 200


# ---------------------------------------------------------------- empty chart
@override_settings(DEBUG=False)
def test_short_history_shows_friendly_empty_state(client, price_data):
    maize = Commodity.objects.create(name="Maize")
    add_record(maize, price_data["pune"], modal=2400)

    response = client.get(detail_url(maize.slug))
    html = response.content.decode()
    config = config_from(html)

    assert response.status_code == 200
    assert "History builds up daily as we collect prices" in html
    assert "has 1 recorded price date" in html
    assert len(config["series"]["labels"]) == 1
    assert "No market prices yet" not in html  # today's market row still exists


# ------------------------------------------------------------------ selector
@override_settings(DEBUG=False)
def test_markets_for_commodity_aggregates_varieties_and_sorts(price_data):
    add_record(price_data["onion"], price_data["nashik"], modal=3700, variety="Jumbo")
    rows = markets_for_commodity(price_data["onion"])

    assert [row["name"] for row in rows] == [
        "Bengaluru APMC",
        "Nashik APMC",
        "Pune APMC",
    ]
    assert rows[1]["modal"] == Decimal("3600.00")
    assert rows[1]["modal_kg"] == Decimal("36.00")
    assert rows[0]["bar_pct"] == 100.0
    assert rows[1]["bar_pct"] == 90.0
