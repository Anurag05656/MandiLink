"""Business logic for listings and offers.

Views parse input and call these functions; ownership and role rules are
enforced here as well as by the view guards. Accepting an offer intentionally
leaves all other pending offers untouched — the farmer alone decides.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import Role
from apps.accounts.services import has_role
from apps.alerts.services import notify
from apps.prices.models import Commodity
from apps.prices.selectors import commodity_snapshot

from .models import Inquiry, InquiryStatus, Listing, ListingStatus

MAX_QUANTITY_QTL = Decimal("10000")
MAX_PRICE = Decimal("1000000")
MIN_AMOUNT = Decimal("0.01")
MAX_NOTE_LENGTH = 1000
DEVIATION_WARNING_PCT = Decimal("25")


def _text(value: Any) -> str:
    if value is None:
        return ""
    return value.strip() if isinstance(value, str) else str(value).strip()


def _money(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError(_("Enter a valid amount.")) from exc


def _resolve_commodity(value: Any) -> Commodity:
    if isinstance(value, Commodity):
        return value
    text = _text(value)[:255]
    if not text:
        raise ValidationError({"commodity": _("Choose a commodity from the suggestions.")})
    commodity = (
        Commodity.objects.filter(Q(slug__iexact=text) | Q(name__iexact=text))
        .order_by("name")
        .first()
    )
    if commodity is None:
        raise ValidationError({"commodity": _("Choose a commodity from the suggestions.")})
    return commodity


def _validate_amounts(*, quantity_qtl: Any, asking_price: Any) -> tuple[Decimal, Decimal]:
    errors: dict[str, str] = {}
    try:
        quantity = _money(quantity_qtl)
    except ValidationError:
        quantity = MIN_AMOUNT
        errors["quantity_qtl"] = _("Enter quantity as a number, for example 20.")
    try:
        price = _money(asking_price)
    except ValidationError:
        price = MIN_AMOUNT
        errors["asking_price"] = _("Enter a price as a number, for example 2450.")
    if quantity < MIN_AMOUNT:
        errors["quantity_qtl"] = _("Quantity must be at least 0.01 quintal.")
    elif quantity > MAX_QUANTITY_QTL:
        errors["quantity_qtl"] = _("Quantity cannot be more than 10,000 quintals.")
    if price < MIN_AMOUNT:
        errors["asking_price"] = _("Asking price must be more than zero.")
    elif price > MAX_PRICE:
        errors["asking_price"] = _("Enter a smaller asking price.")
    if errors:
        raise ValidationError(errors)
    return quantity, price


def _validate_available_from(value: Any) -> date:
    if not isinstance(value, date):
        raise ValidationError({"available_from": _("Choose a valid availability date.")})
    if value > timezone.localdate() + timedelta(days=365):
        raise ValidationError(
            {"available_from": _("Availability cannot be more than a year from today.")}
        )
    return value


def _assert_farmer(actor) -> None:
    if not has_role(actor, Role.FARMER):
        raise ValidationError({"farmer": _("Only farmer accounts can manage listings.")})


def _assert_buyer(actor) -> None:
    if not has_role(actor, Role.BUYER):
        raise ValidationError({"buyer": _("Only buyer accounts can send offers.")})


def _assert_owner(listing: Listing, actor) -> None:
    _assert_farmer(actor)
    if listing.farmer_id != actor.pk:
        raise ValidationError({"listing": _("You can only manage your own listings.")})


def reference_price(commodity: Any, state: str | None = None) -> dict[str, Any]:
    """Latest recorded average modal price for a commodity in a state.

    No price is invented: if the stored Agmarknet data has no row for this
    commodity/state pair, ``price`` is ``None`` and the UI says so.
    """
    snapshot = commodity_snapshot(commodity, _text(state) or None)
    return {
        "state": _text(state),
        "price": snapshot["avg_modal"],
        "latest_date": snapshot["latest_date"],
        "market_count": snapshot["market_count"],
        "has_demo": snapshot["has_demo"],
    }


def compare_price(asking_price: Any, reference: Any) -> dict[str, Any] | None:
    """Compare a rupee value with a reference and flag >25% deviation."""
    try:
        price = Decimal(str(asking_price))
        benchmark = Decimal(str(reference))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if benchmark <= 0:
        return None

    signed = ((price - benchmark) / benchmark * 100).quantize(
        Decimal("0.1"), rounding=ROUND_HALF_UP
    )
    absolute = abs(signed)
    warning = absolute > DEVIATION_WARNING_PCT
    if signed > 0:
        direction = _("above")
    elif signed < 0:
        direction = _("below")
    else:
        direction = _("near")

    if warning:
        message = (
            _("This is %(percent)s%% %(direction)s today's reference price. "
              "Please double-check your price before listing.")
            % {"percent": absolute, "direction": direction}
        )
    elif direction == "near":
        message = _("This is close to today's reference price.")
    else:
        message = _(
            "This is %(percent)s%% %(direction)s today's reference price."
        ) % {"percent": absolute, "direction": direction}
    return {
        "percent": signed,
        "absolute_percent": absolute,
        "direction": direction,
        "warning": warning,
        "message": message,
    }


@transaction.atomic
def create_listing(
    *,
    farmer,
    commodity: Any,
    variety: str,
    quantity_qtl: Any,
    asking_price: Any,
    state: str,
    district: str,
    available_from: date,
    notes: str = "",
) -> Listing:
    """Create a listing for a farmer after validating all supplied values."""
    _assert_farmer(farmer)
    quantity, price = _validate_amounts(
        quantity_qtl=quantity_qtl, asking_price=asking_price
    )
    commodity_obj = _resolve_commodity(commodity)
    available = _validate_available_from(available_from)
    return Listing.objects.create(
        farmer=farmer,
        commodity=commodity_obj,
        variety=_text(variety)[:100],
        quantity_qtl=quantity,
        asking_price=price,
        state=_text(state)[:100],
        district=_text(district)[:100],
        available_from=available,
        notes=_text(notes)[:MAX_NOTE_LENGTH],
        status=ListingStatus.OPEN,
    )


@transaction.atomic
def update_listing(
    *,
    listing: Listing,
    actor,
    commodity: Any,
    variety: str,
    quantity_qtl: Any,
    asking_price: Any,
    state: str,
    district: str,
    available_from: date,
    notes: str = "",
) -> Listing:
    """Update an owned listing without reducing quantity below accepted offers."""
    _assert_owner(listing, actor)
    quantity, price = _validate_amounts(
        quantity_qtl=quantity_qtl, asking_price=asking_price
    )
    commodity_obj = _resolve_commodity(commodity)
    available = _validate_available_from(available_from)
    reserved = listing.reserved_quantity_qtl
    if quantity < reserved:
        raise ValidationError(
            {
                "quantity_qtl": (
                    _("Accepted offers already cover %(reserved)s quintals. "
                      "Quantity cannot be smaller than that.")
                    % {"reserved": reserved}
                )
            }
        )

    listing.commodity = commodity_obj
    listing.variety = _text(variety)[:100]
    listing.quantity_qtl = quantity
    listing.asking_price = price
    listing.state = _text(state)[:100]
    listing.district = _text(district)[:100]
    listing.available_from = available
    listing.notes = _text(notes)[:MAX_NOTE_LENGTH]
    listing.save(
        update_fields=[
            "commodity",
            "variety",
            "quantity_qtl",
            "asking_price",
            "state",
            "district",
            "available_from",
            "notes",
            "updated_at",
        ]
    )
    return listing


@transaction.atomic
def set_listing_status(listing: Listing, *, actor, status: str) -> Listing:
    """Mark an owned listing sold or closed (expired)."""
    _assert_owner(listing, actor)
    if status not in {ListingStatus.SOLD, ListingStatus.EXPIRED}:
        raise ValidationError({"status": _("Unsupported listing status.")})
    if listing.status == ListingStatus.SOLD:
        raise ValidationError({"status": _("This listing is already sold.")})
    listing.status = status
    listing.save(update_fields=["status", "updated_at"])
    return listing


@transaction.atomic
def create_inquiry(
    *,
    buyer,
    listing: Listing,
    offered_price: Any,
    quantity_qtl: Any,
    message: str = "",
) -> Inquiry:
    """Create a buyer's offer and notify the farmer. Only pending offers are unique."""
    _assert_buyer(buyer)
    if listing.farmer_id == buyer.pk:
        raise ValidationError({"listing": _("You cannot make an offer on your own listing.")})
    if listing.status != ListingStatus.OPEN:
        raise ValidationError(
            {"listing": "This listing is no longer open for new offers."}
        )
    quantity, price = _validate_amounts(
        quantity_qtl=quantity_qtl, asking_price=offered_price
    )
    available = listing.available_qtl
    if quantity > available:
        raise ValidationError(
            {
                "quantity_qtl": _("Only %(available)s quintals are available.")
                % {"available": available}
            }
        )
    if Inquiry.objects.filter(listing=listing, buyer=buyer, status=InquiryStatus.PENDING).exists():
        raise ValidationError(
            {"listing": "You already have a pending offer on this listing."}
        )

    inquiry = Inquiry.objects.create(
        listing=listing,
        buyer=buyer,
        offered_price=price,
        quantity_qtl=quantity,
        message=_text(message)[:MAX_NOTE_LENGTH],
        status=InquiryStatus.PENDING,
    )
    listing_url = reverse("marketplace:listing_detail", args=[listing.pk])
    buyer_name = buyer.get_full_name() or buyer.email
    notify(
        user=listing.farmer,
        message=(
            _("New offer from %(buyer)s: ₹%(price)s/qtl for %(quantity)s qtl "
              "of %(commodity)s.")
            % {
                "buyer": buyer_name,
                "price": price,
                "quantity": quantity,
                "commodity": listing.commodity.name,
            }
        ),
        url=f"{listing_url}#offers",
    )
    return inquiry


@transaction.atomic
def respond_to_inquiry(inquiry: Inquiry, *, actor, accept: bool) -> Inquiry:
    """Accept or reject a pending offer as the listing's farmer.

    Deliberate policy: acceptance sets the listing to ``reserved`` and does not
    touch other pending inquiries. The farmer decides each one separately.
    """
    _assert_owner(inquiry.listing, actor)
    if inquiry.status != InquiryStatus.PENDING:
        raise ValidationError({"status": _("This offer has already been decided.")})

    if accept:
        accepted_total = (
            inquiry.listing.inquiries.filter(status=InquiryStatus.ACCEPTED)
            .exclude(pk=inquiry.pk)
            .aggregate(total=Sum("quantity_qtl"))["total"]
            or Decimal("0")
        )
        if Decimal(str(accepted_total)) + inquiry.quantity_qtl > inquiry.listing.quantity_qtl:
            raise ValidationError(
                {"quantity_qtl": "Accepted offers cannot exceed the listed quantity."}
            )
        inquiry.status = InquiryStatus.ACCEPTED
        inquiry.listing.status = ListingStatus.RESERVED
        inquiry.listing.save(update_fields=["status", "updated_at"])
        message = (
            _("Your offer for %(commodity)s was accepted. "
              "Contact details are now visible on your dashboard.")
            % {"commodity": inquiry.listing.commodity.name}
        )
    else:
        inquiry.status = InquiryStatus.REJECTED
        message = (
            _("The farmer did not accept your offer for %(commodity)s.")
            % {"commodity": inquiry.listing.commodity.name}
        )

    inquiry.decided_at = timezone.now()
    inquiry.save(update_fields=["status", "decided_at", "updated_at"])
    notify(
        user=inquiry.buyer,
        message=message,
        url=f"{reverse('accounts:dashboard')}#my-offers",
    )
    return inquiry


@transaction.atomic
def withdraw_inquiry(inquiry: Inquiry, *, actor) -> Inquiry:
    """Allow the buyer who made a pending offer to withdraw it."""
    _assert_buyer(actor)
    if inquiry.buyer_id != actor.pk:
        raise ValidationError({"inquiry": _("You can only withdraw your own offers.")})
    if inquiry.status != InquiryStatus.PENDING:
        raise ValidationError({"status": _("Only pending offers can be withdrawn.")})
    inquiry.status = InquiryStatus.WITHDRAWN
    inquiry.decided_at = timezone.now()
    inquiry.save(update_fields=["status", "decided_at", "updated_at"])
    return inquiry


def visible_counterparty_phone(inquiry: Inquiry, viewer) -> str:
    """Reveal a phone number only to the two parties of an accepted inquiry."""
    if inquiry.status != InquiryStatus.ACCEPTED:
        return ""
    viewer_pk = getattr(viewer, "pk", None)
    if viewer_pk == inquiry.buyer_id:
        profile = getattr(inquiry.listing.farmer, "profile", None)
    elif viewer_pk == inquiry.listing.farmer_id:
        profile = getattr(inquiry.buyer, "profile", None)
    else:
        return ""
    return getattr(profile, "phone", "") or ""


def expire_old_listings(*, days: int = 30, today: date | None = None) -> int:
    """Expire open/reserved listings created more than ``days`` days ago."""
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        raise ValidationError({"days": _("Days must be a positive whole number.")})
    cutoff = (today or timezone.localdate()) - timedelta(days=days)
    return Listing.objects.filter(
        status__in=[ListingStatus.OPEN, ListingStatus.RESERVED],
        created_at__date__lt=cutoff,
    ).update(status=ListingStatus.EXPIRED, updated_at=timezone.now())


__all__ = [
    "compare_price",
    "create_inquiry",
    "create_listing",
    "expire_old_listings",
    "reference_price",
    "respond_to_inquiry",
    "set_listing_status",
    "update_listing",
    "visible_counterparty_phone",
    "withdraw_inquiry",
]
