"""Validation for the public Best Market Finder form.

The form owns all user-input bounds; the view stays thin and the service layer
receives only clean, typed values.
"""

from __future__ import annotations

from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.prices.models import Commodity

MAX_QUANTITY_QTL = Decimal("10000")
MAX_TRANSPORT_PER_QTL = Decimal("100000")
MAX_RATE_PER_QTL_KM = Decimal("50")


class CompareForm(forms.Form):
    """Inputs for /compare/, with farmer-friendly validation messages."""

    commodity = forms.CharField(
        label=_("Commodity"),
        max_length=255,
        widget=forms.HiddenInput(),
        error_messages={
            "required": _("Choose a commodity from the suggestions."),
            "max_length": "That commodity selection is too long. Choose one from the list.",
        },
    )
    commodity_query = forms.CharField(
        label=_("Commodity"),
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "off",
                "placeholder": "Start typing a crop, e.g. Onion",
                "aria-controls": "compare-suggestions",
                "aria-autocomplete": "list",
            }
        ),
    )
    state = forms.CharField(
        label=_("State"),
        max_length=100,
        required=False,
        widget=forms.Select(),
    )
    district = forms.CharField(
        label=_("My district"),
        max_length=100,
        required=False,
        widget=forms.Select(),
    )
    quantity_qtl = forms.DecimalField(
        label=_("Quantity (quintals)"),
        min_value=Decimal("0.1"),
        max_value=MAX_QUANTITY_QTL,
        max_digits=7,
        decimal_places=2,
        widget=forms.NumberInput(attrs={"step": "0.1", "min": "0.1", "max": "10000"}),
        error_messages={
            "required": _("Enter how much produce you want to sell."),
            "invalid": _("Enter quantity as a number, for example 5 or 2.5."),
            "min_value": _("Quantity must be at least 0.1 quintal."),
            "max_value": _("Quantity cannot be more than 10,000 quintals."),
            "max_digits": _("Enter a smaller quantity."),
            "decimal_places": _("Use no more than two decimal places."),
        },
    )
    rate_per_qtl_km = forms.DecimalField(
        label=_("Transport rate (₹/quintal/km)"),
        min_value=Decimal("0"),
        max_value=MAX_RATE_PER_QTL_KM,
        max_digits=5,
        decimal_places=2,
        required=False,
        widget=forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
        error_messages={
            "invalid": _("Enter a transport rate as a number, for example 2."),
            "min_value": _("Transport rate cannot be negative."),
            "max_value": _("Enter a smaller transport rate."),
            "max_digits": _("Enter a smaller transport rate."),
            "decimal_places": _("Use no more than two decimal places."),
        },
    )
    transport_cost_per_qtl = forms.DecimalField(
        label=_("Extra transport (₹/quintal)"),
        min_value=Decimal("0"),
        max_value=MAX_TRANSPORT_PER_QTL,
        max_digits=9,
        decimal_places=2,
        required=False,
        widget=forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
        error_messages={
            "invalid": _("Enter transport cost as a number, for example 50."),
            "min_value": _("Transport cost cannot be negative."),
            "max_value": _("Enter a smaller transport cost."),
            "max_digits": _("Enter a smaller transport cost."),
            "decimal_places": _("Use no more than two decimal places."),
        },
    )

    def clean_commodity(self):
        """Resolve the hidden slug to a real commodity without creating one."""
        slug = (self.cleaned_data.get("commodity") or "").strip()
        if not slug:
            raise ValidationError(_("Choose a commodity from the suggestions."))
        commodity = (
            Commodity.objects.filter(Q(slug__iexact=slug) | Q(name__iexact=slug))
            .order_by("name")
            .first()
        )
        if commodity is None:
            raise ValidationError(_("Choose a commodity from the suggestions."))
        self.commodity_obj = commodity
        return commodity.slug

    def clean_state(self):
        return (self.cleaned_data.get("state") or "").strip()

    def clean_district(self):
        return (self.cleaned_data.get("district") or "").strip()

    def clean_rate_per_qtl_km(self):
        value = self.cleaned_data.get("rate_per_qtl_km")
        return Decimal("0") if value is None else value

    def clean_transport_cost_per_qtl(self):
        value = self.cleaned_data.get("transport_cost_per_qtl")
        return Decimal("0") if value is None else value


__all__ = ["CompareForm"]
