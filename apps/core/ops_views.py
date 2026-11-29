"""Token-protected endpoints used by the free external scheduler.

GitHub-hosted runners cannot reliably reach ``api.data.gov.in``, so the
scheduler asks the Render web service to run the idempotent commands. The web
process already owns ``DATABASE_URL`` and ``DATA_GOV_API_KEY``; only a shared
``SYNC_TOKEN`` is needed by the scheduler.
"""

from __future__ import annotations

import hmac
import logging

from django.conf import settings
from django.core.management import call_command
from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.prices.models import SyncStatus
from apps.prices.services.sync import run_sync

logger = logging.getLogger(__name__)

SYNC_PAGE_SIZE = 5000


def _authorized(request: HttpRequest) -> bool:
    token = getattr(settings, "SYNC_TOKEN", "")
    supplied = request.headers.get("X-Sync-Token", "")
    return bool(token) and hmac.compare_digest(supplied, token)


def _denied() -> JsonResponse:
    return JsonResponse({"status": "forbidden"}, status=403)


@csrf_exempt
@require_POST
def sync_prices(request: HttpRequest) -> JsonResponse:
    """Run one live, idempotent Agmarknet sync in the web process."""
    if not _authorized(request):
        return _denied()

    try:
        log = run_sync(limit=SYNC_PAGE_SIZE)
    except Exception:
        logger.exception("Scheduled price sync crashed")
        return JsonResponse(
            {"status": "error", "job": "sync_prices", "error": "internal_error"},
            status=500,
        )

    payload = {
        "status": log.status,
        "job": "sync_prices",
        "sync_id": log.pk,
        "fetched": log.rows_fetched,
        "created": log.rows_created,
        "updated": log.rows_updated,
        "skipped": log.rows_skipped,
    }
    if log.error:
        payload["error"] = log.error
    return JsonResponse(payload, status=200 if log.status == SyncStatus.SUCCESS else 500)


@csrf_exempt
@require_POST
def expire_listings(request: HttpRequest) -> JsonResponse:
    """Run the idempotent stale-listing expiry command in the web process."""
    if not _authorized(request):
        return _denied()

    try:
        call_command("expire_listings")
    except Exception:
        logger.exception("Scheduled listing expiry crashed")
        return JsonResponse(
            {"status": "error", "job": "expire_listings", "error": "internal_error"},
            status=500,
        )
    return JsonResponse({"status": "ok", "job": "expire_listings"})
