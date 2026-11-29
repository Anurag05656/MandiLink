"""Stretch: bounded, permission-aware CSV export of stored price history."""

from __future__ import annotations

import csv
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from io import StringIO

import pytest
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.prices import views
from apps.prices.models import Commodity, Market, PriceRecord, SourceChoices
from apps.prices.services import export

TODAY = timezone.localdate()


def rows_from(response):
    return list(csv.reader(StringIO(response.content.decode("utf-8-sig"))))


@pytest.fixture
def export_data(db):
    onion = Commodity.objects.create(name="Onion")
    wheat = Commodity.objects.create(name="Wheat")
    pune = Market.objects.create(state="Maharashtra", district="Pune", name="Pune APMC")
    delhi = Market.objects.create(state="Delhi", district="Delhi", name="Delhi APMC")

    def add(commodity, market, *, days_ago, modal, variety="Bold", source=SourceChoices.API):
        return PriceRecord.objects.create(
            commodity=commodity,
            market=market,
            variety=variety,
            grade="FAQ",
            arrival_date=TODAY - timedelta(days=days_ago),
            min_price=Decimal(modal) - 100,
            modal_price=Decimal(modal),
            max_price=Decimal(modal) + 100,
            source=source,
        )

    add(onion, pune, days_ago=2, modal=3000, variety='=HYPERLINK("example")')
    add(onion, delhi, days_ago=1, modal=3200)
    add(onion, pune, days_ago=400, modal=9999)
    add(wheat, pune, days_ago=0, modal=2100)
    add(
        onion,
        pune,
        days_ago=0,
        modal=1000,
        variety="Demo series",
        source=SourceChoices.DEMO,
    )
    return onion, pune, delhi


@override_settings(DEBUG=False)
def test_export_streams_traceable_bounded_rows(client, export_data):
    url = reverse("explorer:export", args=["onion"])

    response = client.get(f"{url}?days=365")
    rows = rows_from(response)

    assert response.status_code == 200
    assert response["Content-Type"] == "text/csv; charset=utf-8"
    assert response["Content-Disposition"] == 'attachment; filename="onion-prices-365d.csv"'
    assert response["Cache-Control"] == "no-store"
    assert response.content.startswith(b"\xef\xbb\xbf")
    assert rows[0] == list(export.CSV_HEADERS)
    # Newest visible rows first; demo rows, other commodities and old rows are absent.
    assert [row[0] for row in rows[1:]] == [
        (TODAY - timedelta(days=1)).isoformat(),
        (TODAY - timedelta(days=2)).isoformat(),
    ]
    assert [row[3] for row in rows[1:]] == ["Delhi APMC", "Pune APMC"]
    assert [row[8] for row in rows[1:]] == ["3200.00", "3000.00"]
    assert {row[10] for row in rows[1:]} == {"api"}
    assert all(row[11] for row in rows[1:])
    assert rows[2][5] == '\'=HYPERLINK("example")'


@override_settings(DEBUG=False)
def test_export_honours_state_and_days_filters(client, export_data):
    url = reverse("explorer:export", args=["onion"])

    one_day = rows_from(client.get(f"{url}?days=1&state=Maharashtra"))
    three_days = rows_from(client.get(f"{url}?days=3&state=Maharashtra"))

    assert len(one_day) == 1  # header only: no Maharashtra row is that recent
    assert len(three_days) == 2
    assert three_days[1][2] == "Pune"


@override_settings(DEBUG=False)
@pytest.mark.parametrize("days", ["0", "366", "abc", "1.5"])
def test_invalid_days_are_rejected_without_a_download(client, export_data, days):
    response = client.get(reverse("explorer:export", args=["onion"]), {"days": days})

    assert response.status_code == 400
    assert "text/csv" not in response["Content-Type"]


@override_settings(DEBUG=False)
def test_unknown_commodity_and_post_are_rejected(client, export_data):
    export_url = reverse("explorer:export", args=["onion"])

    assert client.get(reverse("explorer:export", args=["missing"])).status_code == 404
    assert client.post(export_url).status_code == 405


def test_demo_rows_are_labelled_in_dev_and_hidden_in_prod(client, export_data, settings):
    url = reverse("explorer:export", args=["onion"])

    settings.DEBUG = True
    dev_rows = rows_from(client.get(f"{url}?days=1"))
    settings.DEBUG = False
    prod_rows = rows_from(client.get(f"{url}?days=1"))

    assert [row[10] for row in dev_rows[1:]] == ["demo"]
    assert len(prod_rows) == 1


def test_service_caps_rows_and_reports_truncation(export_data, settings):
    settings.DEBUG = True  # include the labelled demo row as a second visible row
    payload = export.build_history_csv(
        export_data[0], days=365, max_rows=1, state="Maharashtra"
    )

    assert payload.row_count == 1
    assert payload.truncated is True
    assert len(payload.content.splitlines()) == 2
    assert payload.content.startswith("\ufeff")

    complete = export.build_history_csv(
        export_data[0], days=365, max_rows=50, state="Maharashtra"
    )
    assert complete.truncated is False
    assert complete.row_count == 2


@override_settings(DEBUG=False)
def test_view_sets_truncation_header(client, export_data, monkeypatch):
    payload = export.build_history_csv(export_data[0], days=365)
    monkeypatch.setattr(
        views, "build_history_csv", lambda *_args, **_kwargs: replace(payload, truncated=True)
    )

    response = client.get(reverse("explorer:export", args=["onion"]))

    assert response["X-MandiLink-Export-Truncated"] == "1"


@override_settings(DEBUG=False)
def test_detail_page_links_to_the_export(client, export_data):
    html = client.get(reverse("explorer:detail", args=["onion"])).content.decode()

    assert "/prices/onion/export.csv?days=365" in html
    assert "Download price history (CSV)" in html
