"""Phase 1 pipeline tests: normaliser, API client, sync service and command."""

import logging
from datetime import date
from decimal import Decimal
from io import StringIO

import httpx
import pytest
from django.core.management import call_command

from apps.prices.management.commands import sync_prices as command_module
from apps.prices.models import Commodity, Market, PriceRecord, SyncLog
from apps.prices.services import api_client
from apps.prices.services.api_client import DataGovAPIError, DataGovClient
from apps.prices.services.normalizer import (
    clean_text,
    normalize_record,
    parse_date,
    parse_price,
)
from apps.prices.services.sync import run_sync

RAW_ROW = {
    "state": " andhra   pradesh ",
    "district": " Prakasam ",
    "market": " Maddipadu APMC ",
    "commodity": "bajra (pearl millet/cumbu)",
    "variety": " bold ",
    "grade": "faq",
    "arrival_date": "28/11/2026",
    "min_price": 2900,
    "max_price": 3000,
    "modal_price": "NA",
}


class FakeResponse:
    def __init__(self, payload=None, status_code=200):
        self.status_code = status_code
        self.payload = payload

    def json(self):
        if self.payload is None:
            raise ValueError("no JSON body")
        return self.payload


class FakeHTTPClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None, headers=None):
        self.calls.append(
            {
                "url": url,
                "params": dict(params or {}),
                "timeout": timeout,
                "headers": dict(headers or {}),
            }
        )
        # The last response is sticky, so a single error is retried repeatedly.
        index = min(len(self.calls) - 1, len(self.responses) - 1)
        response = self.responses[index]
        if isinstance(response, Exception):
            raise response
        return response


class FakePriceClient:
    def __init__(self, rows, error=None):
        self.rows = list(rows)
        self.error = error
        self.kwargs = None

    def iter_records(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return iter(self.rows)


# --------------------------------------------------------------- normalizer
def test_clean_text_trims_collapses_and_title_cases():
    assert clean_text("  bajra   pearl  ") == "Bajra Pearl"
    assert clean_text(None) == ""


def test_parse_date_is_strict_dd_mm_yyyy():
    assert parse_date("28/11/2026") == date(2026, 11, 28)
    assert parse_date("2026-11-28") is None
    assert parse_date("31/02/2026") is None
    assert parse_date(None) is None


def test_parse_price_returns_decimal_or_none():
    assert parse_price(2900) == Decimal("2900.00")
    assert parse_price("2,450.75") == Decimal("2450.75")
    assert parse_price("NA") is None
    assert parse_price("") is None
    assert parse_price("abc") is None
    assert parse_price(None) is None


def test_normalize_record_maps_fields_and_skips_unusable_rows():
    result = normalize_record(RAW_ROW)

    assert result["commodity"] == "Bajra (Pearl Millet/Cumbu)"
    assert result["market"] == "Maddipadu Apmc"  # clean_text title-cases per §7
    assert result["state"] == "Andhra Pradesh"
    assert result["arrival_date"] == date(2026, 11, 28)
    assert result["min_price"] == Decimal("2900.00")
    assert result["modal_price"] is None
    assert normalize_record({**RAW_ROW, "commodity": "  "}) is None
    assert normalize_record({**RAW_ROW, "market": ""}) is None
    assert normalize_record({**RAW_ROW, "arrival_date": "nope"}) is None


# --------------------------------------------------------------- api client
def test_client_paginates_until_short_page_and_passes_filters():
    http = FakeHTTPClient(
        [
            FakeResponse({"total": 3, "records": [RAW_ROW, RAW_ROW]}),
            FakeResponse({"total": 3, "records": [RAW_ROW]}),
            FakeResponse({"total": 3, "records": []}),  # must not be requested
        ]
    )
    client = DataGovClient(
        api_key="unit-test-key", resource_id="rid", http_client=http, backoff=0
    )

    rows = client.fetch_all(state="Andhra Pradesh", commodity="Onion", limit=2)

    assert len(rows) == 3
    assert len(http.calls) == 2
    assert [call["params"]["offset"] for call in http.calls] == [0, 2]
    assert http.calls[0]["params"]["filters[state]"] == "Andhra Pradesh"
    assert http.calls[0]["params"]["filters[commodity]"] == "Onion"
    assert http.calls[0]["timeout"] == 15
    assert "unit-test-key" not in http.calls[0]["url"]
    assert http.calls[0]["headers"]["User-Agent"].startswith("MandiLink/")


def test_client_without_state_filter_fetches_all_states():
    http = FakeHTTPClient(
        [
            FakeResponse({"total": 2, "records": [RAW_ROW]}),
            FakeResponse({"total": 2, "records": [RAW_ROW]}),
        ]
    )
    client = DataGovClient(
        api_key="unit-test-key", resource_id="rid", http_client=http, backoff=0
    )

    rows = client.fetch_all(limit=1)

    assert len(rows) == 2
    assert [call["params"]["offset"] for call in http.calls] == [0, 1]
    assert all("filters[state]" not in call["params"] for call in http.calls)


def test_client_retries_with_exponential_backoff(monkeypatch):
    sleeps = []
    monkeypatch.setattr(api_client.time, "sleep", sleeps.append)
    http = FakeHTTPClient(
        [
            FakeResponse(status_code=502),
            FakeResponse(status_code=500),
            FakeResponse({"total": 1, "records": [RAW_ROW]}),
        ]
    )
    client = DataGovClient(
        api_key="unit-test-key", resource_id="rid", http_client=http, backoff=1.0
    )

    assert len(client.fetch_all(limit=1)) == 1
    assert len(http.calls) == 3
    assert sleeps == [1.0, 2.0]


def test_client_failure_is_sanitised(monkeypatch, caplog):
    monkeypatch.setattr(api_client.time, "sleep", lambda _: None)
    http = FakeHTTPClient([httpx.ConnectError("https://x/?api-key=unit-test-key")])
    client = DataGovClient(
        api_key="unit-test-key", resource_id="rid", http_client=http, backoff=0
    )

    with (
        caplog.at_level(logging.WARNING, logger=api_client.__name__),
        pytest.raises(DataGovAPIError) as exc,
    ):
        client.fetch_all(limit=1)

    assert "unit-test-key" not in str(exc.value)
    assert "unit-test-key" not in caplog.text
    assert len(http.calls) == 4  # initial attempt + 3 retries


# --------------------------------------------------------------------- sync
def test_run_sync_upserts_idempotently_and_records_counts(db):
    client = FakePriceClient([RAW_ROW])

    first = run_sync(client=client, state="Andhra Pradesh")
    assert first.status == "success"
    assert (first.rows_fetched, first.rows_created, first.rows_updated) == (1, 1, 0)
    assert client.kwargs == {"state": "Andhra Pradesh", "commodity": None, "limit": None}
    assert PriceRecord.objects.count() == 1

    second = run_sync(client=FakePriceClient([RAW_ROW]))
    assert second.rows_created == 0
    assert second.rows_updated == 1
    assert PriceRecord.objects.count() == 1
    assert Commodity.objects.count() == 1
    assert Market.objects.count() == 1
    assert SyncLog.objects.count() == 2
    assert PriceRecord.objects.first().source == "api"


def test_run_sync_verifies_filters_and_supports_dry_run(db):
    client = FakePriceClient([{**RAW_ROW, "commodity": "Wheat"}])
    log = run_sync(client=client, commodity="Bajra (Pearl Millet/Cumbu)")

    assert log.rows_fetched == 1
    assert log.rows_skipped == 1
    assert PriceRecord.objects.count() == 0

    dry = run_sync(client=FakePriceClient([RAW_ROW]), dry_run=True)
    assert dry.status == "success"
    assert dry.rows_created == 1
    assert PriceRecord.objects.count() == 0
    assert Commodity.objects.count() == 0


def test_run_sync_records_errors_without_raising(db, settings):
    settings.DATA_GOV_API_KEY = "very-secret-key"
    client = FakePriceClient([], error=RuntimeError("failed with very-secret-key"))

    log = run_sync(client=client)

    assert log.status == "failed"
    assert "RuntimeError" in log.error
    assert "very-secret-key" not in log.error
    assert log.finished_at is not None


def test_command_delegates_to_run_sync(monkeypatch):
    captured = {}

    class FakeLog:
        pk = 7
        status = "success"
        rows_fetched = 1
        rows_created = 1
        rows_updated = 0
        rows_skipped = 0
        error = ""

    def fake_run_sync(**kwargs):
        captured.update(kwargs)
        return FakeLog()

    monkeypatch.setattr(command_module, "run_sync", fake_run_sync)
    output = StringIO()
    call_command(
        "sync_prices",
        "--state",
        "Andhra Pradesh",
        "--limit",
        "5",
        "--dry-run",
        stdout=output,
    )

    assert captured == {
        "state": "Andhra Pradesh",
        "commodity": None,
        "limit": 5,
        "dry_run": True,
    }
    assert "success" in output.getvalue()
