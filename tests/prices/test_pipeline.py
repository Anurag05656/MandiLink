"""Phase 1 pipeline tests: normaliser, API client, sync service and command."""

import logging
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO

import httpx
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.prices.management.commands import sync_prices as command_module
from apps.prices.models import Commodity, Market, PriceRecord, SyncLog
from apps.prices.services import api_client
from apps.prices.services.api_client import DharunAPIError, DharunClient, redact_secrets
from apps.prices.services.normalizer import (
    clean_text,
    normalize_record,
    parse_date,
    parse_price,
)
from apps.prices.services.sync import run_sync

RAW_ROW = {
    "date": "2026-11-29",
    "state": " andhra   pradesh ",
    "district": " Prakasam ",
    "market": " Maddipadu APMC ",
    "commodity": "bajra (pearl millet/cumbu)",
    "variety": " bold ",
    "grade": "faq",
    "min_price": 2900,
    "max_price": 3000.0,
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


def catalog_response(names):
    return FakeResponse(
        {
            "data": [{"commodity": name, "markets": 1} for name in names],
            "meta": {"total": len(names)},
        }
    )


def page_response(rows, total=None):
    return FakeResponse({"data": rows, "meta": {"total": total or len(rows)}})


# --------------------------------------------------------------- normalizer
def test_clean_text_trims_collapses_and_title_cases():
    assert clean_text("  bajra   pearl  ") == "Bajra Pearl"
    assert clean_text(None) == ""


def test_parse_date_accepts_mirror_iso_and_legacy_dd_mm_yyyy():
    assert parse_date("2026-11-29") == date(2026, 11, 29)
    assert parse_date("28/11/2026") == date(2026, 11, 28)
    assert parse_date("2026-31-11") is None
    assert parse_date("31/02/2026") is None
    assert parse_date(None) is None


def test_parse_price_returns_decimal_or_none():
    assert parse_price(2900) == Decimal("2900.00")
    assert parse_price(3000.0) == Decimal("3000.00")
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
    assert result["arrival_date"] == date(2026, 11, 29)
    assert result["min_price"] == Decimal("2900.00")
    assert result["max_price"] == Decimal("3000.00")
    assert result["modal_price"] is None
    assert normalize_record({**RAW_ROW, "commodity": "  "}) is None
    assert normalize_record({**RAW_ROW, "market": ""}) is None
    assert normalize_record({**RAW_ROW, "date": "nope"}) is None


def test_normalize_record_still_accepts_legacy_arrival_date():
    legacy = {**RAW_ROW, "date": None, "arrival_date": "28/11/2026"}
    assert normalize_record(legacy)["arrival_date"] == date(2026, 11, 28)


# --------------------------------------------------------------- api client
def test_client_partitions_by_commodity_and_passes_filters():
    http = FakeHTTPClient(
        [
            catalog_response(["Onion", "Tomato"]),
            page_response([RAW_ROW, RAW_ROW]),
            page_response([{**RAW_ROW, "commodity": "Tomato"}]),
        ]
    )
    client = DharunClient(http_client=http, backoff=0)

    rows = client.fetch_all(state="Andhra Pradesh", limit=2)

    assert len(rows) == 3
    assert [call["url"] for call in http.calls] == [
        client.commodities_url,
        client.url,
        client.url,
    ]
    assert http.calls[0]["params"] == {"state": "Andhra Pradesh"}
    assert http.calls[1]["params"] == {
        "commodity": "Onion",
        "state": "Andhra Pradesh",
        "limit": 2,
    }
    assert http.calls[2]["params"]["commodity"] == "Tomato"
    assert http.calls[1]["timeout"] == 15
    assert http.calls[1]["headers"]["User-Agent"].startswith("MandiLink/")


def test_client_explicit_commodity_skips_catalog():
    http = FakeHTTPClient([page_response([RAW_ROW])])
    client = DharunClient(http_client=http, backoff=0)

    rows = client.fetch_all(commodity="Bajra (Pearl Millet/Cumbu)", limit=1000)

    assert len(rows) == 1
    assert len(http.calls) == 1
    assert "state" not in http.calls[0]["params"]
    assert http.calls[0]["params"] == {
        "commodity": "Bajra (Pearl Millet/Cumbu)",
        "limit": 1000,
    }


def test_client_rejects_truncated_partition():
    http = FakeHTTPClient(
        [catalog_response(["Onion"]), page_response([RAW_ROW], total=2)]
    )
    client = DharunClient(http_client=http, backoff=0)

    with pytest.raises(DharunAPIError, match="narrow the request"):
        client.fetch_all(limit=1000)


def test_client_retries_with_exponential_backoff(monkeypatch):
    sleeps = []
    monkeypatch.setattr(api_client.time, "sleep", sleeps.append)
    http = FakeHTTPClient(
        [
            FakeResponse(status_code=502),
            FakeResponse(status_code=500),
            catalog_response(["Onion"]),
            page_response([RAW_ROW]),
        ]
    )
    client = DharunClient(http_client=http, backoff=1.0)

    assert len(client.fetch_all(limit=1)) == 1
    assert len(http.calls) == 4
    assert sleeps == [1.0, 2.0]


def test_client_failure_is_sanitised(monkeypatch, caplog):
    monkeypatch.setattr(api_client.time, "sleep", lambda _: None)
    http = FakeHTTPClient([httpx.ConnectError("https://x/?api-key=unit-test-key")])
    client = DharunClient(http_client=http, backoff=0)

    with (
        caplog.at_level(logging.WARNING, logger=api_client.__name__),
        pytest.raises(DharunAPIError) as exc,
    ):
        client.fetch_all(commodity="Onion", limit=1)

    assert "unit-test-key" not in str(exc.value)
    assert "unit-test-key" not in caplog.text
    assert len(http.calls) == 4  # initial attempt + 3 retries


def test_client_validates_limit():
    client = DharunClient(http_client=FakeHTTPClient([]))
    for bad_limit in (0, -1, 1001, True):
        with pytest.raises(ValueError, match="limit must be between"):
            client.fetch_all(commodity="Onion", limit=bad_limit)
    assert client._http_client.calls == []


def test_redact_secrets_masks_query_keys_and_headers():
    text = "GET /x?api-key=abc123&limit=1 Authorization: Bearer abc123"
    redacted = redact_secrets(text)
    assert "abc123" not in redacted
    assert "api-key=***REDACTED***" in redacted
    assert "Bearer ***REDACTED***" in redacted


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


def test_run_sync_records_errors_without_raising(db):
    client = FakePriceClient(
        [], error=RuntimeError("failed with api-key=very-secret-key")
    )

    log = run_sync(client=client)

    assert log.status == "failed"
    assert "RuntimeError" in log.error
    assert "very-secret-key" not in log.error
    assert log.finished_at is not None
    assert PriceRecord.objects.count() == 0


def test_run_sync_closes_abandoned_runs(db):
    abandoned = SyncLog.objects.create(
        status="running", started_at=timezone.now() - timedelta(hours=3)
    )
    in_progress = SyncLog.objects.create(
        status="running", started_at=timezone.now()
    )

    log = run_sync(client=FakePriceClient([RAW_ROW]))

    abandoned.refresh_from_db()
    in_progress.refresh_from_db()
    assert abandoned.status == "failed"
    assert "Interrupted" in abandoned.error
    assert abandoned.finished_at is not None
    assert in_progress.status == "running"
    assert log.status == "success"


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


def test_command_fails_when_sync_fails(monkeypatch):
    class FailedLog:
        pk = 8
        status = "failed"
        rows_fetched = 0
        rows_created = 0
        rows_updated = 0
        rows_skipped = 0
        error = "DharunAPIError: mirror unavailable"

    monkeypatch.setattr(command_module, "run_sync", lambda **kwargs: FailedLog())

    with pytest.raises(CommandError, match="Sync #8 failed"):
        call_command("sync_prices", stdout=StringIO(), stderr=StringIO())


def test_command_help_renders():
    # argparse rejects lazy translation proxies in ``help=``, so the parser must
    # build its help text from real strings.
    help_text = (
        command_module.Command().create_parser("manage.py", "sync_prices").format_help()
    )

    assert "--limit" in help_text
    assert "--dry-run" in help_text
