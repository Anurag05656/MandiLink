"""Read-only query helpers for marketplace pages.

Views stay thin: filtering, dashboard counts and pagination live here.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator

from apps.accounts.models import Role
from apps.prices.models import Commodity

from .models import Inquiry, Listing, ListingStatus

PAGE_SIZE = 12
ACTIVE_STATUSES = [ListingStatus.OPEN, ListingStatus.RESERVED]


def _text(value: Any) -> str:
    if value is None:
        return ""
    return value.strip() if isinstance(value, str) else str(value)


def listing_queryset():
    """Base listing queryset with all display relations loaded."""
    return Listing.objects.select_related(
        "farmer", "farmer__profile", "commodity"
    ).order_by("-created_at", "-pk")


def filtered_listings(filters: Mapping[str, Any]):
    """Public grid: open/reserved listings newest first, with clean filters."""
    queryset = listing_queryset().filter(status__in=ACTIVE_STATUSES)
    commodity = _text(filters.get("commodity"))
    if commodity:
        queryset = queryset.filter(commodity__slug__iexact=commodity)

    state = _text(filters.get("state"))
    if state:
        queryset = queryset.filter(state__iexact=state)

    district = _text(filters.get("district"))
    if district:
        queryset = queryset.filter(district__iexact=district)

    for field, lookup in (
        ("min_price", "asking_price__gte"),
        ("max_price", "asking_price__lte"),
        ("min_quantity", "quantity_qtl__gte"),
        ("max_quantity", "quantity_qtl__lte"),
    ):
        value = filters.get(field)
        if value is not None and value != "":
            queryset = queryset.filter(**{lookup: Decimal(str(value))})
    return queryset


def filter_commodities():
    """Commodities with at least one active listing, for the public filter."""
    return (
        Commodity.objects.filter(listings__status__in=ACTIVE_STATUSES)
        .distinct()
        .order_by("name")
    )


def filter_states():
    """States with at least one active listing."""
    return (
        Listing.objects.filter(status__in=ACTIVE_STATUSES)
        .exclude(state="")
        .order_by()
        .values_list("state", flat=True)
        .distinct()
        .order_by("state")
    )


def filter_districts(state: str | None = None):
    """Districts with at least one active listing in ``state``."""
    queryset = Listing.objects.filter(status__in=ACTIVE_STATUSES).exclude(district="")
    if state:
        queryset = queryset.filter(state__iexact=state)
    return (
        queryset.order_by()
        .values_list("district", flat=True)
        .distinct()
        .order_by("district")
    )


def paginate(queryset, page: Any, *, per_page: int = PAGE_SIZE):
    """Return a valid page even when ``page`` is missing or out of range."""
    paginator = Paginator(queryset, per_page)
    try:
        return paginator.page(page)
    except PageNotAnInteger:
        return paginator.page(1)
    except EmptyPage:
        return paginator.page(paginator.num_pages)


def offers_for_listing(listing: Listing):
    """Offers on one listing, newest first, for the farmer's review."""
    return (
        Inquiry.objects.filter(listing=listing)
        .select_related("buyer", "buyer__profile", "listing", "listing__farmer")
        .order_by("-created_at", "-pk")
    )


def dashboard_data(user, *, active_tab: str = "") -> dict[str, Any]:
    """Counts and querysets for ``/me/``, split by role."""
    profile = getattr(user, "profile", None)
    role = getattr(profile, "role", None)
    notifications = list(user.notifications.all()[:5]) if user.is_authenticated else []
    context: dict[str, Any] = {
        "profile": profile,
        "notifications": notifications,
        "unread_notifications_count": user.notifications.filter(is_read=False).count()
        if user.is_authenticated
        else 0,
        "active_tab": active_tab or ("listings" if role == Role.FARMER else "offers"),
        "listing_count": 0,
        "offers_count": 0,
        "listings": [],
        "offers": [],
    }

    if role == Role.FARMER:
        listings = listing_queryset().filter(farmer=user)
        offers = (
            Inquiry.objects.filter(listing__farmer=user)
            .select_related("buyer", "buyer__profile", "listing", "listing__commodity")
            .order_by("-created_at", "-pk")
        )
        context.update(
            {
                "listings": listings,
                "offers": offers,
                "listing_count": listings.count(),
                "offers_count": offers.count(),
            }
        )
    elif role == Role.BUYER:
        offers = (
            Inquiry.objects.filter(buyer=user)
            .select_related(
                "listing", "listing__commodity", "listing__farmer", "listing__farmer__profile"
            )
            .order_by("-created_at", "-pk")
        )
        context.update({"offers": offers, "offers_count": offers.count()})
    return context


__all__ = [
    "PAGE_SIZE",
    "dashboard_data",
    "filter_commodities",
    "filter_districts",
    "filter_states",
    "filtered_listings",
    "listing_queryset",
    "offers_for_listing",
    "paginate",
]
