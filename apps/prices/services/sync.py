"""Orchestrate a price sync: fetch, normalise, upsert and record a SyncLog.

The data client is injected so tests can pass a fake. Failures are recorded in
SyncLog and never crash the calling site (fails-safe).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

from django.utils import timezone

from apps.alerts.services import evaluate_alerts

from ..models import (
    Commodity,
    Market,
    PriceRecord,
    SourceChoices,
    SyncLog,
    SyncStatus,
)
from .api_client import DharunClient, redact_secrets
from .normalizer import matches_filter, normalize_record

logger = logging.getLogger(__name__)

BATCH_SIZE = 500
IDENTITY_FIELDS = ("market", "commodity", "variety", "grade", "arrival_date")
UPDATE_FIELDS = ("min_price", "max_price", "modal_price", "source", "fetched_at")


def _raw_rows(
    client: Any,
    *,
    state: str | None,
    commodity: str | None,
    limit: int | None,
) -> Iterable[dict]:
    """Accept any injected client exposing iter_records() or fetch_all()."""
    kwargs = {"state": state, "commodity": commodity, "limit": limit}
    if hasattr(client, "iter_records"):
        return client.iter_records(**kwargs)
    if hasattr(client, "fetch_all"):
        return client.fetch_all(**kwargs)
    raise TypeError("client must provide iter_records() or fetch_all()")


def _upsert_batch(
    rows_by_key: dict[tuple, PriceRecord],
) -> tuple[int, int]:
    """Insert new rows and refresh existing ones; return (created, updated)."""
    if not rows_by_key:
        return 0, 0

    keys = list(rows_by_key)
    existing = set(
        PriceRecord.objects.filter(
            arrival_date__in={key[4] for key in keys},
            market_id__in={key[0] for key in keys},
            commodity_id__in={key[1] for key in keys},
        ).values_list(*IDENTITY_FIELDS)
    )
    updates = sum(1 for key in keys if key in existing)

    PriceRecord.objects.bulk_create(
        list(rows_by_key.values()),
        batch_size=BATCH_SIZE,
        update_conflicts=True,
        unique_fields=list(IDENTITY_FIELDS),
        update_fields=list(UPDATE_FIELDS),
    )
    return len(keys) - updates, updates


def run_sync(
    *,
    state: str | None = None,
    commodity: str | None = None,
    limit: int | None = None,
    dry_run: bool = False,
    client: Any | None = None,
) -> SyncLog:
    """Run one sync and return its SyncLog. Never raises on API failure."""
    owns_client = client is None
    if client is None:
        client = DharunClient()

    log = SyncLog.objects.create(status=SyncStatus.RUNNING)
    fetched = created = updated = skipped = 0

    try:
        commodities: dict[str, Commodity] = {}
        markets: dict[tuple[str, str, str], Market] = {}
        rows_by_key: dict[tuple, PriceRecord] = {}
        fetched_at = timezone.now()

        def flush() -> None:
            nonlocal created, updated
            new, changed = _upsert_batch(rows_by_key)
            created += new
            updated += changed
            rows_by_key.clear()

        # Materialise the snapshot before writing: if any partition fails, no
        # partial day is stored and the last complete prices keep serving.
        raw_rows = list(_raw_rows(client, state=state, commodity=commodity, limit=limit))
        for raw in raw_rows:
            fetched += 1
            record = normalize_record(raw)
            if record is None:
                skipped += 1
                continue
            # Verify filters client-side before storing anything, even though the
            # mirror applies them exactly. This keeps injected fakes honest too.
            if not matches_filter(record["state"], state) or not matches_filter(
                record["commodity"], commodity
            ):
                skipped += 1
                continue

            if dry_run:
                created += 1
                continue

            name = record["commodity"]
            if name not in commodities:
                commodities[name], _ = Commodity.objects.get_or_create(name=name)
            market_key = (record["state"], record["district"], record["market"])
            if market_key not in markets:
                markets[market_key], _ = Market.objects.get_or_create(
                    state=market_key[0], district=market_key[1], name=market_key[2]
                )

            row = PriceRecord(
                commodity=commodities[name],
                market=markets[market_key],
                variety=record["variety"],
                grade=record["grade"],
                arrival_date=record["arrival_date"],
                min_price=record["min_price"],
                max_price=record["max_price"],
                modal_price=record["modal_price"],
                source=SourceChoices.API,
                fetched_at=fetched_at,
            )
            key = (
                row.market_id,
                row.commodity_id,
                row.variety,
                row.grade,
                row.arrival_date,
            )
            rows_by_key[key] = row
            if len(rows_by_key) >= BATCH_SIZE:
                flush()

        if not dry_run:
            flush()
        log.status = SyncStatus.SUCCESS
    except Exception as exc:
        log.status = SyncStatus.FAILED
        log.error = f"{type(exc).__name__}: {redact_secrets(exc)}"
        logger.warning("Price sync failed (%s); stored data left untouched", type(exc).__name__)
    else:
        if not dry_run:
            try:
                evaluate_alerts()
            except Exception:
                # A failed alert must never turn a successful data sync into a failure.
                logger.exception("Alert evaluation failed after a successful sync")
    finally:
        log.rows_fetched = fetched
        log.rows_created = created
        log.rows_updated = updated
        log.rows_skipped = skipped
        log.finished_at = timezone.now()
        log.save(
            update_fields=[
                "status",
                "rows_fetched",
                "rows_created",
                "rows_updated",
                "rows_skipped",
                "error",
                "finished_at",
            ]
        )
        if owns_client:
            close = getattr(client, "close", None)
            if close:
                close()
    return log
