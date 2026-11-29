from unittest.mock import patch

import pytest


@pytest.mark.django_db
def test_healthz_returns_ok(client):
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response["Content-Type"] == "application/json"
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["database"]["ok"] is True
    assert payload["cache"]["ok"] is True
    assert payload["sync"]["status"] in {"ok", "stale", "missing"}


@pytest.mark.django_db
def test_health_alias_returns_ok(client):
    """Generic probes use /health; it serves the same report as /healthz."""
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.django_db
def test_healthz_returns_503_when_database_is_down(client):
    with (
        patch(
            "apps.core.services._database_check",
            return_value={"ok": False, "error": "OperationalError"},
        ),
        patch("apps.core.services.latest_sync") as mock_sync,
    ):
        response = client.get("/healthz")

    assert response.status_code == 503
    payload = response.json()
    assert payload["status"] == "error"
    assert payload["database"]["ok"] is False
    assert payload["sync"]["status"] == "unavailable"
    mock_sync.assert_not_called()
