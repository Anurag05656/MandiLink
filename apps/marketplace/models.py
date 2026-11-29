"""Marketplace models: farmer listings and buyer inquiries/offers.

Prices and quantities are stored in ₹ per quintal and quintals respectively.
Contact details are deliberately not stored here: they come from each user's
:class:`~apps.accounts.models.Profile` and are only revealed by a service helper
once an inquiry has been accepted.
"""

from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q, Sum
from django.utils.translation import gettext_lazy as _

from apps.prices.models import Commodity

MIN_AMOUNT = Decimal("0.01")


class ListingStatus(models.TextChoices):
    """Lifecycle of a farmer's listing."""

    OPEN = "open", _("Open")
    RESERVED = "reserved", _("Reserved")
    SOLD = "sold", _("Sold")
    EXPIRED = "expired", _("Expired")


class InquiryStatus(models.TextChoices):
    """Lifecycle of a buyer's offer."""

    PENDING = "pending", _("Pending")
    ACCEPTED = "accepted", _("Accepted")
    REJECTED = "rejected", _("Rejected")
    WITHDRAWN = "withdrawn", _("Withdrawn")


class Listing(models.Model):
    """Produce a farmer offers to buyers."""

    farmer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="listings",
        verbose_name=_("Farmer"),
    )
    commodity = models.ForeignKey(
        Commodity,
        on_delete=models.PROTECT,
        related_name="listings",
        verbose_name=_("Commodity"),
    )
    variety = models.CharField(
        max_length=100, blank=True, default="", verbose_name=_("Variety")
    )
    quantity_qtl = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(MIN_AMOUNT)],
        verbose_name=_("Quantity (quintals)"),
    )
    asking_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(MIN_AMOUNT)],
        verbose_name=_("Asking price (₹/quintal)"),
    )
    state = models.CharField(max_length=100, verbose_name=_("State"))
    district = models.CharField(max_length=100, verbose_name=_("District"))
    available_from = models.DateField(verbose_name=_("Available from"))
    notes = models.TextField(
        max_length=1000, blank=True, default="", verbose_name=_("Notes")
    )
    status = models.CharField(
        max_length=10,
        choices=ListingStatus.choices,
        default=ListingStatus.OPEN,
        verbose_name=_("Status"),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [
            models.Index(
                fields=["status", "-created_at", "-id"],
                name="mkt_listing_status_created_idx",
            ),
            models.Index(
                fields=["status", "commodity", "-created_at", "-id"],
                name="mkt_listing_commodity_idx",
            ),
            models.Index(
                fields=["state", "district", "status", "-created_at", "-id"],
                name="mkt_listing_state_district_idx",
            ),
        ]
        verbose_name=_("listing")
        verbose_name_plural = "listings"

    def __str__(self) -> str:
        return f"{self.commodity.name} · {self.quantity_qtl} qtl · {self.get_status_display()}"

    @property
    def reserved_quantity_qtl(self) -> Decimal:
        """Quantity covered by accepted offers."""
        total = (
            self.inquiries.filter(status=InquiryStatus.ACCEPTED).aggregate(
                total=Sum("quantity_qtl")
            )["total"]
            or Decimal("0")
        )
        return Decimal(str(total))

    @property
    def available_qtl(self) -> Decimal:
        """Quantity still open to new offers."""
        if self.status in {ListingStatus.SOLD, ListingStatus.EXPIRED}:
            return Decimal("0")
        available = self.quantity_qtl - self.reserved_quantity_qtl
        return max(Decimal("0"), available)


class Inquiry(models.Model):
    """A buyer's offer on a listing. Phone numbers are revealed only if accepted."""

    listing = models.ForeignKey(
        Listing,
        on_delete=models.CASCADE,
        related_name="inquiries",
        verbose_name=_("Listing"),
    )
    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="inquiries",
        verbose_name=_("Buyer"),
    )
    offered_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(MIN_AMOUNT)],
        verbose_name=_("Offered price (₹/quintal)"),
    )
    quantity_qtl = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(MIN_AMOUNT)],
        verbose_name=_("Quantity (quintals)"),
    )
    message = models.TextField(
        max_length=1000, blank=True, default="", verbose_name=_("Message")
    )
    status = models.CharField(
        max_length=10,
        choices=InquiryStatus.choices,
        default=InquiryStatus.PENDING,
        db_index=True,
        verbose_name=_("Status"),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["listing", "buyer"],
                condition=Q(status=InquiryStatus.PENDING),
                name="mkt_one_pending_offer_per_buyer",
            )
        ]
        indexes = [
            models.Index(
                fields=["listing", "status"], name="mkt_inq_listing_status_idx"
            )
        ]
        verbose_name=_("inquiry")
        verbose_name_plural = "inquiries"

    def __str__(self) -> str:
        return (
            f"₹{self.offered_price}/qtl for {self.quantity_qtl} qtl "
            f"({self.get_status_display()})"
        )


__all__ = ["Inquiry", "InquiryStatus", "Listing", "ListingStatus"]
