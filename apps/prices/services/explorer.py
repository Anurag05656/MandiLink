"""Parsing and presentation helpers for the public Price Explorer.

Views only call :func:`PriceFilters.from_query` and :func:`search_prices`.
Sorting, pagination URLs and the ₹/kg display values are built here so the
templates stay declarative and every number traces back to a stored row.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.utils.translation import gettext_lazy as _

from ..models import SourceChoices
from ..selectors import _kg, _money, districts_for, latest_prices

PAGE_SIZE = 25
MAX_PAGE = 10000
DEFAULT_SORT = "date"
SORT_FIELDS = {
    "commodity": "commodity",
    "market": "market",
    "district": "district",
    "min": "min_price",
    "modal": "modal_price",
    "max": "max_price",
    "date": "arrival_date",
}
SORT_LABELS = {
    "commodity": _("Commodity"),
    "market": _("Market"),
    "district": _("District"),
    "min": _("Min"),
    "modal": _("Modal"),
    "max": _("Max"),
    "date": _("Date"),
}
def default_desc(sort: str) -> bool:
    """Newest first by default; other columns start ascending."""
    return sort == DEFAULT_SORT


@dataclass(frozen=True)
class PriceFilters:
    """Validated, bounded query parameters for the explorer."""

    state: str = ""
    district: str = ""
    commodity: str = ""
    search: str = ""
    sort: str = DEFAULT_SORT
    desc: bool = True
    page: int = 1

    @classmethod
    def from_query(cls, params: Mapping[str, str]) -> PriceFilters:
        def text(key: str, max_length: int = 100) -> str:
            return (params.get(key) or "").strip()[:max_length]

        sort = text("sort", 20)
        if sort not in SORT_FIELDS:
            sort = DEFAULT_SORT
        direction = text("dir", 5).casefold()
        desc = (
            direction == "desc"
            if direction in {"asc", "desc"}
            else default_desc(sort)
        )
        raw_page = text("page", 6)
        page = (
            int(raw_page)
            if raw_page.isdigit() and 1 <= int(raw_page) <= MAX_PAGE
            else 1
        )
        return cls(
            state=text("state"),
            district=text("district"),
            commodity=text("commodity"),
            search=text("search"),
            sort=sort,
            desc=desc,
            page=page,
        )


def query_url(
    filters: PriceFilters,
    *,
    sort: str | None = None,
    desc: bool | None = None,
    page: int | None = None,
) -> str:
    """Query string that preserves every active filter."""
    sort_key = sort or filters.sort
    if desc is None:
        descending = filters.desc if sort_key == filters.sort else default_desc(sort_key)
    else:
        descending = desc
    page_no = filters.page if page is None else page

    params: list[tuple[str, str]] = []
    for key in ("state", "district", "commodity", "search"):
        value = getattr(filters, key)
        if value:
            params.append((key, value))
    if sort_key != DEFAULT_SORT:
        params.append(("sort", sort_key))
    if descending != default_desc(sort_key):
        params.append(("dir", "desc" if descending else "asc"))
    if page_no != 1:
        params.append(("page", str(page_no)))
    return "?" + urlencode(params) if params else ""


def _sort_url(filters: PriceFilters, field: str) -> str:
    descending = not filters.desc if filters.sort == field else default_desc(field)
    return query_url(filters, sort=field, desc=descending, page=1)


def sort_headers(filters: PriceFilters) -> dict[str, dict[str, str | bool]]:
    """URL, ARIA sort state and direction arrow for each sortable column."""
    headers: dict[str, dict[str, str | bool]] = {}
    for key, label in SORT_LABELS.items():
        active = filters.sort == key
        headers[key] = {
            "label": label,
            "url": _sort_url(filters, key),
            "active": active,
            "aria_sort": (
                "descending" if filters.desc else "ascending"
            )
            if active
            else "none",
            "arrow": ("▼" if filters.desc else "▲") if active else "",
        }
    return headers


def _row_view(row: Any) -> dict[str, Any]:
    return {
        "commodity": row.commodity.name,
        "slug": row.commodity.slug,
        "market": row.market.name,
        "district": row.market.district,
        "state": row.market.state,
        "min_value": row.min_price,
        "modal_value": row.modal_price,
        "max_value": row.max_price,
        "min_price": _money(row.min_price),
        "modal_price": _money(row.modal_price),
        "max_price": _money(row.max_price),
        "min_kg": _kg(row.min_price),
        "modal_kg": _kg(row.modal_price),
        "max_kg": _kg(row.max_price),
        "date": row.arrival_date,
        "source": row.source,
        "demo": row.source == SourceChoices.DEMO,
    }


def search_prices(filters: PriceFilters) -> dict[str, Any]:
    """Return one page of latest prices plus the links needed to navigate it."""
    if filters.state and filters.district:
        available = {name.casefold() for name in districts_for(filters.state)}
        if filters.district.casefold() not in available:
            filters = replace(filters, district="")

    ordering = f"{'-' if filters.desc else ''}{SORT_FIELDS[filters.sort]}"
    queryset = latest_prices(
        state=filters.state or None,
        district=filters.district or None,
        commodity=filters.commodity or None,
        search=filters.search or None,
        ordering=ordering,
    )
    page_obj = Paginator(queryset, PAGE_SIZE).get_page(filters.page)
    return {
        "filters": filters,
        "page_obj": page_obj,
        "rows": [_row_view(row) for row in page_obj.object_list],
        "sort_headers": sort_headers(filters),
        "prev_url": (
            query_url(filters, page=page_obj.previous_page_number())
            if page_obj.has_previous()
            else None
        ),
        "next_url": (
            query_url(filters, page=page_obj.next_page_number())
            if page_obj.has_next()
            else None
        ),
    }
