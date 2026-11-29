"""Read-only query helpers for price data.

Every query starts from :func:`records` (``select_related`` on both foreign keys)
and excludes ``source='demo'`` unless :func:`include_demo` allows it. Aggregation
and percentage maths lives here; views stay thin.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.db.models import Avg, Count, F, Max, Min, OuterRef, Q, QuerySet, Subquery
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import MSP, Commodity, PriceRecord, SourceChoices, SyncLog, SyncStatus

CACHE_TTL = 60 * 15
CENT = Decimal("0.01")
DEFAULT_ORDERING = "arrival_date"
ORDERING_FIELDS = {
    "arrival_date": "arrival_date",
    "state": "market__state",
    "district": "market__district",
    "market": "market__name",
    "commodity": "commodity__name",
    "modal_price": "modal_price",
    "min_price": "min_price",
    "max_price": "max_price",
}


def include_demo() -> bool:
    """Demo price rows are only usable in development, never in production."""
    return bool(settings.DEBUG)


def records() -> QuerySet[PriceRecord]:
    """Base queryset: related objects loaded and demo rows hidden in production."""
    queryset = PriceRecord.objects.select_related("commodity", "market")
    return queryset if include_demo() else queryset.exclude(source=SourceChoices.DEMO)


def _money(value: Decimal | int | float | None) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def _kg(value: Decimal | int | float | None) -> Decimal | None:
    """Convert ₹/quintal to ₹/kg, rounded to paise."""
    if value is None:
        return None
    return (Decimal(str(value)) / 100).quantize(CENT, rounding=ROUND_HALF_UP)


def _commodity_q(commodity: Any) -> Q:
    """Accept a Commodity, a numeric pk, a slug or a display name."""
    if isinstance(commodity, Commodity):
        return Q(commodity=commodity)
    text = str(commodity).strip()
    if text.isdigit():
        return Q(commodity_id=int(text))
    return Q(commodity__slug__iexact=text) | Q(commodity__name__iexact=text)


def _state_q(state: str | None) -> Q:
    if not state or not state.strip():
        return Q()
    return Q(market__state__iexact=state.strip())


def latest_prices(
    *,
    state: str | None = None,
    district: str | None = None,
    commodity: Any | None = None,
    search: str | None = None,
    ordering: str | None = None,
) -> QuerySet[PriceRecord]:
    """Latest visible record per (market, commodity, variety, grade)."""
    visible = records()
    latest_date = (
        visible.filter(
            market_id=OuterRef("market_id"),
            commodity_id=OuterRef("commodity_id"),
            variety=OuterRef("variety"),
            grade=OuterRef("grade"),
        )
        .order_by("-arrival_date")
        .values("arrival_date")[:1]
    )
    queryset = visible.alias(_latest_date=Subquery(latest_date)).filter(
        arrival_date=F("_latest_date")
    )

    if state:
        queryset = queryset.filter(_state_q(state))
    if district and district.strip():
        queryset = queryset.filter(market__district__iexact=district.strip())
    if commodity:
        queryset = queryset.filter(_commodity_q(commodity))
    if search and search.strip():
        term = search.strip()
        queryset = queryset.filter(
            Q(commodity__name__icontains=term)
            | Q(market__name__icontains=term)
            | Q(market__district__icontains=term)
        )

    key = (ordering or DEFAULT_ORDERING).strip()
    descending = key.startswith("-")
    field = key.lstrip("-")
    if field not in ORDERING_FIELDS:
        raise ValueError(f"Unsupported ordering field: {field}")
    primary = (
        f"-{ORDERING_FIELDS[field]}" if descending else ORDERING_FIELDS[field]
    )
    return queryset.order_by(primary, "market__name", "commodity__name", "variety", "grade")


def distinct_states() -> QuerySet[str]:
    """States that currently have at least one visible price record."""
    return (
        records()
        .exclude(market__state="")
        .order_by()
        .values_list("market__state", flat=True)
        .distinct()
        .order_by("market__state")
    )


def districts_for(state: str | None) -> QuerySet[str]:
    """Districts with visible price records in ``state``."""
    queryset = records().exclude(market__district="")
    if state:
        queryset = queryset.filter(_state_q(state))
    return (
        queryset.order_by()
        .values_list("market__district", flat=True)
        .distinct()
        .order_by("market__district")
    )


def commodities_list(state: str | None = None) -> QuerySet[Commodity]:
    """Commodities with visible price records, optionally restricted to a state.

    ``Commodity`` has no forward foreign keys, so there is nothing for
    ``select_related`` to load on this queryset.
    """
    visible = records().filter(_state_q(state))
    return (
        Commodity.objects.filter(price_records__pk__in=Subquery(visible.values("pk")))
        .distinct()
        .order_by("name")
    )


def commodity_snapshot(commodity: Any, state: str | None = None) -> dict[str, Any]:
    """Summary of the latest available date for one commodity."""
    queryset = records().filter(_commodity_q(commodity)).filter(_state_q(state))
    latest_date = queryset.aggregate(latest=Max("arrival_date"))["latest"]
    empty = {
        "latest_date": None,
        "market_count": 0,
        "avg_modal": None,
        "min_modal": None,
        "max_modal": None,
        "spread": None,
        "cheapest_market": None,
        "highest_market": None,
        "freshness": freshness_status(None),
        "has_demo": False,
    }
    if latest_date is None:
        return empty

    rows = list(
        queryset.filter(arrival_date=latest_date).order_by("market__name", "commodity__name")
    )
    priced = [row for row in rows if row.modal_price is not None]
    modals = [row.modal_price for row in priced]

    def market_detail(row: PriceRecord | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "name": row.market.name,
            "district": row.market.district,
            "state": row.market.state,
            "modal": _money(row.modal_price),
        }

    cheapest = min(priced, key=lambda row: row.modal_price, default=None)
    highest = max(priced, key=lambda row: row.modal_price, default=None)
    return {
        "latest_date": latest_date,
        "market_count": len({row.market_id for row in rows}),
        "avg_modal": _money(sum(modals, Decimal("0")) / len(modals)) if modals else None,
        "min_modal": _money(min(modals)) if modals else None,
        "max_modal": _money(max(modals)) if modals else None,
        "spread": _money(max(modals) - min(modals)) if modals else None,
        "cheapest_market": market_detail(cheapest),
        "highest_market": market_detail(highest),
        "freshness": freshness_status(latest_date),
        "has_demo": include_demo()
        and queryset.filter(source=SourceChoices.DEMO).exists(),
    }


def commodity_has_demo(commodity: Any, state: str | None = None) -> bool:
    """Whether any visible demo row contributes to this commodity's page."""
    if not include_demo():
        return False
    return (
        records()
        .filter(_commodity_q(commodity))
        .filter(_state_q(state))
        .filter(source=SourceChoices.DEMO)
        .exists()
    )


def price_history(
    commodity: Any, *, state: str | None = None, days: int = 365
) -> QuerySet[PriceRecord]:
    """Visible stored rows for one commodity in the last ``days`` dates.

    The caller validates ``days``. ``records()`` excludes demo rows in production,
    so a CSV built from this queryset can never leak demo data outside development.
    """
    today = timezone.localdate()
    cutoff = today - timedelta(days=days - 1)
    return (
        records()
        .filter(_commodity_q(commodity))
        .filter(_state_q(state))
        .filter(arrival_date__range=(cutoff, today))
        .order_by("-arrival_date", "market__name", "variety", "grade")
    )


def markets_for_commodity(
    commodity: Any, state: str | None = None, latest_date: date | None = None
) -> list[dict[str, Any]]:
    """One row per market on the latest date, aggregated across varieties/grades."""
    queryset = records().filter(_commodity_q(commodity)).filter(_state_q(state))
    if latest_date is None:
        latest_date = queryset.aggregate(latest=Max("arrival_date"))["latest"]
    if latest_date is None:
        return []

    rows = list(
        queryset.filter(arrival_date=latest_date)
        .values("market_id", "market__name", "market__district", "market__state")
        .annotate(
            modal=Avg("modal_price"),
            min_modal=Min("modal_price"),
            max_modal=Max("modal_price"),
        )
    )
    highest = max(
        (row["modal"] for row in rows if row["modal"] is not None), default=None
    )

    def view(row: dict[str, Any]) -> dict[str, Any]:
        modal = _money(row["modal"])
        bar = 0.0
        if modal is not None and highest:
            bar = round(float(modal / highest * 100), 1)
        return {
            "id": row["market_id"],
            "name": row["market__name"],
            "district": row["market__district"],
            "state": row["market__state"],
            "modal": modal,
            "modal_kg": _kg(row["modal"]),
            "min_price": _money(row["min_modal"]),
            "min_kg": _kg(row["min_modal"]),
            "max_price": _money(row["max_modal"]),
            "max_kg": _kg(row["max_modal"]),
            "bar_pct": max(0.0, min(100.0, bar)),
        }

    return sorted(
        (view(row) for row in rows),
        key=lambda row: (row["modal"] is not None, row["modal"] or Decimal("0")),
        reverse=True,
    )


def daily_average_series(
    commodity: Any, state: str | None = None, days: int = 30
) -> list[dict[str, Any]]:
    """Daily avg/min/max modal price for the last ``days`` available dates."""
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 365:
        raise ValueError("days must be an integer between 1 and 365")

    queryset = records().filter(_commodity_q(commodity)).filter(_state_q(state))
    latest_date = queryset.aggregate(latest=Max("arrival_date"))["latest"]
    if latest_date is None:
        return []

    start = latest_date - timedelta(days=days - 1)
    rows = (
        queryset.filter(arrival_date__gte=start)
        .values("arrival_date")
        .annotate(
            avg_modal=Avg("modal_price"),
            min_modal=Min("modal_price"),
            max_modal=Max("modal_price"),
        )
        .order_by("arrival_date")
    )
    return [
        {
            "date": row["arrival_date"],
            "avg_modal": _money(row["avg_modal"]),
            "min": _money(row["min_modal"]),
            "max": _money(row["max_modal"]),
        }
        for row in rows
    ]


def top_movers(
    *, days: int = 1, limit: int = 5, state: str | None = None
) -> dict[str, list[dict[str, Any]]]:
    """Commodities with the largest % change in average modal price.

    ``days`` is 1 (day-over-day) or 7 (week-over-week). Commodities without an
    earlier date on or before the target date are skipped. All commodities are
    read in one grouped query so the cached dashboard stays within its query
    budget even on a cold cache.
    """
    if days not in (1, 7):
        raise ValueError("days must be 1 or 7")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ValueError("limit must be an integer between 1 and 50")

    grouped: dict[int, dict[str, Any]] = {}
    rows = (
        records()
        .filter(_state_q(state))
        .values(
            "commodity_id",
            "commodity__name",
            "commodity__slug",
            "arrival_date",
        )
        .annotate(avg=Avg("modal_price"))
        .order_by("commodity_id", "arrival_date")
    )
    for row in rows:
        entry = grouped.setdefault(
            row["commodity_id"],
            {
                "name": row["commodity__name"],
                "slug": row["commodity__slug"],
                "dates": [],
            },
        )
        entry["dates"].append((row["arrival_date"], row["avg"]))

    movers: list[dict[str, Any]] = []
    for entry in grouped.values():
        dated = entry["dates"]
        latest_date, current = dated[-1]
        target = latest_date - timedelta(days=days)
        previous = next(
            ((when, avg) for when, avg in reversed(dated) if when <= target), None
        )
        if not current or not previous or not previous[1]:
            continue

        change = (Decimal(str(current)) - Decimal(str(previous[1]))) / Decimal(
            str(previous[1])
        ) * 100
        movers.append(
            {
                "commodity": entry["name"],
                "slug": entry["slug"],
                "latest_date": latest_date,
                "previous_date": previous[0],
                "latest_avg": _money(current),
                "previous_avg": _money(previous[1]),
                "change_pct": _money(change),
            }
        )

    gainers = sorted(
        (item for item in movers if item["change_pct"] > 0),
        key=lambda item: item["change_pct"],
        reverse=True,
    )[:limit]
    losers = sorted(
        (item for item in movers if item["change_pct"] < 0),
        key=lambda item: item["change_pct"],
    )[:limit]
    return {"gainers": gainers, "losers": losers}


def msp_for_commodity(
    commodity: Any,
    *,
    marketing_year: str | None = None,
    season: str | None = None,
) -> MSP | None:
    """Most recent admin-supplied MSP for a commodity, or ``None``.

    Rows are ranked by ``marketing_year`` descending, then season and primary
    key, so a newly imported year wins without deleting older official rows.
    This selector never creates or guesses an MSP value.
    """
    queryset = MSP.objects.filter(_commodity_q(commodity))
    if marketing_year and marketing_year.strip():
        queryset = queryset.filter(marketing_year__iexact=marketing_year.strip())
    if season and season.strip():
        queryset = queryset.filter(season__iexact=season.strip())
    return queryset.order_by("-marketing_year", "season", "-pk").first()


def latest_sync() -> SyncLog | None:
    """Most recent successful sync, or None if none has ever succeeded."""
    return (
        SyncLog.objects.filter(status=SyncStatus.SUCCESS)
        .order_by("-finished_at", "-started_at")
        .first()
    )


def freshness_status(
    latest_arrival_date: date | None, *, today: date | None = None
) -> str:
    """fresh (0–1d), aging (2–3d) or stale (>3d or no data)."""
    if latest_arrival_date is None:
        return "stale"
    today = today or timezone.localdate()
    age = (today - latest_arrival_date).days
    if age <= 1:
        return "fresh"
    if age <= 3:
        return "aging"
    return "stale"


def commodity_suggestions(query: str, *, limit: int = 8) -> list[dict[str, str]]:
    """Distinct commodity names/slugs for autocomplete (minimum two characters)."""
    text = (query or "").strip()
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
        limit = 8
    if not 2 <= len(text) <= 100:
        return []
    rows = (
        records()
        .filter(commodity__name__icontains=text)
        .order_by("commodity__name", "commodity__slug")
        .values("commodity__name", "commodity__slug")
        .distinct()[:limit]
    )
    return [
        {"name": row["commodity__name"], "slug": row["commodity__slug"]} for row in rows
    ]


def dashboard_stats(*, sync: SyncLog | None = None) -> dict[str, Any]:
    """Counts and freshness for the home page, using only visible price rows."""
    sync = latest_sync() if sync is None else sync
    visible = records()
    latest_date = visible.aggregate(latest=Max("arrival_date"))["latest"]
    return {
        "commodities": visible.values("commodity_id").distinct().count(),
        "mandis": visible.values("market_id").distinct().count(),
        "states": (
            visible.exclude(market__state="")
            .values("market__state")
            .distinct()
            .count()
        ),
        "latest_date": latest_date,
        "last_updated": (sync.finished_at or sync.started_at) if sync else None,
        "freshness": freshness_status(latest_date),
        "has_demo": include_demo()
        and visible.filter(source=SourceChoices.DEMO).exists(),
    }


def popular_price_cards(*, limit: int = 6) -> list[dict[str, Any]]:
    """One latest visible price per most-tracked commodity, with daily change."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 12:
        raise ValueError("limit must be an integer between 1 and 12")

    counts = list(
        records()
        .values("commodity_id")
        .annotate(row_count=Count("pk"))
        .order_by("-row_count", "commodity__name")[:limit]
    )
    if not counts:
        return []
    commodities = {
        commodity.pk: commodity
        for commodity in Commodity.objects.filter(
            pk__in=[row["commodity_id"] for row in counts]
        )
    }

    def newer_card(candidate: Any, current: Any) -> bool:
        """Match latest_prices(ordering="-arrival_date") tie-breaking."""
        if candidate.arrival_date != current.arrival_date:
            return candidate.arrival_date > current.arrival_date
        def key(row: Any) -> tuple[str, str, str, str]:
            return (row.market.name, row.commodity.name, row.variety, row.grade)

        return key(candidate) < key(current)

    rows = list(
        records()
        .filter(commodity_id__in=[row["commodity_id"] for row in counts])
        .select_related("commodity", "market")
        .order_by("commodity_id", "arrival_date", "market__name", "variety", "grade")
    )
    identities: dict[tuple[int, int, str, str], list[Any]] = {}
    for row in rows:
        key = (row.commodity_id, row.market_id, row.variety, row.grade)
        identities.setdefault(key, []).append(row)

    latest_by_commodity: dict[int, Any] = {}
    previous_by_identity: dict[tuple[int, int, str, str], Any] = {}
    for key, identity_rows in identities.items():
        latest_date = max(row.arrival_date for row in identity_rows)
        latest = min(
            (row for row in identity_rows if row.arrival_date == latest_date),
            key=lambda row: (
                row.market.name,
                row.commodity.name,
                row.variety,
                row.grade,
            ),
        )
        previous_by_identity[key] = next(
            (
                row
                for row in reversed(identity_rows)
                if row.arrival_date < latest.arrival_date and row.modal_price is not None
            ),
            None,
        )
        current_best = latest_by_commodity.get(key[0])
        if current_best is None or newer_card(latest, current_best):
            latest_by_commodity[key[0]] = latest

    cards: list[dict[str, Any]] = []
    for count in counts:
        commodity = commodities.get(count["commodity_id"])
        if commodity is None:
            continue
        row = latest_by_commodity.get(commodity.pk)
        if row is None or row.modal_price is None:
            continue

        previous = previous_by_identity.get(
            (row.commodity_id, row.market_id, row.variety, row.grade)
        )
        change = None
        if previous:
            change = _money(
                (row.modal_price - Decimal(str(previous.modal_price)))
                / Decimal(str(previous.modal_price))
                * 100
            )
        if change is None:
            trend, label=_("flat"), _("Building history")
        elif change == 0:
            trend, label=_("flat"), _("No change")
        else:
            trend = "up" if change > 0 else "down"
            label = f"{change:+.2f}%"

        cards.append(
            {
                "commodity": commodity.name,
                "slug": commodity.slug,
                "market": row.market.name,
                "modal": _money(row.modal_price),
                "date": row.arrival_date,
                "change_pct": change,
                "change_label": label,
                "trend": trend,
                "badge": (
                    "demo" if row.source == SourceChoices.DEMO and include_demo() else None
                ),
                "row_count": count["row_count"],
            }
        )
    return cards


def dashboard_data() -> dict[str, Any]:
    """Cached home-page data; a new sync or new row invalidates the cache."""
    sync = latest_sync()
    state = PriceRecord.objects.aggregate(
        rows=Count("pk"), latest_pk=Max("pk"), latest_fetch=Max("fetched_at")
    )
    revision = sha256(
        (
            f"{sync.pk if sync else 0}:{state['rows']}:"
            f"{state['latest_pk']}:{state['latest_fetch']}"
        ).encode()
    ).hexdigest()[:16]
    cache_key = f"prices:dashboard:{include_demo()}:{revision}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    def mover_view(item: dict[str, Any]) -> dict[str, Any]:
        percent = item["change_pct"]
        return {
            **item,
            "trend": "up" if percent > 0 else "down",
            "change_label": f"{percent:+.2f}%",
        }

    movers = top_movers(days=1, limit=5)
    data = {
        "stats": dashboard_stats(sync=sync),
        "price_cards": popular_price_cards(),
        "gainers": [mover_view(item) for item in movers["gainers"]],
        "losers": [mover_view(item) for item in movers["losers"]],
        "latest_sync": sync,
    }
    cache.set(cache_key, data, CACHE_TTL)
    return data
