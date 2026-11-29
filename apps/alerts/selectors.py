"""Read-only query helpers for alert pages."""

from __future__ import annotations

from apps.prices.models import Market

from .models import Notification, PriceAlert


def alerts_for(user):
    """All of a user's alerts, newest and active ones first."""
    return (
        PriceAlert.objects.filter(user=user)
        .select_related("commodity", "market")
        .order_by("-is_active", "commodity__name", "pk")
    )


def active_alert_count(user) -> int:
    return PriceAlert.objects.filter(user=user, is_active=True).count()


def notification_summary(user) -> tuple[int, list[Notification]]:
    """Unread count and the five newest notifications for the navbar bell."""
    queryset = user.notifications.all()
    return queryset.filter(is_read=False).count(), list(queryset[:5])


def notifications_for(user):
    return user.notifications.all()


def markets_for(state: str, commodity_id: int | None = None):
    """Markets offered in the alert form for a chosen state and commodity."""
    queryset = Market.objects.all()
    if state.strip():
        queryset = queryset.filter(state__iexact=state.strip())
    if commodity_id:
        queryset = queryset.filter(price_records__commodity_id=commodity_id).distinct()
    return queryset.order_by("state", "district", "name")


__all__ = [
    "active_alert_count",
    "alerts_for",
    "markets_for",
    "notification_summary",
    "notifications_for",
]
