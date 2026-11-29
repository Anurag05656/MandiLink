"""Business logic for price alerts and in-app notifications.

Alert evaluation is intentionally a plain function: it reads visible price
records, writes one notification per triggered alert, sends an email, and
records the trigger time so a rule cannot fire twice in 24 hours.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Avg, Max
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.prices.selectors import records

from .models import AlertCondition, Notification, PriceAlert

MAX_ACTIVE_ALERTS = 10
RETRIGGER_WINDOW = timedelta(hours=24)
MIN_THRESHOLD = Decimal("0.01")
MAX_THRESHOLD = Decimal("1000000")
CENT = Decimal("0.01")


def _money(value: Any) -> Decimal:
    try:
        return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError(
            {"threshold": _("Enter a valid price in rupees per quintal.")}
        ) from exc


@transaction.atomic
def notify(*, user, message: str, url: str = "") -> Notification:
    """Create one in-app notification for ``user``."""
    return Notification.objects.create(
        user=user,
        message=(message or "").strip()[:500],
        url=(url or "").strip()[:500],
    )


def _active_count(user) -> int:
    return PriceAlert.objects.filter(user=user, is_active=True).count()


def _scope_label(alert: PriceAlert) -> str:
    if alert.market_id:
        return alert.market.name
    return alert.state.strip() or _("All India")


def _alert_url(alert: PriceAlert) -> str:
    url = reverse("explorer:detail", args=[alert.commodity.slug])
    if alert.state.strip():
        return f"{url}?{urlencode({'state': alert.state.strip()})}"
    return url


@transaction.atomic
def create_alert(
    *,
    user,
    commodity,
    state: str = "",
    market=None,
    condition: str,
    threshold: Any,
) -> PriceAlert:
    """Create an active alert after validating bounds, scope and the user limit."""
    state = (state or "").strip()[:100]
    if market is not None:
        market_state = (market.state or "").strip()
        if state and market_state.casefold() != state.casefold():
            raise ValidationError({"market": _("Choose a market in the selected state.")})
        if not state:
            state = market_state

    if condition not in AlertCondition.values:
        raise ValidationError({"condition": _("Choose above or below.")})

    amount = _money(threshold)
    if amount <= 0:
        raise ValidationError({"threshold": _("Threshold must be more than zero.")})
    if amount > MAX_THRESHOLD:
        raise ValidationError({"threshold": _("Enter a smaller threshold.")})
    if _active_count(user) >= MAX_ACTIVE_ALERTS:
        raise ValidationError(
            _("You can have at most %(max)s active alerts. Turn one off first.")
            % {"max": MAX_ACTIVE_ALERTS}
        )

    return PriceAlert.objects.create(
        user=user,
        commodity=commodity,
        state=state,
        market=market,
        condition=condition,
        threshold=amount,
        is_active=True,
    )


@transaction.atomic
def toggle_alert(alert: PriceAlert, *, actor=None) -> PriceAlert:
    """Turn one owned alert on or off, respecting the active-alert cap."""
    if actor is not None and alert.user_id != actor.pk:
        raise ValidationError("You cannot change another user's alert.")
    if not alert.is_active and _active_count(alert.user) >= MAX_ACTIVE_ALERTS:
        raise ValidationError(
            _("You can have at most %(max)s active alerts. Turn one off first.")
            % {"max": MAX_ACTIVE_ALERTS}
        )
    alert.is_active = not alert.is_active
    alert.save(update_fields=["is_active"])
    return alert


@transaction.atomic
def delete_alert(alert: PriceAlert, *, actor=None) -> None:
    """Delete one owned alert."""
    if actor is not None and alert.user_id != actor.pk:
        raise ValidationError("You cannot delete another user's alert.")
    alert.delete()


@transaction.atomic
def mark_all_notifications_read(user) -> int:
    """Mark every unread notification for ``user`` as read."""
    return user.notifications.filter(is_read=False).update(is_read=True)


def latest_modal_price(alert: PriceAlert) -> tuple[Decimal | None, Any]:
    """Latest modal price and its arrival date for an alert's scope.

    Precedence is market-specific, then state average, then all-India average.
    Only visible price rows are considered, so demo data never fires a real
    alert in production.
    """
    queryset = records().filter(
        commodity_id=alert.commodity_id, modal_price__isnull=False
    )
    if alert.market_id:
        queryset = queryset.filter(market_id=alert.market_id)
    elif (alert.state or "").strip():
        queryset = queryset.filter(market__state__iexact=alert.state.strip())

    latest_date = queryset.aggregate(latest=Max("arrival_date"))["latest"]
    if latest_date is None:
        return None, None
    average = queryset.filter(arrival_date=latest_date).aggregate(avg=Avg("modal_price"))["avg"]
    if average is None:
        return None, None
    return _money(average), latest_date


def _is_triggered(condition: str, price: Decimal, threshold: Decimal) -> bool:
    if condition == AlertCondition.ABOVE:
        return price > threshold
    if condition == AlertCondition.BELOW:
        return price < threshold
    return False


def _alert_message(alert: PriceAlert, price: Decimal, latest_date: Any) -> str:
    direction = _("rose above") if alert.condition == AlertCondition.ABOVE else _("fell below")
    date_label = latest_date.strftime("%d %b %Y") if latest_date else _("the latest date")
    return (
        _("%(commodity)s %(direction)s ₹%(threshold)s/qtl in %(scope)s: "
          "latest modal ₹%(price)s/qtl on %(date)s.")
        % {
            "commodity": alert.commodity.name,
            "direction": direction,
            "threshold": alert.threshold,
            "scope": _scope_label(alert),
            "price": price,
            "date": date_label,
        }
    )[:500]


@transaction.atomic
def _fire_alert(alert: PriceAlert, price: Decimal, latest_date: Any, *, now) -> None:
    message = _alert_message(alert, price, latest_date)
    url = _alert_url(alert)
    notify(user=alert.user, message=message, url=url)
    send_mail(
        subject=_("MandiLink price alert: %(commodity)s")
            % {"commodity": alert.commodity.name},
        message=_("%(message)s\n\nManage your alerts: %(url)s")
            % {"message": message, "url": reverse("alerts:manage")},
        from_email=None,
        recipient_list=[alert.user.email],
        fail_silently=True,
    )
    PriceAlert.objects.filter(pk=alert.pk).update(last_triggered_at=now)


def evaluate_alerts(*, now=None) -> int:
    """Fire every due active alert once and return the number triggered."""
    now = now or timezone.now()
    cutoff = now - RETRIGGER_WINDOW
    due = (
        PriceAlert.objects.filter(is_active=True)
        .exclude(last_triggered_at__gt=cutoff)
        .select_related("commodity", "market", "user")
        .order_by("pk")
    )

    fired = 0
    for alert in due:
        price, latest_date = latest_modal_price(alert)
        if price is None or not _is_triggered(alert.condition, price, alert.threshold):
            continue
        _fire_alert(alert, price, latest_date, now=now)
        fired += 1
    return fired


__all__ = [
    "MAX_ACTIVE_ALERTS",
    "MAX_THRESHOLD",
    "MIN_THRESHOLD",
    "RETRIGGER_WINDOW",
    "create_alert",
    "delete_alert",
    "evaluate_alerts",
    "latest_modal_price",
    "mark_all_notifications_read",
    "notify",
    "toggle_alert",
]
