"""Phase 3.2 verification: public dashboard, autocomplete and Price Explorer."""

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
from apps.prices.services.explorer import (
    PriceFilters,
    query_url,
    sort_headers,
)

TODAY = timezone.localdate()


def add_record(commodity, market, *, days_ago=0, modal=1000, variety="Bold", source=None):
    return PriceRecord.objects.create(
        commodity=commodity,
        market=market,
        variety=variety,
        grade="FAQ",
        arrival_date=TODAY - timedelta(days=days_ago),
        min_price=Decimal(modal) - 50,
        modal_price=Decimal(modal),
        max_price=Decimal(modal) + 50,
        source=source or SourceChoices.API,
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
    nashik = Market.objects.create(
        state="Maharashtra", district="Nashik", name="Nashik APMC"
    )
    bengaluru = Market.objects.create(
        state="Karnataka", district="Bengaluru", name="Bengaluru"
    )
    add_record(onion, nashik, days_ago=1, modal=1800)
    add_record(onion, nashik, modal=2000)
    add_record(onion, bengaluru, modal=2400)
    add_record(wheat, nashik, modal=3000)
    SyncLog.objects.create(
        status=SyncStatus.SUCCESS, finished_at=timezone.now(), rows_fetched=4
    )
    return {
        "onion": onion,
        "wheat": wheat,
        "nashik": nashik,
        "bengaluru": bengaluru,
    }


def hx_get(client, url, params=None):
    return client.get(url, params or {}, HTTP_HX_REQUEST="true")


# ---------------------------------------------------------------- dashboard
@override_settings(DEBUG=False)
def test_home_renders_live_stats_price_cards_movers_and_steps(client, price_data):
    response = client.get("/")
    html = response.content.decode()

    assert response.status_code == 200
    assert html.count("<h1") == 1
    assert "Know your price before you sell." in html
    assert "Commodities tracked" in html
    assert "Mandis covered" in html
    assert "States covered" in html
    assert "Data last updated" in html
    assert "Fresh" in html
    assert "₹2400.00" in html
    assert "₹3000.00" in html
    assert "+22.22%" in html  # onion average: 1800 -> (2000 + 2400) / 2
    for step in ("Check price", "Compare mandis", "Connect with buyers"):
        assert step in html
    assert "/prices/onion/" in html


@override_settings(DEBUG=True)
def test_home_shows_demo_badge_only_when_demo_rows_are_visible(client, price_data):
    tomato = Commodity.objects.create(name="Tomato")
    add_record(tomato, price_data["nashik"], modal=1500, source=SourceChoices.DEMO)
    debug_html = client.get("/").content.decode()
    assert "Demo data" in debug_html
    assert "/prices/tomato/" in debug_html


@override_settings(DEBUG=False)
def test_home_hides_demo_rows_and_badge_in_production(client, price_data):
    tomato = Commodity.objects.create(name="Tomato")
    add_record(tomato, price_data["nashik"], modal=1500, source=SourceChoices.DEMO)
    html = client.get("/").content.decode()

    assert "Demo data" not in html
    assert "/prices/tomato/" not in html


@override_settings(DEBUG=False)
def test_home_uses_empty_states_before_the_first_sync(client, db):
    html = client.get("/").content.decode()

    assert "Prices will appear after the first sync" in html
    assert "Building history" in html
    assert "Data last updated" in html


# --------------------------------------------------------------- HTMX partials
@override_settings(DEBUG=False)
def test_autocomplete_needs_two_characters_and_links_to_detail(client, price_data):
    url = reverse("explorer:suggestions")

    short = hx_get(client, url, {"q": "o"}).content.decode()
    assert "Type at least 2 characters" in short

    matches = hx_get(client, url, {"search": "on"}).content.decode()
    assert "Onion" in matches
    assert "/prices/onion/" in matches
    assert "Wheat" not in matches

    missing = hx_get(client, url, {"search": "zzz"}).content.decode()
    assert "No commodities found." in missing


@override_settings(DEBUG=False)
def test_district_options_follow_the_selected_state(client, price_data):
    url = reverse("explorer:districts")

    html = hx_get(client, url, {"state": "Maharashtra", "district": "Nashik"}).content.decode()
    assert 'value="Nashik" selected' in html
    assert "Bengaluru" not in html

    empty = hx_get(client, url).content.decode()
    assert empty.strip() == '<option value="">All districts</option>'


# --------------------------------------------------------------- explorer page
@override_settings(DEBUG=False)
def test_explorer_page_has_filters_skeleton_and_unit_toggle(client, price_data):
    response = client.get(
        reverse("explorer:explore"),
        {"state": "Maharashtra", "district": "Nashik"},
    )
    html = response.content.decode()

    assert response.status_code == 200
    assert html.count("<h1") == 1
    assert "Price Explorer" in html
    assert 'hx-get="/prices/"' in html
    assert 'hx-target="#results"' in html
    assert 'hx-push-url="true"' in html
    assert 'id="results-loading"' in html
    assert 'unit: \'qtl\'' in html
    assert "₹/kg" in html
    assert 'value="Nashik" selected' in html
    assert "Bengaluru" not in html
    assert "₹2000.00" in html
    # ₹/kg values are computed in the browser from the same DB numbers.
    assert 'x-text="fmt(2000.00, unit)"' in html
    assert 'x-text="fmt(3000.00, unit)"' in html


@override_settings(DEBUG=False)
def test_explorer_htmx_partial_is_a_fragment_and_filters_latest_rows(client, price_data):
    response = hx_get(
        client,
        reverse("explorer:explore"),
        {"state": "Maharashtra", "commodity": "onion"},
    )
    html = response.content.decode()

    assert response.status_code == 200
    assert "<html" not in html
    assert "Nashik APMC" in html
    assert "Bengaluru" not in html
    assert "Wheat" not in html
    assert "₹2000.00" in html
    assert "₹1800.00" not in html  # only the latest date per identity is shown
    assert 'aria-sort="descending"' in html


@override_settings(DEBUG=False)
def test_explorer_sort_links_preserve_filters_and_aria_state(client, price_data):
    html = hx_get(
        client,
        reverse("explorer:explore"),
        {"state": "Maharashtra", "sort": "modal", "dir": "desc"},
    ).content.decode()

    assert 'aria-sort="descending"' in html
    assert "sort=modal" in html
    assert "state=Maharashtra" in html
    assert html.index("Wheat") < html.index("Onion")


@override_settings(DEBUG=False)
def test_explorer_paginates_25_rows_and_preserves_filters(client, db):
    onion = Commodity.objects.create(name="Onion")
    market = Market.objects.create(state="MH", district="D", name="M")
    for i in range(30):
        add_record(onion, market, modal=1000 + i, variety=f"V{i}")
    url = reverse("explorer:explore")

    first = hx_get(client, url, {"state": "MH", "commodity": "onion"}).content.decode()
    assert "Page 1 of 2" in first
    assert first.count('data-label="Commodity"') == 25
    assert "page=2" in first
    assert "state=MH" in first
    assert "commodity=onion" in first

    second = hx_get(
        client, url, {"state": "MH", "commodity": "onion", "page": "2"}
    ).content.decode()
    assert "Page 2 of 2" in second
    assert second.count('data-label="Commodity"') == 5
    assert "state=MH" in second
    assert "commodity=onion" in second
    assert "page=2" not in second  # the previous-page link is the canonical page 1


@override_settings(DEBUG=False)
def test_explorer_empty_state_offers_a_clear_filters_action(client, price_data):
    html = hx_get(client, reverse("explorer:explore"), {"search": "no-such"}).content.decode()

    assert "No matching prices" in html
    assert "Clear filters" in html
    assert 'href="/prices/"' in html


@override_settings(DEBUG=True)
def test_explorer_labels_demo_rows_and_hides_them_outside_debug(client, price_data):
    tomato = Commodity.objects.create(name="Tomato")
    add_record(tomato, price_data["nashik"], modal=1500, source=SourceChoices.DEMO)
    url = reverse("explorer:explore")

    debug_html = hx_get(client, url, {"commodity": "tomato"}).content.decode()
    assert "Demo" in debug_html
    assert "/prices/tomato/" in debug_html

    with override_settings(DEBUG=False):
        prod_html = hx_get(client, url, {"commodity": "tomato"}).content.decode()
    assert "No matching prices" in prod_html
    assert "Demo" not in prod_html


# --------------------------------------------------------------- filter parsing
def test_filter_parser_bounds_numeric_and_sort_input():
    filters = PriceFilters.from_query(
        {
            "state": "MH",
            "district": "Pune",
            "commodity": "onion",
            "search": "apmc",
            "sort": "<script>",
            "dir": "sideways",
            "page": "999999",
        }
    )

    assert filters.sort == "date"
    assert filters.desc is True
    assert filters.page == 1
    assert query_url(filters) == (
        "?state=MH&district=Pune&commodity=onion&search=apmc"
    )


def test_sort_headers_expose_aria_state_and_toggle_direction():
    ascending = PriceFilters.from_query({"sort": "modal"})
    headers = sort_headers(ascending)

    assert ascending.desc is False
    assert headers["modal"]["aria_sort"] == "ascending"
    assert headers["modal"]["arrow"] == "▲"
    assert headers["modal"]["url"] == "?sort=modal&dir=desc"
    assert headers["commodity"]["url"] == "?sort=commodity"

    newest = PriceFilters.from_query({"sort": "date"})
    date_headers = sort_headers(newest)
    assert date_headers["date"]["aria_sort"] == "descending"
    assert date_headers["date"]["url"] == "?dir=asc"
    assert query_url(newest, sort="date", page=2) == "?page=2"
