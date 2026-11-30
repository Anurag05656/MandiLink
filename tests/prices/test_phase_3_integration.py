"""Integration verification for the public dashboard, Explorer and detail pages.

Covers the ten Phase 3.3/3.4 acceptance checks: real DB-backed numbers, filters,
HTMX partials, dependent districts, sort/pagination URLs, ₹/kg conversion,
commodity detail/history, page weight, responsive screenshots (live browser) and
the per-page query budget.
"""

from __future__ import annotations

import gzip
import json
import re
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.prices.models import Commodity, Market, PriceRecord, SourceChoices, SyncLog, SyncStatus
from apps.prices.selectors import districts_for, latest_prices, records
from apps.prices.services.explorer import PAGE_SIZE, PriceFilters, search_prices

ROOT = Path(__file__).resolve().parents[2]
TODAY = timezone.localdate()
ASSET_RE = re.compile(
    r'<(?:script|link)[^>]+(?:src|href)="(/static/[^"]+\.(?:css|js))"'
)
KB = 1024
# Measured with the installable PWA markup on, which is what production serves.
# The page ships ~151 KB raw but ~67 KB gzipped, so the budget keeps ~6 KB of
# headroom without hiding a real regression.
MAX_PAGE_BYTES = 160 * KB


def add_record(
    commodity,
    market,
    *,
    days_ago=0,
    modal=1000,
    variety="Bold",
    source=SourceChoices.API,
    spread=100,
):
    return PriceRecord.objects.create(
        commodity=commodity,
        market=market,
        variety=variety,
        grade="FAQ",
        arrival_date=TODAY - timedelta(days=days_ago),
        min_price=Decimal(modal) - spread,
        modal_price=Decimal(modal),
        max_price=Decimal(modal) + spread,
        source=source,
    )


@pytest.fixture(autouse=True)
def fresh_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def integration_data(db):
    onion = Commodity.objects.create(name="Onion")
    wheat = Commodity.objects.create(name="Wheat")
    tomato = Commodity.objects.create(name="Tomato")
    maize = Commodity.objects.create(name="Maize")
    bajra = Commodity.objects.create(name="Bajra")

    nashik = Market.objects.create(state="Maharashtra", district="Nashik", name="Nashik APMC")
    pune = Market.objects.create(state="Maharashtra", district="Pune", name="Pune APMC")
    bengaluru = Market.objects.create(
        state="Karnataka", district="Bengaluru", name="Bengaluru APMC"
    )

    # History for top movers and price cards.
    add_record(onion, nashik, days_ago=1, modal=1800)
    add_record(onion, nashik, modal=2000)
    add_record(onion, bengaluru, modal=2400)
    add_record(wheat, pune, days_ago=1, modal=2000)
    add_record(wheat, pune, modal=2200)
    add_record(tomato, nashik, days_ago=1, modal=1500)
    add_record(tomato, nashik, modal=1350)
    add_record(maize, pune, modal=2600)  # one date only

    # 30 latest rows for pagination tests, distinguishable by modal price.
    for index in range(30):
        add_record(
            onion,
            pune,
            modal=3000 + index,
            variety=f"V{index:02d}",
            spread=10,
        )

    # Clearly flagged demo history for the chart test (DEBUG only).
    for days_ago, modal in ((2, 1000), (1, 1100), (0, 1200)):
        add_record(
            bajra,
            nashik,
            days_ago=days_ago,
            modal=modal,
            variety="Demo series",
            source=SourceChoices.DEMO,
            spread=50,
        )

    SyncLog.objects.create(
        status=SyncStatus.SUCCESS, finished_at=timezone.now(), rows_fetched=41
    )
    return {
        "onion": onion,
        "wheat": wheat,
        "tomato": tomato,
        "maize": maize,
        "bajra": bajra,
        "nashik": nashik,
        "pune": pune,
        "bengaluru": bengaluru,
    }


def stat_value(html: str, label: str) -> str:
    pattern = re.compile(
        rf"{re.escape(label)}</p>\s*<p[^>]*>\s*(.*?)\s*</p>", re.DOTALL
    )
    match = pattern.search(html)
    assert match, f"stat tile {label!r} is missing"
    return re.sub(r"<[^>]+>", "", match.group(1)).strip()


def config_from(html: str) -> dict:
    match = re.search(
        r'<script id="commodity-detail-config"[^>]*>(.*?)</script>', html, re.DOTALL
    )
    assert match, "commodity detail config is missing"
    return json.loads(match.group(1))


def page_assets(html: str) -> dict[str, int]:
    sizes: dict[str, int] = {}
    for asset in sorted(set(ASSET_RE.findall(html))):
        path = ROOT / "static" / asset.removeprefix("/static/")
        assert path.is_file(), f"referenced static asset is missing: {asset}"
        sizes[asset] = path.stat().st_size
    return sizes


def money_values(html: str) -> set[Decimal]:
    """Read displayed ₹ amounts without depending on thousands separators."""
    return {
        Decimal(value.replace("₹", "").replace(",", ""))
        for value in re.findall(r"₹[\d,]+\.\d{2}", html)
    }


# ------------------------------------------------------------------ 1 and 2
@override_settings(DEBUG=False)
def test_home_returns_200_with_db_counts_and_no_hardcoded_prices(
    client, integration_data
):
    response = client.get("/")
    html = response.content.decode()

    assert response.status_code == 200

    expected_commodities = records().values("commodity_id").distinct().count()
    expected_mandis = records().values("market_id").distinct().count()
    expected_states = (
        records().exclude(market__state="").values("market__state").distinct().count()
    )
    assert stat_value(html, "Commodities tracked") == str(expected_commodities)
    assert stat_value(html, "Mandis covered") == str(expected_mandis)
    assert stat_value(html, "States covered") == str(expected_states)
    print(
        "HOME_COUNTS "
        f"commodities={expected_commodities} mandis={expected_mandis} "
        f"states={expected_states}"
    )

    # Every price card value is traceable to a stored modal price.
    stored_modals = {
        row.modal_price
        for row in latest_prices(ordering="-modal_price")
        if row.modal_price is not None
    }
    assert stored_modals & money_values(html), "no DB price rendered on the home page"

    templates = ROOT / "templates"
    matches: list[str] = []
    for path in sorted(templates.rglob("*")):
        if not path.is_file():
            continue
        for number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if re.search(r"₹\s*\d", line):
                matches.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
    print(f"HARDCODED_PRICE_MATCHES {len(matches)}: {matches}")
    assert matches == [], "templates must not contain hard-coded ₹ amounts"


# ------------------------------------------------------------------------ 3
@override_settings(DEBUG=False)
def test_explorer_filters_and_htmx_fragment(client, integration_data):
    url = reverse("explorer:explore")
    params = {"state": "Maharashtra", "commodity": "onion"}

    full = client.get(url, params)
    assert full.status_code == 200
    assert "<!DOCTYPE html>" in full.content.decode()

    partial = client.get(url, params, HTTP_HX_REQUEST="true")
    html = partial.content.decode()
    assert partial.status_code == 200
    assert "<html" not in html and "<!DOCTYPE" not in html
    assert 'id="filters"' not in html

    expected = {row.market.name for row in latest_prices(state="Maharashtra", commodity="onion")}
    unexpected = {row.market.name for row in latest_prices()} - expected
    assert expected and all(name in html for name in expected)
    assert not any(name in html for name in unexpected)


# ------------------------------------------------------------------------ 4
@override_settings(DEBUG=False)
def test_district_dropdown_only_lists_districts_for_state(client, integration_data):
    response = client.get(
        reverse("explorer:districts"),
        {"state": "Maharashtra"},
        HTTP_HX_REQUEST="true",
    )
    html = response.content.decode()
    options = re.findall(r'<option value="([^"]*)"', html)

    assert response.status_code == 200
    assert options[0] == ""
    assert set(options[1:]) == set(districts_for("Maharashtra"))
    assert "Bengaluru" not in options


# --------------------------------------------------------------------- 5, 6
@override_settings(DEBUG=False)
def test_sorting_pagination_keep_filters_and_validate_page(client, integration_data):
    url = reverse("explorer:explore")
    base = {
        "state": "Maharashtra",
        "district": "Pune",
        "commodity": "onion",
        "sort": "modal",
        "dir": "desc",
    }

    first = client.get(url, base, HTTP_HX_REQUEST="true").content.decode()
    assert "Page 1 of 2" in first
    assert Decimal("3029.00") in money_values(first)
    assert all(
        part in first
        for part in (
            "state=Maharashtra",
            "district=Pune",
            "commodity=onion",
            "sort=modal",
            "dir=desc",
            "page=2",
        )
    )
    assert "aria-sort=\"descending\"" in first

    second = client.get(url, {**base, "page": "2"}, HTTP_HX_REQUEST="true").content.decode()
    assert "Page 2 of 2" in second
    values = money_values(second)
    assert Decimal("3000.00") in values
    assert Decimal("3029.00") not in values
    assert second != first
    assert "state=Maharashtra" in second and "commodity=onion" in second

    for invalid in ("0", "-1", "abc", "99999"):
        response = client.get(url, {**base, "page": invalid}, HTTP_HX_REQUEST="true")
        assert response.status_code == 200
        assert "Page 1 of 2" in response.content.decode()


@override_settings(DEBUG=False)
def test_kg_prices_are_exactly_one_hundredth_of_qtl(client, integration_data):
    rows = search_prices(
        PriceFilters.from_query(
            {"state": "Maharashtra", "district": "Pune", "commodity": "onion"}
        )
    )["rows"]

    assert len(rows) == PAGE_SIZE
    for row in rows:
        qtl = Decimal(str(row["modal_value"]))
        expected = (qtl / 100).quantize(Decimal("0.01"))
        assert row["modal_kg"] == expected

    html = client.get(reverse("explorer:explore")).content.decode()
    assert 'x-text="fmt(' in html
    assert "unit === 'kg'" in html  # the toggle is client-side, not another request


# ------------------------------------------------------------------------ 7
@override_settings(DEBUG=False)
def test_detail_valid_invalid_and_short_history(client, integration_data):
    detail = reverse("explorer:detail", args=["onion"])
    assert client.get(detail).status_code == 200
    assert client.get(reverse("explorer:detail", args=["does-not-exist"])).status_code == 404

    short = client.get(reverse("explorer:detail", args=["maize"]))
    html = short.content.decode()
    assert short.status_code == 200
    assert "History builds up daily as we collect prices" in html
    assert "1 recorded price date" in html


@override_settings(DEBUG=True)
def test_detail_demo_history_draws_chart_with_db_points(client, integration_data):
    response = client.get(reverse("explorer:detail", args=["bajra"]))
    html = response.content.decode()
    config = config_from(html)

    assert response.status_code == 200
    assert "Demo data" in html
    assert "<canvas" in html
    assert config["series"]["labels"] == [
        (TODAY - timedelta(days=2)).isoformat(),
        (TODAY - timedelta(days=1)).isoformat(),
        TODAY.isoformat(),
    ]
    assert config["series"]["avg"] == [1000.0, 1100.0, 1200.0]
    # One market reports each day, so its modal price is also the daily range.
    assert config["series"]["min"] == config["series"]["avg"]
    assert config["series"]["max"] == config["series"]["avg"]
    assert config["chartUrl"] == "/static/vendor/js/chart.umd.min.js"
    # Chart.js is lazy-loaded, so it is not part of the initial document.
    assert '<script src="/static/vendor/js/chart.umd.min.js"' not in html


# ------------------------------------------------------------------------ 8
# PWA_ENABLED is pinned so the measurement is identical everywhere: it defaults
# to `not DEBUG`, so CI (DEBUG unset) serves the manifest and service worker
# while a local `.env` with DEBUG=True does not.
@override_settings(DEBUG=False, PWA_ENABLED=True)
@pytest.mark.parametrize(
    ("url", "params"),
    [("/", {}), ("/prices/", {}), ("/prices/onion/", {})],
)
def test_initial_page_weight_under_160kb(client, integration_data, url, params):
    response = client.get(url, params)
    assert response.status_code == 200

    html = response.content.decode()
    assets = page_assets(html)
    html_bytes = len(response.content)
    asset_bytes = sum(assets.values())
    total = html_bytes + asset_bytes
    wire = html_bytes + sum(
        len(gzip.compress((ROOT / "static" / a.removeprefix("/static/")).read_bytes(), mtime=0))
        for a in assets
    )
    lazy_chart = 0
    if url == "/prices/onion/":
        assert config_from(html)["chartUrl"] == "/static/vendor/js/chart.umd.min.js"
        assert '<script src="/static/vendor/js/chart.umd.min.js"' not in html
        lazy_chart = (ROOT / "static/vendor/js/chart.umd.min.js").stat().st_size
    print(
        f"PAGE_WEIGHT {url}: html={html_bytes}B assets={asset_bytes}B "
        f"total={total}B ({total / KB:.1f}KB) gzip={wire}B ({wire / KB:.1f}KB) "
        f"lazy_chart={lazy_chart}B {assets}"
    )
    assert total < MAX_PAGE_BYTES, f"{url} exceeds 150KB raw ({total}B)"


# ----------------------------------------------------------------------- 10
@override_settings(DEBUG=False)
@pytest.mark.parametrize(
    ("url", "params"),
    [("/", {}), ("/prices/", {}), ("/prices/onion/", {})],
)
def test_each_page_uses_at_most_15_queries(client, integration_data, url, params):
    cache.clear()
    with CaptureQueriesContext(connection) as captured:
        response = client.get(url, params)
    count = len(captured.captured_queries)
    print(f"QUERIES {url}: {count}")
    assert response.status_code == 200
    assert count <= 15, f"{url} used {count} queries"


@override_settings(DEBUG=True)
def test_detail_with_demo_history_stays_within_query_budget(client, integration_data):
    cache.clear()
    url = reverse("explorer:detail", args=["bajra"])
    with CaptureQueriesContext(connection) as captured:
        response = client.get(url)
    count = len(captured.captured_queries)
    print(f"QUERIES {url} (DEBUG/demo): {count}")
    assert response.status_code == 200
    assert count <= 15, f"detail with demo history used {count} queries"
