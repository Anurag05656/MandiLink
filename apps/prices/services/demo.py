"""Demo history generation for UI development only (never in production).

Rows are always ``source='demo'`` and are derived from real rows already in the
database; no price is hard-coded. ``source='api'`` rows are never modified.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone

from ..models import PriceRecord, SourceChoices
from ..selectors import include_demo

IDENTITY_FIELDS = ("market", "commodity", "variety", "grade", "arrival_date")
CENT = Decimal("0.01")
MAX_DAYS = 365


class DemoHistoryError(RuntimeError):
    """Raised when demo data is requested outside development."""


def _require_debug() -> None:
    if not include_demo():
        raise DemoHistoryError("Demo history is only available when DEBUG=True.")


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _next_price(current: Decimal, rng: random.Random) -> Decimal:
    """One step of a +-2% daily random walk, anchored to the latest real price."""
    factor = Decimal(str(rng.uniform(0.98, 1.02)))
    return _money(max(current, CENT) * factor)


def clear_demo_history() -> int:
    """Delete only demo rows; return the number of rows removed."""
    _require_debug()
    deleted, _ = PriceRecord.objects.filter(source=SourceChoices.DEMO).delete()
    return deleted


def seed_demo_history(
    days: int = 45,
    *,
    rng: random.Random | None = None,
    today: date | None = None,
) -> dict[str, int]:
    """Add past demo days for every existing real commodity/market combination."""
    _require_debug()
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
        raise ValueError(f"days must be an integer between 1 and {MAX_DAYS}")

    generator = rng or random.Random()
    today = today or timezone.localdate()
    dates = [today - timedelta(days=offset) for offset in range(days, 0, -1)]

    # Latest real price per identity key: (market, commodity, variety, grade).
    bases: dict[tuple, tuple[date, Decimal]] = {}
    real_rows = PriceRecord.objects.filter(
        source=SourceChoices.API, modal_price__isnull=False
    ).values_list(*IDENTITY_FIELDS, "modal_price")
    for market, commodity, variety, grade, arrival_date, modal_price in real_rows.order_by(
        "arrival_date"
    ):
        bases[(market, commodity, variety, grade)] = (arrival_date, modal_price)

    if not bases:
        return {"combinations": 0, "created": 0, "updated": 0, "skipped": 0}

    # Never generate over a real row, even if one exists on a past date.
    api_keys = set(
        PriceRecord.objects.filter(
            source=SourceChoices.API, arrival_date__in=dates
        ).values_list(*IDENTITY_FIELDS)
    )

    rows: list[PriceRecord] = []
    skipped = 0
    fetched_at = timezone.now()
    for key, (_, latest_price) in bases.items():
        price = latest_price
        for day in reversed(dates):  # newest first, walking back from the real price
            price = _next_price(price, generator)
            identity = (*key, day)
            if identity in api_keys:
                skipped += 1
                continue
            modal = max(price, CENT)
            low = min(_money(modal * Decimal(str(generator.uniform(0.97, 1.0)))), modal)
            high = max(modal, _money(modal * Decimal(str(generator.uniform(1.0, 1.03)))))
            rows.append(
                PriceRecord(
                    market_id=key[0],
                    commodity_id=key[1],
                    variety=key[2],
                    grade=key[3],
                    arrival_date=day,
                    min_price=low,
                    max_price=high,
                    modal_price=modal,
                    source=SourceChoices.DEMO,
                    fetched_at=fetched_at,
                )
            )

    keys = [(*key, day) for key in bases for day in dates]
    existing = set(
        PriceRecord.objects.filter(
            arrival_date__in=dates,
            market_id__in={key[0] for key in keys},
            commodity_id__in={key[1] for key in keys},
        ).values_list(*IDENTITY_FIELDS)
    )
    row_keys = {
        (row.market_id, row.commodity_id, row.variety, row.grade, row.arrival_date)
        for row in rows
    }
    updated = sum(1 for row_key in row_keys if row_key in existing)
    created = len(rows) - updated

    PriceRecord.objects.bulk_create(
        rows,
        batch_size=500,
        update_conflicts=True,
        unique_fields=list(IDENTITY_FIELDS),
        update_fields=["min_price", "max_price", "modal_price", "source", "fetched_at"],
    )
    return {
        "combinations": len(bases),
        "created": created,
        "updated": updated,
        "skipped": skipped,
    }
