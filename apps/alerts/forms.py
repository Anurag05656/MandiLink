"""Forms for creating price alerts with bounded numeric input."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _

from apps.prices.models import Commodity, Market

from .models import AlertCondition, PriceAlert
from .services import MAX_ACTIVE_ALERTS, MAX_THRESHOLD, MIN_THRESHOLD

INPUT_CLASS = (
    "mt-1 min-h-12 w-full rounded-xl border border-line bg-cream px-3 "
    "text-base text-ink"
)
SELECT_CLASS = "mt-1 min-h-12 w-full rounded-xl border border-line bg-cream px-3 text-base text-ink"


def _choices(values: Iterable[str], empty_label: str) -> list[tuple[str, str]]:
    return [("", empty_label), *[(str(value), str(value)) for value in values]]


class PriceAlertForm(forms.Form):
    """Create an alert. State and market are optional filters."""

    commodity = forms.ModelChoiceField(
        queryset=Commodity.objects.all(),
        label=_("Commodity"),
        widget=forms.Select(attrs={"class": SELECT_CLASS}),
    )
    state = forms.ChoiceField(
        label=_("State"),
        required=False,
        widget=forms.Select(
            attrs={
                "class": SELECT_CLASS,
                "hx-get": reverse_lazy("alerts:market_options"),
                "hx-trigger": "change",
                "hx-include": "#id_commodity, #id_state",
                "hx-target": "#id_market",
                "hx-swap": "innerHTML",
            }
        ),
    )
    market = forms.ModelChoiceField(
        queryset=Market.objects.none(),
        label=_("Market"),
        required=False,
        widget=forms.Select(attrs={"class": SELECT_CLASS}),
    )
    condition = forms.ChoiceField(
        label=_("Notify me when the price is"),
        choices=AlertCondition.choices,
        widget=forms.Select(attrs={"class": SELECT_CLASS}),
    )
    threshold = forms.DecimalField(
        label=_("Threshold (₹/quintal)"),
        max_digits=10,
        decimal_places=2,
        min_value=MIN_THRESHOLD,
        max_value=MAX_THRESHOLD,
        widget=forms.NumberInput(
            attrs={
                "class": INPUT_CLASS,
                "step": "0.01",
                "min": str(MIN_THRESHOLD),
                "max": str(MAX_THRESHOLD),
                "inputmode": "decimal",
                "placeholder": "e.g. 2500.00",
            }
        ),
        error_messages={
            "required": _("Enter a threshold price."),
            "invalid": _("Enter the threshold as a number, for example 2500."),
            "min_value": _("Threshold must be more than zero."),
            "max_value": _("Enter a smaller threshold."),
            "max_digits": _("Enter a smaller threshold."),
            "decimal_places": _("Use no more than two decimal places."),
        },
    )

    def __init__(
        self,
        *args,
        user=None,
        states: Iterable[str] = (),
        markets=None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["state"].choices = _choices(states, _("All India (no state filter)"))
        self.fields["market"].queryset = markets or self.fields["market"].queryset.none()
        self.fields["market"].empty_label = _("Any market in this state")
        self.fields["threshold"].min_value = Decimal(MIN_THRESHOLD)
        self.fields["threshold"].max_value = Decimal(MAX_THRESHOLD)

    def clean(self):
        cleaned = super().clean()
        state = (cleaned.get("state") or "").strip()
        market = cleaned.get("market")
        if market is not None:
            market_state = (market.state or "").strip()
            if state and market_state.casefold() != state.casefold():
                self.add_error("market", "Choose a market in the selected state.")
            if not state:
                cleaned["state"] = market_state
        if self.user is not None and self.user.is_authenticated:
            active = PriceAlert.objects.filter(user=self.user, is_active=True).count()
            if active >= MAX_ACTIVE_ALERTS:
                raise ValidationError(
                    _("You can have at most %(max)s active alerts. Turn one off first.")
                    % {"max": MAX_ACTIVE_ALERTS}
                )
        return cleaned
