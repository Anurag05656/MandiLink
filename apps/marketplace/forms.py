"""Forms for marketplace input validation.

All numeric bounds live here so services receive clean, typed values.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.prices.models import Commodity

from .services import MAX_PRICE, MAX_QUANTITY_QTL, MIN_AMOUNT

INPUT_CLASS = (
    "mt-1 min-h-12 w-full rounded-xl border border-line bg-cream px-3 "
    "text-base text-ink"
)
SELECT_CLASS = "mt-1 min-h-12 w-full rounded-xl border border-line bg-cream px-3 text-base text-ink"
TEXTAREA_CLASS = (
    "mt-1 min-h-14 w-full rounded-xl border border-line bg-cream px-3 py-2 "
    "text-base text-ink"
)
FILTER_INPUT_CLASS = "mt-1 min-h-11 w-full rounded-xl border border-line bg-cream px-3 text-sm"


def _attrs(cls: str, **extra) -> dict[str, str]:
    return {"class": cls, **extra}


def _choices(values: Iterable, empty_label: str) -> list[tuple[str, str]]:
    choices = [("", empty_label)]
    for value in values:
        if isinstance(value, (tuple, list)) and len(value) == 2:
            choices.append((str(value[0]), str(value[1])))
        else:
            choices.append((str(value), str(value)))
    return choices


def _resolve_commodity(value: str) -> Commodity | None:
    text = (value or "").strip()[:255]
    if not text:
        return None
    return (
        Commodity.objects.filter(Q(slug__iexact=text) | Q(name__iexact=text))
        .order_by("name")
        .first()
    )


class ListingForm(forms.Form):
    """Create or edit a farmer listing."""

    commodity = forms.CharField(widget=forms.HiddenInput())
    commodity_query = forms.CharField(
        label=_("Commodity"),
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs=_attrs(
                INPUT_CLASS,
                autocomplete="off",
                placeholder=_("Start typing a crop, e.g. Onion"),
                **{
                    "aria-controls": "commodity-suggestions",
                    "aria-autocomplete": "list",
                    "hx-get": reverse_lazy("marketplace:commodity_suggestions"),
                    "hx-trigger": "input changed delay:250ms",
                    "hx-target": "#commodity-suggestions",
                    "hx-swap": "innerHTML",
                    "hx-include": "#id_commodity_query",
                },
            )
        ),
    )
    variety = forms.CharField(
        label=_("Variety"),
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs=_attrs(INPUT_CLASS, placeholder=_("Optional, e.g. Red Onion"))
        ),
    )
    quantity_qtl = forms.DecimalField(
        label=_("Quantity (quintals)"),
        max_digits=10,
        decimal_places=2,
        min_value=MIN_AMOUNT,
        max_value=MAX_QUANTITY_QTL,
        widget=forms.NumberInput(
            attrs=_attrs(INPUT_CLASS, step="0.01", min="0.01", max="10000", inputmode="decimal")
        ),
        error_messages={
            "required": _("Enter how much produce you are listing."),
            "invalid": _("Enter quantity as a number, for example 20."),
            "min_value": _("Quantity must be at least 0.01 quintal."),
            "max_value": _("Quantity cannot be more than 10,000 quintals."),
            "max_digits": _("Enter a smaller quantity."),
            "decimal_places": _("Use no more than two decimal places."),
        },
    )
    asking_price = forms.DecimalField(
        label=_("Asking price (₹/quintal)"),
        max_digits=10,
        decimal_places=2,
        min_value=MIN_AMOUNT,
        max_value=MAX_PRICE,
        widget=forms.NumberInput(
            attrs=_attrs(INPUT_CLASS, step="0.01", min="0.01", inputmode="decimal")
        ),
        error_messages={
            "required": _("Enter your asking price per quintal."),
            "invalid": _("Enter a price as a number, for example 2450."),
            "min_value": _("Asking price must be more than zero."),
            "max_value": _("Enter a smaller asking price."),
            "max_digits": _("Enter a smaller asking price."),
            "decimal_places": _("Use no more than two decimal places."),
        },
    )
    state = forms.ChoiceField(
        label=_("State"),
        widget=forms.Select(
            attrs=_attrs(
                SELECT_CLASS,
                **{
                    "hx-get": reverse_lazy("marketplace:districts"),
                    "hx-trigger": "change",
                    "hx-target": "#id_district",
                    "hx-swap": "innerHTML",
                    "hx-include": "#listing-form",
                },
            )
        ),
        error_messages={"required": _("Choose your state.")},
    )
    district = forms.ChoiceField(
        label=_("District"),
        widget=forms.Select(attrs=_attrs(SELECT_CLASS)),
        error_messages={"required": _("Choose your district.")},
    )
    available_from = forms.DateField(
        label=_("Available from"),
        widget=forms.DateInput(attrs=_attrs(INPUT_CLASS, type="date")),
        error_messages={"required": _("Choose when the produce is available.")},
    )
    notes = forms.CharField(
        label=_("Notes"),
        max_length=1000,
        required=False,
        widget=forms.Textarea(
            attrs=_attrs(TEXTAREA_CLASS, placeholder=_("Quality, packaging, minimum lot…"))
        ),
    )

    def __init__(
        self,
        *args,
        states: Iterable[str] = (),
        districts: Iterable[str] = (),
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.fields["state"].choices = _choices(states, _("Select state"))
        self.fields["district"].choices = _choices(districts, _("Select district"))
        self.fields["available_from"].widget.attrs["max"] = (
            timezone.localdate() + timedelta(days=365)
        ).isoformat()
        if not self.is_bound:
            self.initial.setdefault("available_from", timezone.localdate())

    def clean_commodity(self) -> str:
        text = (self.cleaned_data.get("commodity") or "").strip()
        commodity = _resolve_commodity(text)
        if commodity is None:
            raise ValidationError(_("Choose a commodity from the suggestions."))
        self.commodity_obj = commodity
        return commodity.slug

    def clean_state(self) -> str:
        return (self.cleaned_data.get("state") or "").strip()

    def clean_district(self) -> str:
        return (self.cleaned_data.get("district") or "").strip()

    def clean_available_from(self) -> date:
        value = self.cleaned_data["available_from"]
        if value > timezone.localdate() + timedelta(days=365):
            raise ValidationError(_("Availability cannot be more than a year from today."))
        return value


class ListingFilterForm(forms.Form):
    """Public marketplace filters, driven by HTMX."""

    commodity = forms.ChoiceField(label=_("Commodity"), required=False)
    state = forms.ChoiceField(label=_("State"), required=False)
    district = forms.ChoiceField(label=_("District"), required=False)
    min_price = forms.DecimalField(
        label=_("Min ₹/qtl"), required=False, max_digits=10, decimal_places=2, min_value=0
    )
    max_price = forms.DecimalField(
        label=_("Max ₹/qtl"), required=False, max_digits=10, decimal_places=2, min_value=0
    )
    min_quantity = forms.DecimalField(
        label=_("Min quintals"), required=False, max_digits=10, decimal_places=2, min_value=0
    )
    max_quantity = forms.DecimalField(
        label=_("Max quintals"), required=False, max_digits=10, decimal_places=2, min_value=0
    )

    def __init__(
        self,
        *args,
        commodities: Iterable[str] = (),
        states: Iterable[str] = (),
        districts: Iterable[str] = (),
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.fields["commodity"].choices = _choices(commodities, _("All commodities"))
        self.fields["state"].choices = _choices(states, _("All states"))
        self.fields["district"].choices = _choices(districts, _("All districts"))
        for name in ("min_price", "max_price", "min_quantity", "max_quantity"):
            self.fields[name].widget.attrs.update(
                {
                    "class": FILTER_INPUT_CLASS,
                    "step": "0.01",
                    "min": "0",
                    "inputmode": "decimal",
                }
            )
        for name in ("commodity", "state", "district"):
            self.fields[name].widget.attrs.update(
                {"class": FILTER_INPUT_CLASS}
            )
        self.fields["state"].widget.attrs.update(
            {
                "hx-get": reverse_lazy("marketplace:districts"),
                "hx-trigger": "change",
                "hx-target": "#id_district",
                "hx-swap": "innerHTML",
                "hx-include": "#filters",
                "hx-vals": '{"source": "filter"}',
            }
        )

    def clean(self) -> dict:
        cleaned = super().clean()
        for lower, upper, label in (
            ("min_price", "max_price", "price"),
            ("min_quantity", "max_quantity", "quantity"),
        ):
            low, high = cleaned.get(lower), cleaned.get(upper)
            if low is not None and high is not None and low > high:
                self.add_error(
                    upper,
                    _("Maximum %(label)s must be at least the minimum.")
                    % {"label": label},
                )
        return cleaned


class InquiryForm(forms.Form):
    """Buyer offer form; ``max_quantity`` is the listing's remaining stock."""

    offered_price = forms.DecimalField(
        label=_("Your offer (₹/quintal)"),
        max_digits=10,
        decimal_places=2,
        min_value=MIN_AMOUNT,
        max_value=MAX_PRICE,
        widget=forms.NumberInput(
            attrs=_attrs(INPUT_CLASS, step="0.01", min="0.01", inputmode="decimal")
        ),
        error_messages={
            "required": _("Enter your offered price per quintal."),
            "invalid": _("Enter a price as a number, for example 2400."),
            "min_value": _("Offer price must be more than zero."),
            "max_value": _("Enter a smaller offer price."),
            "max_digits": _("Enter a smaller offer price."),
            "decimal_places": _("Use no more than two decimal places."),
        },
    )
    quantity_qtl = forms.DecimalField(
        label=_("Quantity (quintals)"),
        max_digits=10,
        decimal_places=2,
        min_value=MIN_AMOUNT,
        widget=forms.NumberInput(
            attrs=_attrs(INPUT_CLASS, step="0.01", min="0.01", inputmode="decimal")
        ),
        error_messages={
            "required": _("Enter how much you want to buy."),
            "invalid": _("Enter quantity as a number, for example 20."),
            "min_value": _("Quantity must be at least 0.01 quintal."),
            "max_digits": _("Enter a smaller quantity."),
            "decimal_places": _("Use no more than two decimal places."),
        },
    )
    message = forms.CharField(
        label=_("Message to the farmer"),
        max_length=1000,
        required=False,
        widget=forms.Textarea(
            attrs=_attrs(TEXTAREA_CLASS, placeholder=_("Optional delivery or quality details"))
        ),
    )

    def __init__(self, *args, max_quantity: Decimal | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.max_quantity = (
            Decimal(str(max_quantity)) if max_quantity is not None else MAX_QUANTITY_QTL
        )
        self.fields["quantity_qtl"].widget.attrs["max"] = str(self.max_quantity)
        self.fields["quantity_qtl"].help_text = (
            _("Up to %(quantity)s quintals available.") % {"quantity": self.max_quantity}
        )

    def clean_quantity_qtl(self) -> Decimal:
        value = self.cleaned_data["quantity_qtl"]
        if value > self.max_quantity:
            raise ValidationError(
                _("Only %(quantity)s quintals are available.")
                % {"quantity": self.max_quantity}
            )
        return value


__all__ = ["InquiryForm", "ListingFilterForm", "ListingForm"]
