"""Small, safe formatters shared by the insight cards.

Every helper returns a string; templates never need ``|safe`` for user or
database content.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django import template
from django.utils.translation import gettext

register = template.Library()


def _decimal(value) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _group_indian(integer: str) -> str:
    """Apply Indian digit grouping: 1250000 becomes 12,50,000."""
    if len(integer) <= 3:
        return integer
    groups: list[str] = []
    rest = integer[:-3]
    while rest:
        groups.append(rest[-2:])
        rest = rest[:-2]
    return ",".join([*reversed(groups), integer[-3:]])


def _rupees(number: Decimal) -> str:
    sign = "−" if number < 0 else ""
    whole, _, fraction = f"{abs(number):.2f}".partition(".")
    return f"{sign}₹{_group_indian(whole)}.{fraction}"


@register.filter
def inr(value) -> str:
    """Format a money amount with Indian digit grouping and paise."""
    number = _decimal(value)
    return "—" if number is None else _rupees(number)


@register.filter
def inr_display(value) -> str:
    """Group lakh-scale amounts; keep small mandi prices easy to scan."""
    number = _decimal(value)
    if number is None:
        return "—"
    if abs(number) < 100_000:
        return f"₹{number:.2f}"
    return _rupees(number)


@register.filter
def signed_inr(value) -> str:
    """Format a gain/loss with an explicit sign, colour-agnostic."""
    number = _decimal(value)
    if number is None:
        return "—"
    if number == 0:
        return "₹0.00"
    return ("+" if number > 0 else "") + _rupees(number)


@register.filter
def translate(value) -> str:
    """Translate a literal string passed as an include argument."""
    return gettext(value) if isinstance(value, str) else value


@register.filter
def day_range(value) -> str:
    """Translate chart range labels such as 7D, 30D and 90D."""
    try:
        days = int(value)
    except (TypeError, ValueError):
        return str(value)
    return gettext(f"{days}D")


@register.filter
def signed_pct(value) -> str:
    """Format a percentage with an explicit sign and two decimal places."""
    if value is None:
        return "—"
    number = float(value)
    if number == 0:
        return "0.00%"
    sign = "+" if number > 0 else "−"
    return f"{sign}{abs(number):.2f}%"


@register.filter
def tone_classes(value) -> str:
    """Tailwind classes for a signal/gap/gain chip."""
    if value is None:
        return "bg-cream text-muted"
    number = _decimal(value)
    if number is not None:
        if number > 0:
            return "bg-primary-soft text-up"
        if number < 0:
            return "bg-red-50 text-down"
        return "bg-cream text-muted"

    code = str(value).casefold()
    return {
        "above": "bg-primary-soft text-up",
        "near": "bg-primary-soft text-primary",
        "below": "bg-red-50 text-down",
        "insufficient": "bg-accent-soft text-accent-ink",
    }.get(code, "bg-cream text-muted")


__all__ = [
    "day_range",
    "inr",
    "inr_display",
    "signed_inr",
    "signed_pct",
    "tone_classes",
    "translate",
]
