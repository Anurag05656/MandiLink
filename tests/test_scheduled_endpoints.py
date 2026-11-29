from unittest.mock import MagicMock, patch

from django.test import override_settings

from apps.prices.models import SyncStatus

TOKEN = "test-sync-token"


def _log(**overrides):
    values = {
        "pk": 7,
        "status": SyncStatus.SUCCESS,
        "rows_fetched": 7995,
        "rows_created": 7995,
        "rows_updated": 0,
        "rows_skipped": 0,
        "error": "",
    }
    values.update(overrides)
    return MagicMock(**values)


@override_settings(SYNC_TOKEN=TOKEN)
def test_sync_endpoint_requires_a_token(client):
    with patch("apps.core.ops_views.run_sync") as mock_sync:
        response = client.post("/internal/sync-prices/")

    assert response.status_code == 403
    mock_sync.assert_not_called()


@override_settings(SYNC_TOKEN=TOKEN)
def test_sync_endpoint_rejects_a_wrong_token(client):
    with patch("apps.core.ops_views.run_sync") as mock_sync:
        response = client.post(
            "/internal/sync-prices/", headers={"X-Sync-Token": "wrong-token"}
        )

    assert response.status_code == 403
    mock_sync.assert_not_called()


@override_settings(SYNC_TOKEN=TOKEN)
def test_sync_endpoint_runs_the_live_sync_with_a_bounded_page_size(client):
    with patch("apps.core.ops_views.run_sync", return_value=_log()) as mock_sync:
        response = client.post(
            "/internal/sync-prices/", headers={"X-Sync-Token": TOKEN}
        )

    assert response.status_code == 200
    mock_sync.assert_called_once_with(limit=5000)
    assert response.json() == {
        "status": "success",
        "job": "sync_prices",
        "sync_id": 7,
        "fetched": 7995,
        "created": 7995,
        "updated": 0,
        "skipped": 0,
    }


@override_settings(SYNC_TOKEN=TOKEN)
def test_sync_endpoint_reports_a_failed_sync(client):
    log = _log(
        status=SyncStatus.FAILED,
        rows_fetched=0,
        rows_created=0,
        error="DataGovAPIError: request failed",
    )
    with patch("apps.core.ops_views.run_sync", return_value=log):
        response = client.post(
            "/internal/sync-prices/", headers={"X-Sync-Token": TOKEN}
        )

    assert response.status_code == 500
    assert response.json()["status"] == "failed"
    assert response.json()["error"] == "DataGovAPIError: request failed"


@override_settings(SYNC_TOKEN=TOKEN)
def test_sync_endpoint_rejects_get(client):
    response = client.get("/internal/sync-prices/", headers={"X-Sync-Token": TOKEN})

    assert response.status_code == 405


@override_settings(SYNC_TOKEN=TOKEN)
def test_expire_endpoint_requires_a_token(client):
    with patch("apps.core.ops_views.call_command") as mock_command:
        response = client.post("/internal/expire-listings/")

    assert response.status_code == 403
    mock_command.assert_not_called()


@override_settings(SYNC_TOKEN=TOKEN)
def test_expire_endpoint_runs_the_command(client):
    with patch("apps.core.ops_views.call_command") as mock_command:
        response = client.post(
            "/internal/expire-listings/", headers={"X-Sync-Token": TOKEN}
        )

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "job": "expire_listings"}
    mock_command.assert_called_once_with("expire_listings")
