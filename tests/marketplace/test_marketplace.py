"""Phase 6 verification: listings, offers, privacy, throttles and expiry."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Role
from apps.accounts.services import create_account
from apps.alerts.models import Notification
from apps.marketplace import services
from apps.marketplace.models import Inquiry, InquiryStatus, Listing, ListingStatus
from apps.prices.models import Commodity, Market, PriceRecord, SourceChoices

PASSWORD = "MandiLink!2026#Safe"
FARMER_PHONE = "9876543210"
BUYER_PHONE = "9123456789"
SECOND_BUYER_PHONE = "9012345678"


@pytest.fixture(autouse=True)
def clean_cache():
    cache.clear()


@pytest.fixture
def onion(db):
    return Commodity.objects.create(name="Onion")


@pytest.fixture
def recorded_price(onion, db):
    market = Market.objects.create(
        state="Keralam", district="Ernakulam", name="Ernakulam APMC"
    )
    return PriceRecord.objects.create(
        commodity=onion,
        market=market,
        variety="",
        grade="",
        arrival_date=timezone.localdate(),
        min_price=Decimal("1800.00"),
        max_price=Decimal("2200.00"),
        modal_price=Decimal("2000.00"),
        source=SourceChoices.API,
    )


def make_user(role, email, *, phone, name):
    return create_account(
        role=role,
        name=name,
        email=email,
        phone=phone,
        state="Keralam",
        district="Ernakulam",
        village="Test Village",
        business_name="Test Traders",
        password=PASSWORD,
    )[0]


@pytest.fixture
def farmer(db):
    return make_user(Role.FARMER, "farmer@example.com", phone=FARMER_PHONE, name="Test Farmer")


@pytest.fixture
def buyer(db):
    return make_user(Role.BUYER, "buyer@example.com", phone=BUYER_PHONE, name="Test Buyer")


@pytest.fixture
def second_buyer(db):
    return make_user(
        Role.BUYER, "buyer2@example.com", phone=SECOND_BUYER_PHONE, name="Second Buyer"
    )


def make_listing(farmer, onion, *, quantity=Decimal("100"), price=Decimal("2500"), **extra):
    values = {
        "farmer": farmer,
        "commodity": onion,
        "variety": "Red Onion",
        "quantity_qtl": quantity,
        "asking_price": price,
        "state": "Keralam",
        "district": "Ernakulam",
        "available_from": timezone.localdate(),
        "notes": "Good quality produce",
    }
    values.update(extra)
    return Listing.objects.create(**values)


def login(client, user):
    client.force_login(user)
    return client


def post_offer(client, listing, *, price=Decimal("2400"), quantity=Decimal("20"), message=""):
    return client.post(
        reverse("marketplace:inquiry_create", args=[listing.pk]),
        {
            "offered_price": str(price),
            "quantity_qtl": str(quantity),
            "message": message,
        },
    )


# ---------------------------------------------------------------- farmer create/edit
@pytest.mark.django_db
def test_create_listing_prefills_profile_and_creates_owned_listing(farmer, onion, recorded_price):
    client = login(Client(), farmer)
    url = reverse("marketplace:listing_new")

    response = client.get(url)
    html = response.content.decode()
    assert response.status_code == 200
    assert 'value="Keralam" selected' in html or "Keralam</option>" in html
    assert "Ernakulam</option>" in html

    created = client.post(
        url,
        {
            "commodity": onion.slug,
            "commodity_query": onion.name,
            "variety": "Red Onion",
            "quantity_qtl": "20.50",
            "asking_price": "2500.00",
            "state": "Keralam",
            "district": "Ernakulam",
            "available_from": timezone.localdate().isoformat(),
            "notes": "Packed in bags",
        },
    )
    assert created.status_code == 302
    listing = Listing.objects.get()
    assert listing.farmer == farmer
    assert listing.commodity == onion
    assert listing.quantity_qtl == Decimal("20.50")
    assert listing.asking_price == Decimal("2500.00")
    assert listing.state == "Keralam"
    assert listing.district == "Ernakulam"
    assert listing.status == ListingStatus.OPEN
    assert created.url == reverse("marketplace:listing_detail", args=[listing.pk])


@pytest.mark.django_db
def test_listing_form_rejects_bad_numbers_and_requires_csrf(farmer, onion, recorded_price):
    client = login(Client(), farmer)
    url = reverse("marketplace:listing_new")
    response = client.post(
        url,
        {
            "commodity": onion.slug,
            "commodity_query": onion.name,
            "variety": "",
            "quantity_qtl": "0",
            "asking_price": "-5",
            "state": "Keralam",
            "district": "Ernakulam",
            "available_from": timezone.localdate().isoformat(),
            "notes": "",
        },
    )
    assert response.status_code == 200
    assert not Listing.objects.exists()
    html = response.content.decode()
    assert "Quantity must be at least" in html
    assert "Asking price must be more than zero" in html

    strict = login(Client(enforce_csrf_checks=True), farmer)
    rejected = strict.post(
        url,
        {
            "commodity": onion.slug,
            "commodity_query": onion.name,
            "quantity_qtl": "10",
            "asking_price": "2500",
            "state": "Keralam",
            "district": "Ernakulam",
            "available_from": timezone.localdate().isoformat(),
        },
    )
    assert rejected.status_code == 403


@pytest.mark.django_db
def test_only_owner_can_edit_sell_and_close(farmer, buyer, onion):
    listing = make_listing(farmer, onion)
    other = make_listing(farmer, onion)
    edit_url = reverse("marketplace:listing_edit", args=[listing.pk])

    buyer_client = login(Client(), buyer)
    assert buyer_client.get(edit_url).status_code == 403
    sold_url = reverse("marketplace:listing_sold", args=[listing.pk])
    assert buyer_client.post(sold_url).status_code == 403

    anonymous = Client()
    denied = anonymous.get(edit_url)
    assert denied.status_code == 302
    assert denied.url.startswith("/accounts/login/")
    assert f"next={edit_url}" in denied.url

    farmer_client = login(Client(), farmer)
    updated = farmer_client.post(
        edit_url,
        {
            "commodity": onion.slug,
            "commodity_query": onion.name,
            "variety": "Updated variety",
            "quantity_qtl": "80",
            "asking_price": "2700",
            "state": "Keralam",
            "district": "Ernakulam",
            "available_from": timezone.localdate().isoformat(),
            "notes": "Updated notes",
        },
    )
    assert updated.status_code == 302
    listing.refresh_from_db()
    assert listing.variety == "Updated variety"
    assert listing.asking_price == Decimal("2700")

    assert farmer_client.post(sold_url).status_code == 302
    listing.refresh_from_db()
    assert listing.status == ListingStatus.SOLD

    close_url = reverse("marketplace:listing_close", args=[other.pk])
    assert farmer_client.post(close_url).status_code == 302
    other.refresh_from_db()
    assert other.status == ListingStatus.EXPIRED


# ------------------------------------------------------------ reference price hints
@pytest.mark.django_db
def test_reference_price_hint_uses_stored_data_and_warns_over_25_percent(onion, recorded_price):
    url = reverse("marketplace:reference_price")

    response = Client().get(
        url,
        {"commodity": onion.slug, "state": "Keralam", "asking_price": "2600"},
    )
    html = response.content.decode()
    assert response.status_code == 200
    assert "Today's reference price" in html
    assert "₹2000.00" in html
    assert "30.0% above" in html
    assert "double-check" in html

    near = Client().get(
        url,
        {"commodity": onion.slug, "state": "Keralam", "asking_price": "2100"},
    ).content.decode()
    assert "double-check" not in near
    assert "5.0% above" in near

    missing = Client().get(
        url,
        {"commodity": onion.slug, "state": "Unknown State", "asking_price": "2100"},
    ).content.decode()
    assert "No recorded price" in missing
    assert "₹2000.00" not in missing


def test_compare_price_warning_is_strictly_greater_than_25_percent():
    exact = services.compare_price(Decimal("2500"), Decimal("2000"))
    assert exact is not None
    assert exact["warning"] is False
    assert exact["percent"] == Decimal("25.0")

    above = services.compare_price(Decimal("2600"), Decimal("2000"))
    assert above["warning"] is True
    assert above["direction"] == "above"

    below = services.compare_price(Decimal("1400"), Decimal("2000"))
    assert below["warning"] is True
    assert below["direction"] == "below"
    assert services.compare_price(Decimal("2000"), Decimal("0")) is None


@pytest.mark.django_db
def test_commodity_autocomplete_uses_price_data(onion, recorded_price):
    response = Client().get(
        reverse("marketplace:commodity_suggestions"), {"commodity_query": "on"}
    )
    html = response.content.decode()
    assert onion.name in html
    assert f'data-slug="{onion.slug}"' in html
    assert "Type at least 2 characters" in Client().get(
        reverse("marketplace:commodity_suggestions"), {"commodity_query": "o"}
    ).content.decode()


# ------------------------------------------------------------- public grid / filters
@pytest.mark.django_db
def test_public_grid_filters_via_htmx_and_paginates_12_newest_first(farmer, onion):
    listings = [make_listing(farmer, onion, price=Decimal("2500") + index) for index in range(13)]
    for index, listing in enumerate(listings):
        Listing.objects.filter(pk=listing.pk).update(
            created_at=timezone.now() - timedelta(days=index + 1)
        )

    page = Client().get(reverse("marketplace:listings"))
    assert page.status_code == 200
    assert page.content.decode().count("View details") == 12
    assert "13 listings" in page.content.decode()

    fragment = Client().get(
        reverse("marketplace:list_fragment"),
        {"commodity": onion.slug, "state": "Keralam", "min_price": "2512"},
        headers={"HX-Request": "true"},
    )
    fragment_html = fragment.content.decode()
    assert "<!DOCTYPE html>" not in fragment_html
    assert "View details" in fragment_html
    assert "1 listing" in fragment_html

    second_page = Client().get(reverse("marketplace:list_fragment"), {"page": "2"})
    assert second_page.content.decode().count("View details") == 1

    empty_commodity = Commodity.objects.create(name="Wheat")
    filtered_out = Client().get(
        reverse("marketplace:list_fragment"),
        {"commodity": empty_commodity.slug},
        headers={"HX-Request": "true"},
    )
    assert "No listings match these filters" in filtered_out.content.decode()


# ------------------------------------------------------------------ offer permissions
@pytest.mark.django_db
def test_offer_form_requires_buyer_role_and_login(farmer, buyer, onion):
    listing = make_listing(farmer, onion)
    detail = reverse("marketplace:listing_detail", args=[listing.pk])
    offer_url = reverse("marketplace:inquiry_create", args=[listing.pk])

    anonymous_detail = Client().get(detail).content.decode()
    assert "Sign in as a buyer" in anonymous_detail
    assert f"next={detail}" in anonymous_detail

    anonymous_post = Client().post(offer_url, {})
    assert anonymous_post.status_code == 302
    assert anonymous_post.url.startswith("/accounts/login/")
    assert f"next={offer_url}" in anonymous_post.url

    farmer_detail = login(Client(), farmer).get(detail).content.decode()
    assert "This is your listing" in farmer_detail
    assert "Send offer</button>" not in farmer_detail

    buyer_detail = login(Client(), buyer).get(detail).content.decode()
    assert "Send offer</button>" in buyer_detail
    assert FARMER_PHONE not in buyer_detail

    with pytest.raises(Exception) as excinfo:
        services.create_inquiry(
            buyer=farmer,
            listing=listing,
            offered_price=Decimal("2400"),
            quantity_qtl=Decimal("10"),
        )
    assert "buyer" in str(excinfo.value).lower()


@pytest.mark.django_db
def test_buyer_cannot_offer_on_own_listing_even_with_buyer_role(buyer, onion):
    listing = Listing.objects.create(
        farmer=buyer,
        commodity=onion,
        quantity_qtl=Decimal("50"),
        asking_price=Decimal("2000"),
        state="Keralam",
        district="Ernakulam",
        available_from=timezone.localdate(),
    )
    with pytest.raises(Exception) as excinfo:
        services.create_inquiry(
            buyer=buyer,
            listing=listing,
            offered_price=Decimal("2000"),
            quantity_qtl=Decimal("5"),
        )
    assert "own listing" in str(excinfo.value).lower()


# ------------------------------------------------------------ offer lifecycle/privacy
@pytest.mark.django_db
def test_offer_quantity_is_bounded_and_pending_offer_notifies_farmer(farmer, buyer, onion):
    listing = make_listing(farmer, onion)
    client = login(Client(), buyer)

    too_many = post_offer(client, listing, quantity=Decimal("120"))
    assert too_many.status_code == 200
    assert "quintals are available" in too_many.content.decode()
    assert not Inquiry.objects.exists()

    sent = post_offer(client, listing, quantity=Decimal("40"), message="Can collect today")
    assert sent.status_code == 302
    inquiry = Inquiry.objects.get()
    assert inquiry.status == InquiryStatus.PENDING
    assert inquiry.buyer == buyer
    assert inquiry.quantity_qtl == Decimal("40")
    assert Notification.objects.filter(user=farmer).count() == 1
    assert "New offer" in Notification.objects.get(user=farmer).message

    farmer_page = login(Client(), farmer).get(reverse("accounts:dashboard") + "?tab=offers")
    html = farmer_page.content.decode()
    assert "Offers received" in html
    assert "Can collect today" in html
    assert BUYER_PHONE not in html


@pytest.mark.django_db
def test_accept_reserves_listing_and_keeps_other_offers_pending(
    farmer, buyer, second_buyer, onion
):
    listing = make_listing(farmer, onion)
    first = services.create_inquiry(
        buyer=buyer,
        listing=listing,
        offered_price=Decimal("2550"),
        quantity_qtl=Decimal("20"),
    )
    second = services.create_inquiry(
        buyer=second_buyer,
        listing=listing,
        offered_price=Decimal("2600"),
        quantity_qtl=Decimal("30"),
    )
    assert first.status == InquiryStatus.PENDING
    assert second.status == InquiryStatus.PENDING

    respond_url = reverse("marketplace:inquiry_respond", args=[first.pk])
    assert login(Client(), buyer).post(respond_url, {"decision": "accept"}).status_code == 403
    denied = login(Client(), second_buyer).post(respond_url, {"decision": "accept"})
    assert denied.status_code == 403

    farmer_client = login(Client(), farmer)
    accepted = farmer_client.post(respond_url, {"decision": "accept"})
    assert accepted.status_code == 302
    first.refresh_from_db()
    second.refresh_from_db()
    listing.refresh_from_db()
    assert first.status == InquiryStatus.ACCEPTED
    assert first.decided_at is not None
    assert second.status == InquiryStatus.PENDING
    assert listing.status == ListingStatus.RESERVED

    detail_url = reverse("marketplace:listing_detail", args=[listing.pk])
    detail = farmer_client.get(detail_url).content.decode()
    assert "This listing is reserved" in detail
    assert "remain pending" in detail
    assert BUYER_PHONE in detail
    assert SECOND_BUYER_PHONE not in detail

    accepted_notice = Notification.objects.get(user=buyer, message__contains="was accepted")
    assert accepted_notice.url.endswith("#my-offers")
    assert not Notification.objects.filter(
        user=second_buyer, message__contains="was accepted"
    ).exists()

    dashboard = farmer_client.get(reverse("accounts:dashboard") + "?tab=offers").content.decode()
    assert BUYER_PHONE in dashboard
    assert f"tel:{BUYER_PHONE}" in dashboard
    assert f"https://wa.me/91{BUYER_PHONE}" in dashboard
    assert SECOND_BUYER_PHONE not in dashboard
    assert "Pending" in dashboard


@pytest.mark.django_db
def test_reject_notifies_buyer_and_only_buyer_withdraws_pending(
    farmer, buyer, onion
):
    listing = make_listing(farmer, onion)
    rejected = services.create_inquiry(
        buyer=buyer,
        listing=listing,
        offered_price=Decimal("2400"),
        quantity_qtl=Decimal("10"),
    )
    withdraw_url = reverse("marketplace:inquiry_withdraw", args=[rejected.pk])

    assert login(Client(), farmer).post(withdraw_url).status_code == 403
    farmer_client = login(Client(), farmer)
    response = farmer_client.post(
        reverse("marketplace:inquiry_respond", args=[rejected.pk]), {"decision": "reject"}
    )
    assert response.status_code == 302
    rejected.refresh_from_db()
    assert rejected.status == InquiryStatus.REJECTED
    notice = Notification.objects.get(user=buyer, message__contains="did not accept")
    assert notice.message

    # A rejected offer cannot be withdrawn afterwards.
    assert login(Client(), buyer).post(withdraw_url).status_code == 302
    rejected.refresh_from_db()
    assert rejected.status == InquiryStatus.REJECTED

    pending = services.create_inquiry(
        buyer=buyer,
        listing=listing,
        offered_price=Decimal("2450"),
        quantity_qtl=Decimal("10"),
    )
    pending_url = reverse("marketplace:inquiry_withdraw", args=[pending.pk])
    assert login(Client(), farmer).post(pending_url).status_code == 403
    withdrawn = login(Client(), buyer).post(pending_url)
    assert withdrawn.status_code == 302
    pending.refresh_from_db()
    assert pending.status == InquiryStatus.WITHDRAWN


@pytest.mark.django_db
def test_buyer_dashboard_shows_statuses_and_accepts_phone_only_after_accept(
    buyer, onion
):
    farmer_one = make_user(
        Role.FARMER, "farmer1@example.com", phone="9861111111", name="Farmer One"
    )
    farmer_two = make_user(
        Role.FARMER, "farmer2@example.com", phone="9862222222", name="Farmer Two"
    )
    first_listing = make_listing(farmer_one, onion)
    second_listing = make_listing(farmer_two, onion)
    accepted = services.create_inquiry(
        buyer=buyer,
        listing=first_listing,
        offered_price=Decimal("2500"),
        quantity_qtl=Decimal("10"),
    )
    pending = services.create_inquiry(
        buyer=buyer,
        listing=second_listing,
        offered_price=Decimal("2400"),
        quantity_qtl=Decimal("10"),
    )
    services.respond_to_inquiry(accepted, actor=farmer_one, accept=True)

    html = login(Client(), buyer).get(reverse("accounts:dashboard")).content.decode()
    assert "My offers" in html
    assert "Accepted" in html
    assert "Pending" in html
    assert "9861111111" in html
    assert "9862222222" not in html
    assert html.count("Withdraw offer") == 1

    pending_url = reverse("marketplace:inquiry_withdraw", args=[pending.pk])
    assert login(Client(), buyer).post(pending_url).status_code == 302
    pending.refresh_from_db()
    assert pending.status == InquiryStatus.WITHDRAWN


@pytest.mark.django_db
def test_inquiry_creation_is_throttled_after_ten_offers(buyer, onion):
    client = login(Client(), buyer)
    listings = [make_listing(make_user(
        Role.FARMER, f"throttle{i}@example.com", phone=f"98{i:09d}"[-10:], name=f"Farmer {i}"
    ), onion) for i in range(11)]

    for listing in listings[:10]:
        assert post_offer(client, listing).status_code == 302

    blocked = post_offer(client, listings[10])
    assert blocked.status_code == 200
    assert "Too many offers" in blocked.content.decode()
    assert Inquiry.objects.count() == 10


# ----------------------------------------------------------------------- expiry
@pytest.mark.django_db
def test_expire_listings_command_expires_only_old_open_or_reserved(farmer, onion):
    old_open = make_listing(farmer, onion)
    old_reserved = make_listing(farmer, onion, status=ListingStatus.RESERVED)
    old_sold = make_listing(farmer, onion, status=ListingStatus.SOLD)
    recent = make_listing(farmer, onion)
    for listing in (old_open, old_reserved, old_sold):
        Listing.objects.filter(pk=listing.pk).update(
            created_at=timezone.now() - timedelta(days=31)
        )

    call_command("expire_listings")
    old_open.refresh_from_db()
    old_reserved.refresh_from_db()
    old_sold.refresh_from_db()
    recent.refresh_from_db()
    assert old_open.status == ListingStatus.EXPIRED
    assert old_reserved.status == ListingStatus.EXPIRED
    assert old_sold.status == ListingStatus.SOLD
    assert recent.status == ListingStatus.OPEN


# --------------------------------------------------------------- models / services
@pytest.mark.django_db
def test_available_quantity_subtracts_accepted_offers_and_blocks_overbooking(farmer, buyer, onion):
    listing = make_listing(farmer, onion, quantity=Decimal("30"))
    second_buyer = make_user(
        Role.BUYER, "third@example.com", phone="9345678901", name="Third Buyer"
    )
    first = services.create_inquiry(
        buyer=buyer,
        listing=listing,
        offered_price=Decimal("2500"),
        quantity_qtl=Decimal("20"),
    )
    second = services.create_inquiry(
        buyer=second_buyer,
        listing=listing,
        offered_price=Decimal("2500"),
        quantity_qtl=Decimal("20"),
    )
    assert listing.available_qtl == Decimal("30.00")  # no accepted offers yet

    services.respond_to_inquiry(first, actor=farmer, accept=True)
    listing.refresh_from_db()
    assert listing.reserved_quantity_qtl == Decimal("20")
    assert listing.available_qtl == Decimal("10")

    # A second acceptance that would exceed the listed quantity is refused,
    # and the untouched offer stays pending for the farmer to decide.
    with pytest.raises(Exception) as excinfo:
        services.respond_to_inquiry(second, actor=farmer, accept=True)
    assert "cannot exceed" in str(excinfo.value).lower()
    second.refresh_from_db()
    assert second.status == InquiryStatus.PENDING
    listing.refresh_from_db()
    assert listing.status == ListingStatus.RESERVED

    # Reserved listings no longer accept brand-new offers.
    with pytest.raises(Exception) as excinfo:
        services.create_inquiry(
            buyer=second_buyer,
            listing=listing,
            offered_price=Decimal("2500"),
            quantity_qtl=Decimal("1"),
        )
    assert "no longer open" in str(excinfo.value).lower()


def test_notification_model_is_minimal_and_user_linked():
    assert hasattr(Notification, "message")
    assert hasattr(Notification, "url")
    assert hasattr(Notification, "is_read")
    assert hasattr(Notification, "created_at")
    assert get_user_model()._meta.get_field("notifications") is not None
