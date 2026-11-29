"""Thin, login-required views for alerts and notifications."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import EmptyPage, Paginator
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET, require_POST

from apps.prices.models import Commodity
from apps.prices.selectors import distinct_states

from . import selectors, services
from .forms import PriceAlertForm
from .models import PriceAlert

PAGE_SIZE = 25


def _with_current(values: Iterable[Any], selected: str) -> list[Any]:
    items = list(values)
    if selected and not any(str(item).casefold() == selected.casefold() for item in items):
        items.append(selected)
    return items


def _commodity_id(value: Any) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    commodity = Commodity.objects.filter(slug__iexact=text[:255]).first()
    return commodity.pk if commodity else None


def _choice_params(request: HttpRequest, form=None, initial=None) -> dict[str, Any]:
    if form is not None and form.is_bound:
        return form.data
    if initial is not None:
        return initial
    return request.POST if request.method == "POST" else request.GET


def _form_choices(request: HttpRequest, form=None, initial=None):
    params = _choice_params(request, form, initial)
    state = (params.get("state") or "").strip()[:100]
    states = _with_current(distinct_states(), state)
    markets = selectors.markets_for(state, _commodity_id(params.get("commodity")))
    return states, markets


def _initial_from_query(request: HttpRequest) -> dict[str, Any]:
    initial: dict[str, Any] = {}
    slug = (request.GET.get("commodity") or "").strip()
    if slug:
        commodity = Commodity.objects.filter(slug__iexact=slug[:255]).first()
        if commodity:
            initial["commodity"] = commodity.pk
    state = (request.GET.get("state") or "").strip()[:100]
    if state:
        initial["state"] = state
    market = (request.GET.get("market") or "").strip()
    if market.isdigit():
        initial["market"] = int(market)
    return initial


def _add_errors(form: PriceAlertForm, exc: ValidationError) -> None:
    if hasattr(exc, "message_dict"):
        for field, errors in exc.message_dict.items():
            for error in errors:
                if field in form.fields:
                    form.add_error(field, error)
                else:
                    form.add_error(None, error)
    else:
        for error in exc.messages:
            form.add_error(None, error)


def _page_number(value: Any) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return 1


def _safe_next(request: HttpRequest, default: str) -> str:
    target = (request.POST.get("next") or "").strip()
    if target.startswith("/") and not target.startswith("//"):
        return target
    return reverse(default)


@login_required
def manage(request: HttpRequest) -> HttpResponse:
    """List the user's alerts and create new ones from the same page."""
    if request.method == "POST":
        states, markets = _form_choices(request)
        form = PriceAlertForm(
            request.POST, user=request.user, states=states, markets=markets
        )
        if form.is_valid():
            cleaned = form.cleaned_data
            try:
                services.create_alert(
                    user=request.user,
                    commodity=cleaned["commodity"],
                    state=cleaned["state"],
                    market=cleaned["market"],
                    condition=cleaned["condition"],
                    threshold=cleaned["threshold"],
                )
            except ValidationError as exc:
                _add_errors(form, exc)
            else:
                messages.success(request, _("Price alert created."))
                return redirect("alerts:manage")
    else:
        initial = _initial_from_query(request)
        states, markets = _form_choices(request, initial=initial)
        form = PriceAlertForm(
            initial=initial, user=request.user, states=states, markets=markets
        )

    active_count = selectors.active_alert_count(request.user)
    context = {
        "alerts": selectors.alerts_for(request.user),
        "form": form,
        "active_count": active_count,
        "alert_limit": services.MAX_ACTIVE_ALERTS,
        "can_create": active_count < services.MAX_ACTIVE_ALERTS,
    }
    return render(request, "alerts/manage.html", context)


@login_required
@require_POST
def toggle_alert(request: HttpRequest, alert_id: int) -> HttpResponse:
    alert = get_object_or_404(PriceAlert, pk=alert_id, user=request.user)
    try:
        services.toggle_alert(alert, actor=request.user)
    except ValidationError as exc:
        messages.error(request, exc.messages[0] if exc.messages else "Could not update alert.")
    else:
        state = _("on") if alert.is_active else _("off")
        messages.success(request, _("Alert turned %(state)s.") % {"state": state})
    return redirect("alerts:manage")


@login_required
@require_POST
def delete_alert(request: HttpRequest, alert_id: int) -> HttpResponse:
    alert = get_object_or_404(PriceAlert, pk=alert_id, user=request.user)
    services.delete_alert(alert, actor=request.user)
    messages.success(request, _("Alert deleted."))
    return redirect("alerts:manage")


@login_required
@require_GET
def bell(request: HttpRequest) -> HttpResponse:
    """HTMX fragment for the navbar bell, polled every 60 seconds."""
    bell_id = (request.GET.get("bell_id") or "notification-bell").strip()[:50]
    next_path = (request.GET.get("next") or "").strip()
    if not (next_path.startswith("/") and not next_path.startswith("//")):
        next_path = reverse("alerts:notifications")
    unread_count, notifications = selectors.notification_summary(request.user)
    return render(
        request,
        "alerts/_bell_content.html",
        {
            "bell_id": bell_id,
            "bell_next": next_path,
            "bell_unread_count": unread_count,
            "bell_notifications": notifications,
        },
    )


@login_required
@require_GET
def market_options(request: HttpRequest) -> HttpResponse:
    """HTMX fragment refreshing the market select after a state change."""
    state = (request.GET.get("state") or "").strip()[:100]
    selected = (request.GET.get("market") or "").strip()
    markets = selectors.markets_for(state, _commodity_id(request.GET.get("commodity")))
    return render(
        request,
        "alerts/_market_options.html",
        {"markets": markets, "selected": selected, "state": state},
    )


@login_required
def notifications(request: HttpRequest) -> HttpResponse:
    """Full notification history for the signed-in user."""
    paginator = Paginator(selectors.notifications_for(request.user), PAGE_SIZE)
    try:
        page_obj = paginator.page(_page_number(request.GET.get("page")))
    except EmptyPage:
        page_obj = paginator.page(paginator.num_pages)
    return render(
        request,
        "alerts/notifications.html",
        {
            "page_obj": page_obj,
            "unread_count": request.user.notifications.filter(is_read=False).count(),
        },
    )


@login_required
@require_POST
def mark_all_read(request: HttpRequest) -> HttpResponse:
    count = services.mark_all_notifications_read(request.user)
    if count:
        label = _("notification") if count == 1 else _("notifications")
        messages.success(
            request,
            _("Marked %(count)s %(label)s as read.")
            % {"count": count, "label": label},
        )
    else:
        messages.info(request, _("All notifications are already read."))
    return redirect(_safe_next(request, "alerts:notifications"))
