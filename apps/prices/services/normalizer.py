"""Pure, database-free normalisation of raw data.gov.in records.

Field names follow the confirmed API shape in docs/api_notes.md. Casing behaviour
follows ARCHITECTURE.md §7 (trim, collapse spaces, title-case).
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

NA_VALUES = frozenset({"", "na", "n/a", "n.a.", "-", "none", "null"})
DATE_PATTERN = re.compile(r"\d{2}/\d{2}/\d{4}\Z")


def clean_text(value: object) -> str:
    """Trim, collapse internal whitespace and title-case a text value."""
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip().title()


def parse_date(value: object) -> date | None:
    """Parse a strict DD/MM/YYYY string into a date; return None when invalid."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value is None:
        return None

    text = str(value).strip()
    if not DATE_PATTERN.fullmatch(text):
        return None
    try:
        return datetime.strptime(text, "%d/%m/%Y").date()
    except ValueError:
        return None


def parse_price(value: object) -> Decimal | None:
    """Return a 2dp Decimal in ₹/quintal, or None for blank/NA/non-numeric input."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip().replace(",", "")
    if text.casefold() in NA_VALUES:
        return None
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    if not amount.is_finite():
        return None
    return amount.quantize(Decimal("0.01"))


def normalize_record(raw: object) -> dict | None:
    """Map one API record to model-ready values, or skip an unusable row."""
    if not isinstance(raw, dict):
        return None

    commodity = clean_text(raw.get("commodity"))
    market = clean_text(raw.get("market"))
    arrival_date = parse_date(raw.get("arrival_date"))
    if not commodity or not market or arrival_date is None:
        return None

    return {
        "state": clean_text(raw.get("state")),
        "district": clean_text(raw.get("district")),
        "market": market,
        "commodity": commodity,
        "variety": clean_text(raw.get("variety")),
        "grade": clean_text(raw.get("grade")),
        "arrival_date": arrival_date,
        "min_price": parse_price(raw.get("min_price")),
        "max_price": parse_price(raw.get("max_price")),
        "modal_price": parse_price(raw.get("modal_price")),
    }


def matches_filter(value: str, expected: str | None) -> bool:
    """Case-insensitive comparison used to verify unreliable server-side filters."""
    if not expected:
        return True
    return re.sub(r"\s+", " ", value).strip().casefold() == re.sub(
        r"\s+", " ", expected
    ).strip().casefold()
