"""Presentation helpers for the public commodity detail page.

The view parses the state parameter and picks a template; this module assembles
the DB-backed snapshot, market table, chart payload and accessible summary.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from django.templatetags.static import static
from django.utils.translation import gettext_lazy as _

from apps.insights.services import detail_insights

from ..models import Commodity
from ..selectors import (
    _kg,
    commodity_has_demo,
    commodity_snapshot,
    daily_average_series,
    distinct_states,
    latest_sync,
    markets_for_commodity,
)

RANGES = (7, 30, 90)
INITIAL_RANGE = 30
MIN_CHART_DAYS = 3


@dataclass(frozen=True)
class DetailFilters:
    """Validated state filter, with a settings-backed default."""

    state: str = ""

    @classmethod
    def from_query(
        cls, params: Mapping[str, str], *, default_state: str = ""
    ) -> DetailFilters:
        raw = params.get("state") if "state" in params else default_state
        return cls(state=(raw or "").strip()[:100])


def _number(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def _money(value: Decimal | None) -> str:
    return "—" if value is None else f"₹{value:,.2f}"


def series_payload(rows: list[dict[str, Any]]) -> dict[str, list[str | float | None]]:
    """JSON-safe series for Chart.js; every value comes from stored prices."""
    return {
        "labels": [row["date"].isoformat() for row in rows],
        "avg": [_number(row["avg_modal"]) for row in rows],
        "min": [_number(row["min"]) for row in rows],
        "max": [_number(row["max"]) for row in rows],
    }


def chart_summary(commodity_name: str, rows: list[dict[str, Any]], state: str) -> str:
    """Visually hidden, spoken description of the trend chart."""
    scope = f" in {state}" if state else _(" across India")
    if not rows:
        return _(
            "No stored price history is available for %(commodity)s%(scope)s."
        ) % {"commodity": commodity_name, "scope": scope}

    values = [row["avg_modal"] for row in rows if row["avg_modal"] is not None]
    if len(rows) < MIN_CHART_DAYS:
        return (
            _("%(commodity)s%(scope)s has %(count)s recorded price date%(plural)s. "
              "A trend chart appears after at least three dates have been collected.")
            % {
                "commodity": commodity_name,
                "scope": scope,
                "count": len(rows),
                "plural": "s" if len(rows) != 1 else "",
            }
        )
    if not values:
        return _(
            "No modal prices have been reported for %(commodity)s%(scope)s yet."
        ) % {"commodity": commodity_name, "scope": scope}

    first, last = rows[0], rows[-1]
    return (
        _("Average modal price for %(commodity)s%(scope)s from "
          "%(start)s to %(end)s: started at %(first)s per quintal, "
          "ended at %(last)s per quintal; daily averages ranged from "
          "%(low)s to %(high)s per quintal across %(count)s recorded dates.")
        % {
            "commodity": commodity_name,
            "scope": scope,
            "start": f"{first['date']:%d %b %Y}",
            "end": f"{last['date']:%d %b %Y}",
            "first": _money(first["avg_modal"]),
            "last": _money(last["avg_modal"]),
            "low": _money(min(values)),
            "high": _money(max(values)),
            "count": len(rows),
        }
    )


def state_options(states: list[str], selected: str) -> list[str]:
    """Keep a configured default visible even before it has price rows."""
    options = list(states)
    if selected and not any(state.casefold() == selected.casefold() for state in options):
        options.append(selected)
    return sorted(options, key=str.casefold)


def build_detail(
    commodity: Commodity,
    filters: DetailFilters,
    *,
    api_url: str,
) -> dict[str, Any]:
    """Assemble every value rendered by the commodity detail template."""
    state = filters.state or None
    snapshot = commodity_snapshot(commodity, state)
    markets = markets_for_commodity(commodity, state, snapshot["latest_date"])
    rows = daily_average_series(commodity, state=state, days=INITIAL_RANGE)
    series = series_payload(rows)
    sync = latest_sync()

    def price_pair(value: Decimal | None) -> dict[str, Decimal | None]:
        return {"qtl": value, "kg": _kg(value)}

    return {
        "commodity": commodity,
        "selected_state": filters.state,
        "states": state_options(list(distinct_states()), filters.state),
        "snapshot": snapshot,
        "stats": {
            "avg": price_pair(snapshot["avg_modal"]),
            "low": price_pair(snapshot["min_modal"]),
            "high": price_pair(snapshot["max_modal"]),
            "spread": price_pair(snapshot["spread"]),
        },
        "markets": markets,
        "insights": detail_insights(
            commodity, state=state, series=rows, modal=snapshot["avg_modal"]
        ),
        "series": series,
        "has_history": len(series["labels"]) >= MIN_CHART_DAYS,
        "chart_summary": chart_summary(commodity.name, rows, filters.state),
        "has_demo": commodity_has_demo(commodity, state),
        "ranges": RANGES,
        "initial_range": INITIAL_RANGE,
        "last_updated": (sync.finished_at or sync.started_at) if sync else None,
        "detail_config": {
            "slug": commodity.slug,
            "name": commodity.name,
            "state": filters.state,
            "apiUrl": api_url,
            "chartUrl": static("vendor/js/chart.umd.min.js"),
            "range": INITIAL_RANGE,
            "series": series,
        },
    }
