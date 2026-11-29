"""Pure insight calculations for MandiLink (ARCHITECTURE.md §8).

Nothing in this module imports Django or touches the ORM. Every function takes
plain Python values, so the maths can be tested in isolation and reused by
``apps.insights.services`` after it has fetched rows with ``prices.selectors``.

Conventions
-----------
* All money values are ₹ per quintal and are accepted as ``Decimal``, ``int``,
  ``float`` or numeric strings. Blank/non-numeric strings and ``None`` mean
  "no value" and are skipped.
* Percentages (``pct_change``, ``volatility``, ``msp_gap``) are returned as
  plain ``float`` values. Money results are ``Decimal`` values quantised to
  paise.
* Negative prices, non-finite numbers and invalid non-price arguments raise
  ``ValueError``/``TypeError`` rather than silently producing a misleading
  number.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from django.utils.translation import gettext_lazy as _

CENT = Decimal("0.01")
ZERO = Decimal("0")
NEAR_MSP_PCT = Decimal("2")
ABOVE_SIGNAL_RATIO = Decimal("1.05")
BELOW_SIGNAL_RATIO = Decimal("0.95")
MIN_SIGNAL_DAYS = 7
MAX_DISTANCE_KM = Decimal("4000")

Number = Decimal | int | float | str


def _as_decimal(value: Any, *, field: str) -> Decimal | None:
    """Convert a supported scalar to ``Decimal``; return ``None`` for missing.

    Non-numeric strings are treated as missing because the Agmarknet data can
    contain empty or malformed price cells (ARCHITECTURE.md §7). Unsupported
    object types are a caller error and raise ``TypeError``.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        raise TypeError(f"{field} must be a number, not a bool")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            number = Decimal(text)
        except InvalidOperation:
            return None
    elif isinstance(value, (Decimal, int, float)):
        number = Decimal(str(value))
    else:
        raise TypeError(f"{field} must be a Decimal, int, float, str or None")

    return number if number.is_finite() else None


def _price(value: Any, *, field: str) -> Decimal | None:
    """Return a non-negative price, or ``None`` when the cell is empty."""
    number = _as_decimal(value, field=field)
    if number is None:
        return None
    if number < ZERO:
        raise ValueError(f"{field} cannot be negative")
    return number


def _money(value: Decimal) -> Decimal:
    """Round a money amount to paise using half-up rounding."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _distance(value: Any, *, field: str) -> Decimal | None:
    """Return a non-negative road distance, or ``None`` when unavailable."""
    number = _as_decimal(value, field=field)
    if number is None:
        return None
    if number < ZERO or number > MAX_DISTANCE_KM:
        raise ValueError(f"{field} must be between 0 and 4000 km")
    return number


def _prices(values: Iterable[Any] | None, *, field: str) -> list[Decimal]:
    """Collect usable prices, skipping empty/null cells."""
    if values is None:
        return []
    return [
        price
        for value in values
        if (price := _price(value, field=field)) is not None
    ]


def average(values: Iterable[Any] | None) -> Decimal | None:
    """Arithmetic mean of the usable values, or ``None`` if there are none.

    Services use this to reduce a daily-average series to the 30-day average
    required by :func:`sell_signal`. The result is deliberately *not* rounded
    so downstream ratios keep their full precision.
    """
    prices = _prices(values, field="values")
    if not prices:
        return None
    return sum(prices, ZERO) / Decimal(len(prices))


def pct_change(current: Number | None, previous: Number | None) -> float | None:
    """Percentage change from ``previous`` to ``current``.

    ``(current - previous) / previous * 100`` is returned as a float. ``None``
    means the change cannot be computed: either side is missing/zero, or an
    input is non-numeric. A negative result is a price fall; it is not an
    error.
    """
    latest = _price(current, field="current")
    earlier = _price(previous, field="previous")
    if latest is None or earlier is None or earlier == ZERO:
        return None
    return float((latest - earlier) / earlier * Decimal(100))


def spread(prices: Iterable[Any] | None) -> Decimal:
    """Highest minus lowest modal price, rounded to paise.

    Missing/non-numeric cells are skipped. ``None``, an empty iterable and an
    iterable containing only missing values all return ``Decimal('0.00')`` so
    callers never need a null check for this particular metric.
    """
    usable = _prices(prices, field="prices")
    if not usable:
        return Decimal("0.00")
    return _money(max(usable) - min(usable))


def volatility(series: Iterable[Any] | None) -> float | None:
    """Coefficient of variation of a daily-average price series.

    The calculation is **population** standard deviation divided by the mean:

        sqrt(sum((x - mean)²) / n) / mean

    The series is a complete observation window (normally 30 days), not a
    sample drawn from a larger population, so the denominator is ``n``.
    Fewer than two usable points, a zero/negative mean, or no usable points
    return ``None``.
    """
    usable = _prices(series, field="series")
    if len(usable) < 2:
        return None
    mean = sum(usable, ZERO) / Decimal(len(usable))
    if mean <= ZERO:
        return None
    variance = sum(((value - mean) ** 2 for value in usable), ZERO) / Decimal(
        len(usable)
    )
    return float(variance.sqrt() / mean)


def sell_signal(
    latest_avg: Number | None,
    avg_30d: Number | None,
    days_of_history: int | None,
) -> dict[str, Any]:
    """Compare today's average with the 30-day average.

    ``ratio = latest_avg / avg_30d``. At least :data:`MIN_SIGNAL_DAYS` days of
    history are required. ``ratio >= 1.05`` is ``above``, ``ratio <= 0.95`` is
    ``below``, and anything between is ``near``. Boundaries are inclusive.

    The message is informational and always ends with "Not financial advice."
    Missing inputs, a non-positive baseline and insufficient history return
    ``{'code': 'insufficient', 'ratio': None, 'message': ...}``.
    """
    if isinstance(days_of_history, bool) or days_of_history is None:
        raise ValueError("days_of_history must be a non-negative integer")
    if not isinstance(days_of_history, int) or days_of_history < 0:
        raise ValueError("days_of_history must be a non-negative integer")

    disclaimer = _("Not financial advice.")
    latest = _price(latest_avg, field="latest_avg")
    baseline = _price(avg_30d, field="avg_30d")
    if (
        days_of_history < MIN_SIGNAL_DAYS
        or latest is None
        or baseline is None
        or baseline == ZERO
    ):
        return {
            "code": "insufficient",
            "ratio": None,
            "message": (
                _("Not enough price history yet to compare today's average with "
                  "the 30-day average. %(disclaimer)s")
                % {"disclaimer": disclaimer}
            ),
        }

    ratio_decimal = latest / baseline
    ratio = float(ratio_decimal)
    percent = f"{ratio:.0%}"
    if ratio_decimal >= ABOVE_SIGNAL_RATIO:
        code = "above"
        message = (
            _("Today's average is %(percent)s of the 30-day average, above the "
              "usual range. %(disclaimer)s")
            % {"percent": percent, "disclaimer": disclaimer}
        )
    elif ratio_decimal <= BELOW_SIGNAL_RATIO:
        code = "below"
        message = (
            _("Today's average is %(percent)s of the 30-day average, below the "
              "usual range. %(disclaimer)s")
            % {"percent": percent, "disclaimer": disclaimer}
        )
    else:
        code = "near"
        message = (
            _("Today's average is %(percent)s of the 30-day average, close to the "
              "usual range. %(disclaimer)s")
            % {"percent": percent, "disclaimer": disclaimer}
        )
    return {"code": code, "ratio": ratio, "message": message}


def msp_gap(modal: Number | None, msp: Number | None) -> dict[str, Any]:
    """Percentage gap between a modal price and an MSP.

    ``pct = (modal - msp) / msp * 100``. Within ``±2%`` (inclusive) is ``near``;
    larger positive/negative gaps are ``above``/``below``. If either value is
    absent or the MSP is zero, no gap can be calculated: ``pct`` is ``None``
    and the neutral status ``near`` is returned so a missing MSP never creates
    a false "below MSP" warning.
    """
    latest = _price(modal, field="modal")
    support = _price(msp, field="msp")
    if latest is None or support is None or support == ZERO:
        return {"pct": None, "status": "near"}

    pct_decimal = (latest - support) / support * Decimal(100)
    if pct_decimal > NEAR_MSP_PCT:
        status = "above"
    elif pct_decimal < -NEAR_MSP_PCT:
        status = "below"
    else:
        status = "near"
    return {"pct": float(pct_decimal), "status": status}


def best_markets(
    markets: Iterable[Mapping[str, Any]] | None,
    quantity_qtl: Number,
    own_district: str | None,
    transport_cost_per_qtl: Number | None,
    *,
    rate_per_qtl_km: Number | None = None,
) -> list[dict[str, Any]]:
    """Rank mandis by take-home price after a transport estimate.

    ``markets`` is a sequence of ``{'name', 'district', 'modal'}`` mappings.
    Rows may also carry ``distance_km`` and ``distance_source`` from a real
    road-distance lookup. Rows without a usable modal price are skipped.
    Markets whose district matches ``own_district`` (case-insensitively) pay
    no transport cost.

    For non-local markets the transport per quintal is:

    * ``rate_per_qtl_km × distance_km`` when both are supplied (basis
      ``"distance"``); otherwise
    * ``transport_cost_per_qtl`` (basis ``"flat"``).

    For each market:

        net_per_qtl = modal - transport
        total = net_per_qtl * quantity_qtl
        gain_vs_local = net_per_qtl - best_local_modal

    ``best_local_modal`` is the highest modal price among markets in the
    farmer's own district. If there is no such market, ``gain_vs_local`` is
    ``None`` and every row carries a ``note`` explaining the missing baseline.
    Results are ordered by ``net_per_qtl`` descending, then name and district
    so equal prices sort predictably.

    ``quantity_qtl`` must be positive; transport inputs must be non-negative.
    Invalid numbers raise ``ValueError`` instead of producing a misleading
    ranking.
    """
    quantity = _as_decimal(quantity_qtl, field="quantity_qtl")
    if quantity is None or quantity <= ZERO:
        raise ValueError("quantity_qtl must be greater than zero")

    transport = _as_decimal(transport_cost_per_qtl, field="transport_cost_per_qtl")
    if transport is None:
        if isinstance(transport_cost_per_qtl, str) and transport_cost_per_qtl.strip():
            raise ValueError("transport_cost_per_qtl must be a number")
        transport = ZERO
    if transport < ZERO:
        raise ValueError("transport_cost_per_qtl cannot be negative")

    rate = _as_decimal(rate_per_qtl_km, field="rate_per_qtl_km")
    if rate is None:
        if isinstance(rate_per_qtl_km, str) and rate_per_qtl_km.strip():
            raise ValueError("rate_per_qtl_km must be a number")
        rate = ZERO
    if rate < ZERO:
        raise ValueError("rate_per_qtl_km cannot be negative")

    own = (own_district or "").strip()
    own_key = own.casefold()

    rows: list[dict[str, Any]] = []
    for index, market in enumerate(markets or (), start=1):
        try:
            name = str(market.get("name") or "").strip()
            district = str(market.get("district") or "").strip()
        except AttributeError as exc:
            raise TypeError(f"markets[{index - 1}] must be a mapping") from exc
        modal = _price(market.get("modal"), field=f"markets[{index - 1}].modal")
        if modal is None:
            continue
        local = bool(own_key) and district.casefold() == own_key
        distance = _distance(
            market.get("distance_km"),
            field=f"markets[{index - 1}].distance_km",
        )
        if local or distance is None or rate == ZERO:
            basis = "local" if local else "flat"
            per_qtl = ZERO if local else transport
        else:
            basis = "distance"
            per_qtl = _money(rate * distance)
        rows.append(
            {
                "name": name,
                "district": district,
                "modal": _money(modal),
                "transport_per_qtl": _money(per_qtl),
                "transport_basis": basis,
                "distance_km": None if local else _money(distance) if distance else None,
                "distance_source": str(market.get("distance_source") or "")
                if basis == "distance"
                else "",
                "is_local": local,
                "_modal_raw": modal,
                "_transport_raw": per_qtl,
            }
        )

    local_modals = [row["_modal_raw"] for row in rows if row["is_local"]]
    local_baseline = max(local_modals) if local_modals else None
    district_label = own or _("your district")
    if local_baseline is None:
        note = (
            _("No market found in %(district)s; gain_vs_local is not available "
              "because there is no local baseline.")
            % {"district": district_label}
        )
    else:
        note = (
            _("Compared with the best local modal price in %(district)s "
              "(₹%(price)s/qtl).")
            % {"district": district_label, "price": _money(local_baseline)}
        )

    ranked: list[dict[str, Any]] = []
    for row in rows:
        modal = row["_modal_raw"]
        transport_raw = row["_transport_raw"]
        net = modal - transport_raw
        gain = None if local_baseline is None else net - local_baseline
        ranked.append(
            {
                "name": row["name"],
                "district": row["district"],
                "modal": row["modal"],
                "transport_per_qtl": row["transport_per_qtl"],
                "transport_basis": row["transport_basis"],
                "distance_km": row["distance_km"],
                "distance_source": row["distance_source"],
                "is_local": row["is_local"],
                "net_per_qtl": _money(net),
                "total": _money(net * quantity),
                "gain_vs_local": None if gain is None else _money(gain),
                "note": note,
            }
        )

    ranked.sort(
        key=lambda row: (
            -row["net_per_qtl"],
            row["name"].casefold(),
            row["district"].casefold(),
        )
    )
    return ranked


__all__ = [
    "average",
    "best_markets",
    "msp_gap",
    "pct_change",
    "sell_signal",
    "spread",
    "volatility",
]
