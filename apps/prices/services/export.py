"""Bounded, permission-aware CSV export of stored price history.

Views parse query parameters with :class:`ExportRequest` and delegate the CSV
formatting to :func:`build_history_csv`. The queryset comes from
``selectors.price_history``, so demo rows stay hidden in production. Text cells
are neutralised against spreadsheet formula injection and every row keeps its
source and fetch timestamp for traceability.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping
from dataclasses import dataclass
from io import StringIO
from typing import Any

from django.utils.translation import gettext_lazy as _

from .. import selectors

MAX_EXPORT_DAYS = 365
MAX_EXPORT_ROWS = 10_000
INVALID_DAYS = _("days must be a whole number between 1 and 365")

CSV_HEADERS = (
    "arrival_date",
    "state",
    "district",
    "market",
    "commodity",
    "variety",
    "grade",
    "min_price_inr_per_qtl",
    "modal_price_inr_per_qtl",
    "max_price_inr_per_qtl",
    "source",
    "fetched_at",
)

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True)
class ExportRequest:
    """Validated query parameters for a price-history download."""

    state: str = ""
    days: int = MAX_EXPORT_DAYS

    @classmethod
    def from_query(cls, params: Mapping[str, str]) -> ExportRequest:
        state = (params.get("state") or "").strip()[:100]
        raw_days = (params.get("days") or "").strip() or str(MAX_EXPORT_DAYS)
        return cls(state=state, days=_validated_days(raw_days))


@dataclass(frozen=True)
class CsvPayload:
    """Rendered CSV plus the metadata needed to set honest HTTP headers."""

    content: str
    row_count: int
    truncated: bool


def _validated_days(value: Any) -> int:
    """Parse and bound ``days``; never coerce a typo into a wider export."""
    if isinstance(value, bool):
        raise ValueError(INVALID_DAYS)
    text = str(value).strip()
    if not text.isdigit():
        raise ValueError(INVALID_DAYS)
    days = int(text)
    if not 1 <= days <= MAX_EXPORT_DAYS:
        raise ValueError(INVALID_DAYS)
    return days


def _safe_text(value: Any) -> str:
    """Keep provider-supplied text from becoming a spreadsheet formula."""
    text = str(value or "")
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def _price(value: Any) -> str:
    return "" if value is None else str(value)


def build_history_csv(
    commodity: Any,
    *,
    state: str | None = None,
    days: Any = MAX_EXPORT_DAYS,
    max_rows: int = MAX_EXPORT_ROWS,
) -> CsvPayload:
    """Return an Excel-friendly CSV for the last ``days`` visible records.

    At most ``max_rows`` data rows are written. One extra row is fetched to
    detect truncation without loading an unbounded result set into memory.
    """
    validated_days = _validated_days(days)
    if isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows < 1:
        raise ValueError("max_rows must be a positive integer")

    rows = list(
        selectors.price_history(commodity, state=state or None, days=validated_days)[
            : max_rows + 1
        ]
    )
    truncated = len(rows) > max_rows
    rows = rows[:max_rows]

    buffer = StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(CSV_HEADERS)
    for row in rows:
        writer.writerow(
            [
                row.arrival_date.isoformat(),
                _safe_text(row.market.state),
                _safe_text(row.market.district),
                _safe_text(row.market.name),
                _safe_text(row.commodity.name),
                _safe_text(row.variety),
                _safe_text(row.grade),
                _price(row.min_price),
                _price(row.modal_price),
                _price(row.max_price),
                _safe_text(row.source),
                row.fetched_at.isoformat(),
            ]
        )

    # The BOM makes Unicode commodity names render correctly in Excel.
    return CsvPayload(
        content="\ufeff" + buffer.getvalue(),
        row_count=len(rows),
        truncated=truncated,
    )


__all__ = [
    "CSV_HEADERS",
    "MAX_EXPORT_DAYS",
    "MAX_EXPORT_ROWS",
    "CsvPayload",
    "ExportRequest",
    "build_history_csv",
]
