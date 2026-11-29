"""Import admin-supplied MSP rows from CSV.

This module is the only place that writes :class:`apps.prices.models.MSP` from
a file. It never generates a price: every value comes from the supplied CSV,
and every row is tied to a commodity that already exists in the database.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import transaction
from django.db.models import Q

from apps.prices.models import MSP, Commodity

REQUIRED_COLUMNS = (
    "commodity",
    "season",
    "marketing_year",
    "price_per_quintal",
    "source_url",
)
MAX_MSP_PRICE = Decimal("99999999.99")
CENT = Decimal("0.01")


class RowProblem(ValueError):
    """A single CSV row is invalid; other rows can still be imported."""


@dataclass(frozen=True)
class ImportedRow:
    """A validated CSV row ready for the ORM."""

    commodity: Commodity
    season: str
    marketing_year: str
    price_per_quintal: Decimal
    source_url: str


def _field(source: dict[str, str | None], header: dict[str, str], name: str) -> str:
    """Look up a CSV value using the normalised header name."""
    return (source.get(header[name]) or "").strip()


def _parse_price(raw: str, line: int) -> Decimal:
    """Parse an official MSP amount with validation and paise precision."""
    if not raw:
        raise RowProblem(f"Row {line}: price_per_quintal is required")
    try:
        price = Decimal(raw)
    except InvalidOperation as exc:
        raise RowProblem(f"Row {line}: invalid price_per_quintal {raw!r}") from exc
    if not price.is_finite() or price <= 0:
        raise RowProblem(f"Row {line}: price_per_quintal must be greater than zero")
    if price.as_tuple().exponent < -2:
        raise RowProblem(f"Row {line}: price_per_quintal cannot have more than 2 decimals")
    price = price.quantize(CENT, rounding=ROUND_HALF_UP)
    if price > MAX_MSP_PRICE:
        raise RowProblem(f"Row {line}: price_per_quintal exceeds the allowed maximum")
    return price


def _parse_url(raw: str, line: int) -> str:
    """Allow a blank source, but validate any URL that is supplied."""
    if not raw:
        return ""
    try:
        URLValidator()(raw)
    except ValidationError as exc:
        raise RowProblem(f"Row {line}: source_url is not a valid URL") from exc
    return raw


def _validate_row(
    source: dict[str, str | None], header: dict[str, str], line: int
) -> ImportedRow:
    """Validate one row and resolve its commodity without creating one."""
    name = _field(source, header, "commodity")
    season = _field(source, header, "season")
    marketing_year = _field(source, header, "marketing_year")
    source_url = _parse_url(_field(source, header, "source_url"), line)

    if not name:
        raise RowProblem(f"Row {line}: commodity is required")
    if len(name) > Commodity._meta.get_field("name").max_length:
        raise RowProblem(f"Row {line}: commodity name is too long")
    if len(season) > MSP._meta.get_field("season").max_length:
        raise RowProblem(f"Row {line}: season is too long")
    if not marketing_year:
        raise RowProblem(f"Row {line}: marketing_year is required")
    if len(marketing_year) > MSP._meta.get_field("marketing_year").max_length:
        raise RowProblem(f"Row {line}: marketing_year is too long")

    commodity = (
        Commodity.objects.filter(Q(name__iexact=name) | Q(slug__iexact=name))
        .order_by("name")
        .first()
    )
    if commodity is None:
        raise RowProblem(f"Row {line}: unknown commodity {name!r} (import it first)")

    return ImportedRow(
        commodity=commodity,
        season=season,
        marketing_year=marketing_year,
        price_per_quintal=_parse_price(_field(source, header, "price_per_quintal"), line),
        source_url=source_url,
    )


def import_msp_csv(path: str | Path) -> dict[str, Any]:
    """Import MSP rows from ``path`` idempotently.

    The lookup key is ``(commodity, season, marketing_year)``. A row with the
    same key and different official data updates the existing record; an exact
    repeat is skipped. Invalid rows are reported in the ``errors`` list and do
    not abort the remaining rows. All database writes happen in one
    transaction so an unexpected failure rolls the whole import back.
    """
    csv_path = Path(path)
    if not csv_path.is_file():
        raise OSError(f"CSV file not found: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        raw_headers = reader.fieldnames or []
        header = {
            item.strip().casefold(): item for item in raw_headers if item and item.strip()
        }
        missing = [column for column in REQUIRED_COLUMNS if column not in header]
        if missing:
            raise ValueError(f"CSV is missing required column(s): {', '.join(missing)}")

        stats: dict[str, Any] = {
            "created": 0,
            "updated": 0,
            "skipped": 0,
            "rejected": 0,
            "errors": [],
        }
        with transaction.atomic():
            for line, raw in enumerate(reader, start=2):
                if not any((value or "").strip() for value in raw.values()):
                    continue
                try:
                    row = _validate_row(raw, header, line)
                except RowProblem as exc:
                    stats["errors"].append(str(exc))
                    stats["rejected"] += 1
                    continue

                existing = (
                    MSP.objects.filter(
                        commodity=row.commodity,
                        season=row.season,
                        marketing_year=row.marketing_year,
                    )
                    .order_by("-pk")
                    .first()
                )
                if existing is None:
                    MSP.objects.create(
                        commodity=row.commodity,
                        season=row.season,
                        marketing_year=row.marketing_year,
                        price_per_quintal=row.price_per_quintal,
                        source_url=row.source_url,
                    )
                    stats["created"] += 1
                elif (
                    existing.price_per_quintal == row.price_per_quintal
                    and existing.source_url == row.source_url
                ):
                    stats["skipped"] += 1
                else:
                    existing.price_per_quintal = row.price_per_quintal
                    existing.source_url = row.source_url
                    existing.save(update_fields=["price_per_quintal", "source_url"])
                    stats["updated"] += 1

    return stats


__all__ = ["REQUIRED_COLUMNS", "import_msp_csv"]
