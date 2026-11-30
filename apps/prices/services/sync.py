"""Orchestrate a price sync: fetch, normalise, upsert and record a SyncLog.

The data client is injected so tests can pass a fake. Failures are recorded in
SyncLog and never crash the calling site (fails-safe).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import timedelta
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
# A run that never finished (CI timeout, killed process) leaves a RUNNING row
# behind. It is marked failed once it is older than this window.
STALE_RUN_AFTER = timedelta(hours=2)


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


def _close_abandoned_runs(now) -> int:
    """Mark runs that were killed mid-flight as failed, so none stays RUNNING."""
    return SyncLog.objects.filter(
        status=SyncStatus.RUNNING, started_at__lt=now - STALE_RUN_AFTER
    ).update(
        status=SyncStatus.FAILED,
        error="Interrupted before it finished (process killed or run timed out).",
        finished_at=now,
    )


def _commodity_ids(names: set[str]) -> dict[str, int]:
    """Resolve names to ids, creating commodities that are new to the database.

    New commodities are created one by one because ``Commodity.save()``
    generates a unique slug; existing names cost a single query.
    """
    ids = dict(Commodity.objects.values_list("name", "id"))
    for name in sorted(names - ids.keys()):
        ids[name] = Commodity.objects.create(name=name).pk
    return {name: ids[name] for name in names}


def _market_ids(keys: set[tuple[str, str, str]]) -> dict[tuple[str, str, str], int]:
    """Resolve (state, district, name) to ids, inserting missing markets in bulk.

    A per-market lookup costs one network round trip per market, which dominates
    the sync on a remote database, so rows are matched with two queries instead.
    """
    states = {state for state, _, _ in keys}

    def load() -> dict[tuple[str, str, str], int]:
        rows = Market.objects.filter(state__in=states).values_list(
            "id", "state", "district", "name"
        )
        return {(state, district, name): pk for pk, state, district, name in rows}

    ids = load()
    missing = [key for key in keys if key not in ids]
    if missing:
        Market.objects.bulk_create(
            [
                Market(state=state, district=district, name=name)
                for state, district, name in missing
            ],
            batch_size=BATCH_SIZE,
            ignore_conflicts=True,
        )
        ids = load()
    return {key: ids[key] for key in keys}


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

    started = timezone.now()
    _close_abandoned_runs(started)
    log = SyncLog.objects.create(status=SyncStatus.RUNNING)
    fetched = created = updated = skipped = 0

    try:
        rows_by_key: dict[tuple, PriceRecord] = {}
        fetched_at = started

        def flush() -> None:
            nonlocal created, updated
            new, changed = _upsert_batch(rows_by_key)
            created += new
            updated += changed
            rows_by_key.clear()

        # Materialise the snapshot before writing: if any partition fails, no
        # partial day is stored and the last complete prices keep serving.
        raw_rows = list(_raw_rows(client, state=state, commodity=commodity, limit=limit))
        records: list[dict] = []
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

            records.append(record)

        if not dry_run:
            # Resolve every commodity and market with a handful of queries
            # before writing rows; the per-record lookups this replaces cost one
            # round trip each and made a remote database sync run out of time.
            commodity_ids = _commodity_ids({r["commodity"] for r in records})
            market_ids = _market_ids(
                {(r["state"], r["district"], r["market"]) for r in records}
            )

            for record in records:
                market_key = (record["state"], record["district"], record["market"])
                row = PriceRecord(
                    commodity_id=commodity_ids[record["commodity"]],
                    market_id=market_ids[market_key],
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
