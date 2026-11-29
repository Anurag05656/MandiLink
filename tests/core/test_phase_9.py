from __future__ import annotations

import json
import logging
import re
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.core.services import system_health
from apps.prices.models import SyncLog, SyncStatus
from config.logging import JsonFormatter
from config.sentry import init_sentry


@pytest.mark.django_db
def test_csp_header_uses_a_request_nonce_for_inline_scripts(client):
    policy = "script-src 'self' 'nonce-{nonce}'; object-src 'none'"
    with override_settings(CSP_ENABLED=True, CSP_POLICY=policy):
        response = client.get(reverse("explorer:explore"))

    header = response["Content-Security-Policy"]
    nonce = re.search(r"'nonce-([^']+)'", header).group(1)
    html = response.content.decode()
    assert f'<script nonce="{nonce}">' in html
    assert "object-src 'none'" in header


@pytest.mark.django_db
def test_language_selectors_have_no_inline_event_handlers(client):
    html = client.get("/").content.decode()

    assert "onchange=" not in html
    assert "addEventListener('change'" in html


def test_vendored_js_has_no_dangling_source_maps():
    vendor = Path(settings.STATICFILES_DIRS[0]) / "vendor" / "js"

    for script in vendor.glob("*.js"):
        for source_map in re.findall(
            r"sourceMappingURL=([^\s]+)", script.read_text(encoding="utf-8")
        ):
            assert (script.parent / source_map).exists(), (
                f"{script.name} references missing {source_map}"
            )


def test_commodity_detail_chart_has_alpine_destroy_hook():
    script = (
        Path(settings.STATICFILES_DIRS[0]) / "js" / "commodity_detail.js"
    ).read_text(encoding="utf-8")

    assert re.search(r"\bdestroy\s*\(\s*\)\s*\{\s*this\.teardown\(\)", script)
    assert "animation:false" in script


@pytest.mark.django_db
def test_healthcheck_command_prints_json_report(capsys):
    call_command("healthcheck")

    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "ok"
    assert report["database"]["ok"] is True
    assert report["sync"]["status"] in {"ok", "stale", "missing"}


@pytest.mark.django_db
def test_healthcheck_command_fails_when_a_dependency_is_down():
    report = {
        "status": "error",
        "database": {"ok": True},
        "cache": {"ok": False},
        "sync": {"status": "ok"},
        "checked_at": "2026-11-29T00:00:00Z",
    }
    with (
        patch(
            "apps.core.management.commands.healthcheck.system_health",
            return_value=report,
        ),
        pytest.raises(CommandError, match="healthcheck failed"),
    ):
        call_command("healthcheck")


@pytest.mark.django_db
def test_health_report_marks_an_old_sync_as_stale():
    SyncLog.objects.create(
        status=SyncStatus.SUCCESS,
        started_at=timezone.now() - timedelta(hours=41),
        finished_at=timezone.now() - timedelta(hours=40),
    )

    report = system_health(max_sync_age_hours=36)

    assert report["status"] == "ok"
    assert report["sync"]["status"] == "stale"
    assert report["sync"]["age_hours"] >= 39


@pytest.mark.django_db
def test_health_report_survives_a_sync_lookup_failure():
    with patch("apps.core.services.latest_sync", side_effect=RuntimeError("query failed")):
        report = system_health()

    assert report["database"]["ok"] is True
    assert report["sync"]["status"] == "unavailable"
    assert report["sync"]["error"] == "RuntimeError"


def test_json_formatter_produces_one_structured_line():
    record = logging.LogRecord(
        "apps.test", logging.INFO, __file__, 42, "hello %s", ("world",), None
    )

    payload = json.loads(JsonFormatter().format(record))

    assert payload["message"] == "hello world"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "apps.test"
    assert payload["line"] == 42
    assert payload["timestamp"].endswith("Z")


def test_sentry_is_optional_and_off_by_default():
    fake_sentry = MagicMock()

    with override_settings(SENTRY_DSN=""), patch.dict(
        "sys.modules", {"sentry_sdk": fake_sentry}
    ):
        init_sentry()
    fake_sentry.init.assert_not_called()

    with (
        override_settings(
            SENTRY_DSN="https://public@example.invalid/1",
            SENTRY_ENVIRONMENT="test",
            SENTRY_RELEASE="abc123",
            SENTRY_TRACES_SAMPLE_RATE="0.1",
        ),
        patch.dict("sys.modules", {"sentry_sdk": fake_sentry}),
    ):
        init_sentry()

    fake_sentry.init.assert_called_once()
    kwargs = fake_sentry.init.call_args.kwargs
    assert kwargs["environment"] == "test"
    assert kwargs["release"] == "abc123"
    assert kwargs["traces_sample_rate"] == 0.1
    assert kwargs["send_default_pii"] is False
