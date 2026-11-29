"""DB-backed wrappers around the pure functions in :mod:`apps.insights.calculations`.

These functions are intentionally thin: they read rows through
``apps.prices.selectors``, shape them into plain lists/dicts, and delegate all
insight maths to the pure module. No HTML, request or ORM logic belongs here
beyond the selector calls.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from apps.prices import selectors

from . import calculations, distance


def price_change(commodity: Any, *, state: str | None = None, days: int = 7) -> float | None:
    """Percent change over ``days`` using the nearest available earlier date.

    The latest stored daily average is compared with the last daily average on
    or before ``latest_date - days``. Returns ``None`` when there is no usable
    history, matching :func:`apps.insights.calculations.pct_change`.
    """
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        raise ValueError("days must be a positive integer")

    series = selectors.daily_average_series(commodity, state=state, days=365)
    if not series:
        return None

    latest = series[-1]
    target = latest["date"] - timedelta(days=days)
    previous = next(
        (point for point in reversed(series[:-1]) if point["date"] <= target), None
    )
    if previous is None:
        return None
    return calculations.pct_change(latest["avg_modal"], previous["avg_modal"])


def spread(commodity: Any, *, state: str | None = None) -> Decimal:
    """Latest-date modal price spread across markets for one commodity."""
    markets = selectors.markets_for_commodity(commodity, state=state)
    return calculations.spread([market["modal"] for market in markets])


def volatility(
    commodity: Any, *, state: str | None = None, days: int = 30
) -> float | None:
    """Population standard deviation / mean of the last ``days`` daily averages."""
    series = selectors.daily_average_series(commodity, state=state, days=days)
    return calculations.volatility([point["avg_modal"] for point in series])


def sell_signal(
    commodity: Any, *, state: str | None = None, days: int = 30
) -> dict[str, Any]:
    """Informational buy/sell signal for a commodity from stored daily averages."""
    series = selectors.daily_average_series(commodity, state=state, days=days)
    averages = [point["avg_modal"] for point in series if point["avg_modal"] is not None]
    return calculations.sell_signal(
        latest_avg=averages[-1] if averages else None,
        avg_30d=calculations.average(averages),
        days_of_history=len(averages),
    )


def detail_insights(
    commodity: Any,
    *,
    state: str | None = None,
    series: list[dict[str, Any]] | None = None,
    modal: Any = None,
) -> dict[str, Any]:
    """Values rendered by the two insight cards on a commodity page.

    ``series`` and ``modal`` may be supplied by the caller when it has already
    fetched them for the chart/snapshot, avoiding duplicate queries. Nothing
    here writes to the database or guesses an MSP: the MSP row comes straight
    from :func:`apps.prices.selectors.msp_for_commodity`.
    """
    if series is None:
        series = selectors.daily_average_series(commodity, state=state, days=30)
    averages = [point["avg_modal"] for point in series if point["avg_modal"] is not None]
    latest_avg = averages[-1] if averages else None
    avg_30d = calculations.average(averages)
    signal = calculations.sell_signal(
        latest_avg=latest_avg,
        avg_30d=avg_30d,
        days_of_history=len(averages),
    )

    msp = selectors.msp_for_commodity(commodity)
    if modal is None:
        modal = selectors.commodity_snapshot(commodity, state=state)["avg_modal"]
    gap = calculations.msp_gap(modal, msp.price_per_quintal if msp else None)

    return {
        "signal": signal,
        "latest_avg": latest_avg,
        "avg_30d": avg_30d,
        "days_of_history": len(averages),
        "modal": modal,
        "msp": msp,
        "msp_gap": gap,
    }


def msp_gap(
    commodity: Any,
    *,
    state: str | None = None,
    marketing_year: str | None = None,
    season: str | None = None,
) -> dict[str, Any]:
    """Gap between the latest average modal price and an admin-supplied MSP."""
    msp = selectors.msp_for_commodity(
        commodity, marketing_year=marketing_year, season=season
    )
    modal = selectors.commodity_snapshot(commodity, state=state)["avg_modal"]
    return calculations.msp_gap(modal, msp.price_per_quintal if msp else None)


def best_markets(
    commodity: Any,
    *,
    state: str | None = None,
    quantity_qtl: Any,
    own_district: str | None = None,
    transport_cost_per_qtl: Any = 0,
    rate_per_qtl_km: Any = 0,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Rank the commodity's latest mandi prices after transport.

    When ``rate_per_qtl_km`` is positive, real road distances are looked up
    from the farmer's district to each non-local market. Failed lookups fall
    back to ``transport_cost_per_qtl`` and are labelled in the result rows.
    """
    markets = selectors.markets_for_commodity(commodity, state=state)
    own = (own_district or "").strip()
    own_key = own.casefold()
    try:
        rate = Decimal(str(rate_per_qtl_km or 0))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("rate_per_qtl_km must be a number") from exc

    distances: dict[tuple[str, str | None], Decimal | None] = {}
    if rate > 0 and own_key:
        destinations = sorted(
            {
                (market["district"], market["state"])
                for market in markets
                if market["district"]
                and market["district"].casefold() != own_key
            }
        )
        distances = distance.road_distances(own, state, destinations)

    plain = []
    for market in markets:
        key = (market["district"], market["state"])
        km = distances.get(key)
        plain.append(
            {
                "name": market["name"],
                "district": market["district"],
                "modal": market["modal"],
                "distance_km": km,
                "distance_source": distance.DISTANCE_SOURCE if km is not None else "",
            }
        )
    ranked = calculations.best_markets(
        plain,
        quantity_qtl=quantity_qtl,
        own_district=own_district,
        transport_cost_per_qtl=transport_cost_per_qtl,
        rate_per_qtl_km=rate,
    )
    if limit is None:
        return ranked
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ValueError("limit must be an integer between 1 and 50")
    return ranked[:limit]


__all__ = [
    "best_markets",
    "detail_insights",
    "msp_gap",
    "price_change",
    "sell_signal",
    "spread",
    "volatility",
]
