"""Thin marketplace views: parse input, call services, pick templates."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.decorators import buyer_required, farmer_required
from apps.accounts.models import Role
from apps.accounts.services import get_profile, has_role
from apps.prices.models import Commodity
from apps.prices.selectors import commodity_suggestions, distinct_states, districts_for

from . import selectors, services, throttles
from .forms import InquiryForm, ListingFilterForm, ListingForm
from .models import Inquiry, Listing, ListingStatus

INQUIRY_THROTTLE_MESSAGE = (
    "Too many offers in a short time. Please wait an hour before sending another."
)


def _value(item: Any) -> str:
    return str(item[0]) if isinstance(item, (tuple, list)) else str(item)


def _with_current(values: Iterable[Any], selected: str) -> list[Any]:
    items = list(values)
    if selected and not any(
        _value(item).casefold() == selected.casefold() for item in items
    ):
        items.append(selected)
    return items


def _resolve_commodity(value: str) -> Commodity | None:
    text = (value or "").strip()[:255]
    if not text:
        return None
    return (
        Commodity.objects.filter(Q(slug__iexact=text) | Q(name__iexact=text))
        .order_by("name")
        .first()
    )


def _decimal_or_none(value: Any) -> Decimal | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _add_errors(form, exc: ValidationError) -> None:
    """Attach service errors to form fields (or the form itself)."""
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


def _reference_context(commodity: Any, state: str, price: Any = None) -> dict[str, Any]:
    reference = (
        services.reference_price(commodity, state)
        if commodity is not None
        else {
            "state": state,
            "price": None,
            "latest_date": None,
            "market_count": 0,
            "has_demo": False,
        }
    )
    return {
        "reference": reference,
        "comparison": services.compare_price(price, reference["price"]),
        "has_commodity": commodity is not None,
    }


def _form_choices(request: HttpRequest, form=None) -> tuple[list[str], list[str]]:
    if form is not None and form.is_bound:
        params = form.data
    elif form is not None:
        params = form.initial
    else:
        params = request.POST if request.method == "POST" else request.GET
    state = (params.get("state") or "").strip()
    district = (params.get("district") or "").strip()
    states = _with_current(distinct_states(), state)
    districts = _with_current(districts_for(state), district)
    return states, districts


def _query_string(filters: dict[str, Any]) -> str:
    return urlencode(
        {key: value for key, value in filters.items() if value not in (None, "")}
    )


def _page_items(page_obj, query_string: str) -> list[dict[str, Any]]:
    paginator = page_obj.paginator
    if paginator.num_pages <= 1:
        return []
    numbers = {
        1,
        paginator.num_pages,
        *range(max(1, page_obj.number - 2), min(paginator.num_pages, page_obj.number + 2) + 1),
    }
    items = []
    for number in sorted(numbers):
        query = f"{query_string}&page={number}" if query_string else f"page={number}"
        items.append(
            {"number": number, "url": f"?{query}", "active": number == page_obj.number}
        )
    return items


@require_GET
def listings(request: HttpRequest) -> HttpResponse:
    """Public listing grid with HTMX filters and 12 newest listings per page."""
    state = (request.GET.get("state") or "").strip()
    commodity_choices = [
        (item.slug, item.name) for item in selectors.filter_commodities()
    ]
    form = ListingFilterForm(
        request.GET,
        commodities=_with_current(commodity_choices, request.GET.get("commodity", "")),
        states=selectors.filter_states(),
        districts=selectors.filter_districts(state),
    )
    filters = form.cleaned_data if form.is_valid() else {}
    page_obj = selectors.paginate(selectors.filtered_listings(filters), request.GET.get("page"))
    query_string = _query_string(filters)
    context = {
        "form": form,
        "page_obj": page_obj,
        "listings": page_obj.object_list,
        "total": page_obj.paginator.count,
        "page_items": _page_items(page_obj, query_string),
        "query_string": query_string,
        "can_create": has_role(request.user, Role.FARMER),
    }
    template = (
        "marketplace/_list.html"
        if request.headers.get("HX-Request")
        else "marketplace/listings.html"
    )
    return render(request, template, context)


@require_GET
def district_options(request: HttpRequest) -> HttpResponse:
    """HTMX fragment for dependent district selects."""
    state = (request.GET.get("state") or "").strip()
    selected = (request.GET.get("district") or "").strip()
    source = request.GET.get("source")
    districts = (
        selectors.filter_districts(state)
        if source == "filter"
        else districts_for(state)
    )
    return render(
        request,
        "marketplace/_district_options.html",
        {"districts": _with_current(districts, selected), "selected": selected},
    )


@require_GET
def commodity_suggestion_options(request: HttpRequest) -> HttpResponse:
    """HTMX autocomplete suggestions for the listing form."""
    term = (request.GET.get("commodity_query") or "").strip()
    return render(
        request,
        "marketplace/_suggestions.html",
        {"suggestions": commodity_suggestions(term), "term": term},
    )


@require_GET
def reference_price_hint(request: HttpRequest) -> HttpResponse:
    """HTMX fragment showing today's reference price and deviation warning."""
    commodity = _resolve_commodity(request.GET.get("commodity", ""))
    state = (request.GET.get("state") or "").strip()
    context = _reference_context(
        commodity, state, _decimal_or_none(request.GET.get("asking_price"))
    )
    return render(request, "marketplace/_reference_price.html", context)


def _listing_form_context(
    request: HttpRequest, form: ListingForm, *, listing: Listing | None = None
) -> dict[str, Any]:
    states, districts = _form_choices(request, form)
    form.fields["state"].choices = [("", _("Select state")), *[(state, state) for state in states]]
    form.fields["district"].choices = [
        ("", _("Select district")),
        *[(district, district) for district in districts],
    ]
    bound_commodity = getattr(form, "commodity_obj", None)
    commodity = bound_commodity if form.is_bound else (listing.commodity if listing else None)
    price = (
        _decimal_or_none(form.data.get("asking_price"))
        if form.is_bound
        else (listing.asking_price if listing else None)
    )
    context = {
        "form": form,
        "states": states,
        "districts": districts,
        "commodity_name": str(
            form.data.get("commodity_query")
            or form.initial.get("commodity_query")
            or ""
        ).strip(),
        "editing": listing is not None,
        "listing": listing,
    }
    context.update(_reference_context(commodity, str(form["state"].value() or ""), price))
    return context


@farmer_required
def listing_new(request: HttpRequest) -> HttpResponse:
    profile = get_profile(request.user)
    if request.method == "POST":
        states, districts = _form_choices(request)
        form = ListingForm(request.POST, states=states, districts=districts)
        if form.is_valid():
            cleaned = form.cleaned_data
            try:
                listing = services.create_listing(
                    farmer=request.user,
                    commodity=cleaned["commodity"],
                    variety=cleaned["variety"],
                    quantity_qtl=cleaned["quantity_qtl"],
                    asking_price=cleaned["asking_price"],
                    state=cleaned["state"],
                    district=cleaned["district"],
                    available_from=cleaned["available_from"],
                    notes=cleaned["notes"],
                )
            except ValidationError as exc:
                _add_errors(form, exc)
            else:
                messages.success(request, _("Your listing is live."))
                return redirect("marketplace:listing_detail", listing_id=listing.pk)
    else:
        states, districts = _form_choices(request)
        form = ListingForm(
            initial={
                "state": getattr(profile, "state", ""),
                "district": getattr(profile, "district", ""),
            },
            states=states,
            districts=districts,
        )
    return render(request, "marketplace/listing_form.html", _listing_form_context(request, form))


def _owned_listing(request: HttpRequest, listing_id: int) -> Listing:
    return get_object_or_404(Listing, pk=listing_id, farmer=request.user)


@farmer_required
def listing_edit(request: HttpRequest, listing_id: int) -> HttpResponse:
    listing = _owned_listing(request, listing_id)
    if request.method == "POST":
        states, districts = _form_choices(request)
        form = ListingForm(request.POST, states=states, districts=districts)
        if form.is_valid():
            cleaned = form.cleaned_data
            try:
                services.update_listing(
                    listing=listing,
                    actor=request.user,
                    commodity=cleaned["commodity"],
                    variety=cleaned["variety"],
                    quantity_qtl=cleaned["quantity_qtl"],
                    asking_price=cleaned["asking_price"],
                    state=cleaned["state"],
                    district=cleaned["district"],
                    available_from=cleaned["available_from"],
                    notes=cleaned["notes"],
                )
            except ValidationError as exc:
                _add_errors(form, exc)
            else:
                messages.success(request, _("Listing updated."))
                return redirect("marketplace:listing_detail", listing_id=listing.pk)
    else:
        states, districts = _form_choices(request)
        form = ListingForm(
            initial={
                "commodity": listing.commodity.slug,
                "commodity_query": listing.commodity.name,
                "variety": listing.variety,
                "quantity_qtl": listing.quantity_qtl,
                "asking_price": listing.asking_price,
                "state": listing.state,
                "district": listing.district,
                "available_from": listing.available_from,
                "notes": listing.notes,
            },
            states=states,
            districts=districts,
        )
    return render(
        request,
        "marketplace/listing_form.html",
        _listing_form_context(request, form, listing=listing),
    )


@farmer_required
@require_POST
def listing_mark_sold(request: HttpRequest, listing_id: int) -> HttpResponse:
    listing = _owned_listing(request, listing_id)
    try:
        services.set_listing_status(listing, actor=request.user, status=ListingStatus.SOLD)
    except ValidationError as exc:
        messages.error(request, _(" ").join(exc.messages))
    else:
        messages.success(request, _("Listing marked as sold."))
    return redirect("marketplace:listing_detail", listing_id=listing_id)


@farmer_required
@require_POST
def listing_close(request: HttpRequest, listing_id: int) -> HttpResponse:
    listing = _owned_listing(request, listing_id)
    try:
        services.set_listing_status(listing, actor=request.user, status=ListingStatus.EXPIRED)
    except ValidationError as exc:
        messages.error(request, _(" ").join(exc.messages))
    else:
        messages.success(request, _("Listing closed."))
    return redirect("marketplace:listing_detail", listing_id=listing_id)


def _detail_context(
    request: HttpRequest, listing: Listing, offer_form: InquiryForm | None = None
) -> dict[str, Any]:
    is_owner = request.user.is_authenticated and request.user.pk == listing.farmer_id
    can_offer = (
        has_role(request.user, Role.BUYER)
        and not is_owner
        and listing.status == ListingStatus.OPEN
        and listing.available_qtl > 0
    )
    offers = []
    if is_owner:
        offers = list(selectors.offers_for_listing(listing))
        for inquiry in offers:
            inquiry.counterparty_phone = services.visible_counterparty_phone(
                inquiry, request.user
            )
    context = {
        "listing": listing,
        "is_owner": is_owner,
        "can_offer": can_offer,
        "available_qtl": listing.available_qtl,
        "offer_form": offer_form or InquiryForm(max_quantity=listing.available_qtl),
        "offers": offers,
    }
    context.update(
        _reference_context(listing.commodity, listing.state, listing.asking_price)
    )
    return context


@require_GET
def listing_detail(request: HttpRequest, listing_id: int) -> HttpResponse:
    listing = get_object_or_404(
        Listing.objects.select_related("farmer", "farmer__profile", "commodity"),
        pk=listing_id,
    )
    return render(request, "marketplace/listing_detail.html", _detail_context(request, listing))


@buyer_required
@require_POST
def inquiry_create(request: HttpRequest, listing_id: int) -> HttpResponse:
    listing = get_object_or_404(Listing, pk=listing_id)
    form = InquiryForm(request.POST, max_quantity=listing.available_qtl)
    if throttles.is_inquiry_throttled(request.user):
        form.add_error(None, INQUIRY_THROTTLE_MESSAGE)
    elif form.is_valid():
        cleaned = form.cleaned_data
        try:
            services.create_inquiry(
                buyer=request.user,
                listing=listing,
                offered_price=cleaned["offered_price"],
                quantity_qtl=cleaned["quantity_qtl"],
                message=cleaned["message"],
            )
        except ValidationError as exc:
            _add_errors(form, exc)
        else:
            throttles.record_inquiry(request.user)
            messages.success(request, _("Your offer has been sent to the farmer."))
            return redirect("marketplace:listing_detail", listing_id=listing_id)
    return render(
        request,
        "marketplace/listing_detail.html",
        _detail_context(request, listing, offer_form=form),
    )


@farmer_required
@require_POST
def inquiry_respond(request: HttpRequest, inquiry_id: int) -> HttpResponse:
    inquiry = get_object_or_404(
        Inquiry.objects.select_related("listing"),
        pk=inquiry_id,
        listing__farmer=request.user,
    )
    decision = (request.POST.get("decision") or "").strip().lower()
    if decision not in {"accept", "reject"}:
        messages.error(request, _("Choose accept or reject."))
    else:
        try:
            services.respond_to_inquiry(inquiry, actor=request.user, accept=decision == "accept")
        except ValidationError as exc:
            messages.error(request, _(" ").join(exc.messages))
        else:
            messages.success(
                request,
                _("Offer accepted. The listing is now reserved.")
                if decision == "accept"
                else "Offer rejected.",
            )
    return redirect("accounts:dashboard")


@buyer_required
@require_POST
def inquiry_withdraw(request: HttpRequest, inquiry_id: int) -> HttpResponse:
    inquiry = get_object_or_404(Inquiry, pk=inquiry_id, buyer=request.user)
    try:
        services.withdraw_inquiry(inquiry, actor=request.user)
    except ValidationError as exc:
        messages.error(request, _(" ").join(exc.messages))
    else:
        messages.success(request, _("Offer withdrawn."))
    return redirect("accounts:dashboard")


__all__ = [
    "commodity_suggestion_options",
    "district_options",
    "inquiry_create",
    "inquiry_respond",
    "inquiry_withdraw",
    "listing_close",
    "listing_detail",
    "listing_edit",
    "listing_mark_sold",
    "listing_new",
    "listings",
    "reference_price_hint",
]
