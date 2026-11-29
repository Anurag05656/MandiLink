"""Explicit Phase 6 acceptance checks, reported one-for-one with the prompt."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Role
from apps.accounts.services import create_account
from apps.alerts.models import Notification
from apps.marketplace import services
from apps.marketplace.models import Inquiry, Listing, ListingStatus
from apps.prices.models import Commodity, Market, PriceRecord, SourceChoices

PASSWORD = "Acceptance!2026#Safe"
FARMER_PHONE = "9876543210"
BUYER_PHONE = "9123456789"
SECOND_BUYER_PHONE = "9012345678"
THIRD_PARTY_PHONE = "9345678901"


@pytest.fixture(autouse=True)
def clear_throttle_cache():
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
        village="Acceptance Village",
        business_name="Acceptance Traders",
        password=PASSWORD,
    )[0]


@pytest.fixture
def farmer(db):
    return make_user(Role.FARMER, "accept-farmer@example.com", phone=FARMER_PHONE, name="Farmer")


@pytest.fixture
def buyer(db):
    return make_user(Role.BUYER, "accept-buyer@example.com", phone=BUYER_PHONE, name="Buyer")


@pytest.fixture
def second_buyer(db):
    return make_user(
        Role.BUYER,
        "accept-buyer2@example.com",
        phone=SECOND_BUYER_PHONE,
        name="Second Buyer",
    )


@pytest.fixture
def other_farmer(db):
    return make_user(
        Role.FARMER,
        "accept-farmer2@example.com",
        phone="9765432109",
        name="Other Farmer",
    )


@pytest.fixture
def third_party(db):
    return make_user(
        Role.BUYER,
        "accept-third@example.com",
        phone=THIRD_PARTY_PHONE,
        name="Third Party",
    )


def make_listing(user, commodity, *, quantity=Decimal("100"), price=Decimal("2500"), **extra):
    values = {
        "farmer": user,
        "commodity": commodity,
        "variety": "Local",
        "quantity_qtl": quantity,
        "asking_price": price,
        "state": "Keralam",
        "district": "Ernakulam",
        "available_from": timezone.localdate(),
        "notes": "Clean, packed produce",
    }
    values.update(extra)
    return Listing.objects.create(**values)


def login(client, user):
    client.force_login(user)
    return client


def listing_payload(onion, *, quantity="20", price="2500", **extra):
    payload = {
        "commodity": onion.slug,
        "commodity_query": onion.name,
        "variety": "Local",
        "quantity_qtl": quantity,
        "asking_price": price,
        "state": "Keralam",
        "district": "Ernakulam",
        "available_from": timezone.localdate().isoformat(),
        "notes": "Packed in bags",
    }
    payload.update(extra)
    return payload


def post_offer(client, listing, *, price="2400", quantity="20", message=""):
    return client.post(
        reverse("marketplace:inquiry_create", args=[listing.pk]),
        {"offered_price": price, "quantity_qtl": quantity, "message": message},
    )


def query_count(client, url):
    with CaptureQueriesContext(connection) as captured:
        response = client.get(url)
    assert response.status_code == 200
    return len(captured.captured_queries)


# --------------------------------------------------------------------------- 1
@pytest.mark.django_db
def test_01_only_farmers_can_create_listings(farmer, buyer, onion, recorded_price):
    url = reverse("marketplace:listing_new")

    anonymous = Client().get(url)
    assert anonymous.status_code == 302
    assert anonymous.url.startswith(reverse("accounts:login"))
    assert f"next={url}" in anonymous.url

    buyer_client = login(Client(), buyer)
    assert buyer_client.get(url).status_code == 403
    assert buyer_client.post(url, listing_payload(onion)).status_code == 403
    assert not Listing.objects.exists()

    assert login(Client(), farmer).get(url).status_code == 200


# --------------------------------------------------------------------------- 2
@pytest.mark.django_db
def test_02_only_owner_can_edit_sell_and_close(farmer, other_farmer, onion):
    listing = make_listing(farmer, onion)
    edit_url = reverse("marketplace:listing_edit", args=[listing.pk])
    sold_url = reverse("marketplace:listing_sold", args=[listing.pk])
    close_url = reverse("marketplace:listing_close", args=[listing.pk])

    stranger = login(Client(), other_farmer)
    assert stranger.get(edit_url).status_code == 404
    assert stranger.post(edit_url, listing_payload(onion)).status_code == 404
    assert stranger.post(sold_url).status_code == 404
    assert stranger.post(close_url).status_code == 404

    listing.refresh_from_db()
    assert listing.farmer == farmer
    assert listing.status == ListingStatus.OPEN
    assert listing.variety == "Local"

    owner = login(Client(), farmer)
    assert owner.post(edit_url, listing_payload(onion, variety="Owner edit")).status_code == 302
    assert owner.post(sold_url).status_code == 302
    listing.refresh_from_db()
    assert listing.variety == "Owner edit"
    assert listing.status == ListingStatus.SOLD

    another = make_listing(farmer, onion)
    assert owner.post(reverse("marketplace:listing_close", args=[another.pk])).status_code == 302
    another.refresh_from_db()
    assert another.status == ListingStatus.EXPIRED


# --------------------------------------------------------------------------- 3
@pytest.mark.django_db
def test_03_amount_bounds_and_offer_quantity_are_enforced(
    farmer, buyer, onion, recorded_price
):
    create_url = reverse("marketplace:listing_new")
    farmer_client = login(Client(), farmer)

    bad_listings = [
        ("0", "2500", "Quantity must be at least"),
        ("-5", "2500", "Quantity must be at least"),
        ("20", "0", "Asking price must be more than zero"),
        ("20", "-5", "Asking price must be more than zero"),
        ("100000000", "2500", "Quantity cannot be more than"),
        ("20", "10000000000", "Enter a smaller asking price"),
    ]
    for quantity, price, expected_error in bad_listings:
        response = farmer_client.post(
            create_url, listing_payload(onion, quantity=quantity, price=price)
        )
        assert response.status_code == 200
        assert expected_error in response.content.decode()
    assert not Listing.objects.exists()

    listing = make_listing(farmer, onion, quantity=Decimal("100"))
    buyer_client = login(Client(), buyer)
    bad_offers = [
        ("0", "20", "Offer price must be more than zero"),
        ("-5", "20", "Offer price must be more than zero"),
        ("2400", "0", "Quantity must be at least"),
        ("2400", "-5", "Quantity must be at least"),
        ("99999999999", "20", "Enter a smaller offer price"),
        ("2400", "101", "Only 100.00 quintals are available"),
    ]
    for price, quantity, expected_error in bad_offers:
        response = post_offer(buyer_client, listing, price=price, quantity=quantity)
        assert response.status_code == 200
        assert expected_error in response.content.decode()
    assert not Inquiry.objects.exists()


# --------------------------------------------------------------------------- 4
@pytest.mark.django_db
def test_04_offer_role_ownership_and_duplicate_pending_rules(farmer, buyer, onion):
    listing = make_listing(farmer, onion)
    own_listing = make_listing(buyer, onion)

    assert login(Client(), farmer).post(
        reverse("marketplace:inquiry_create", args=[listing.pk]), {}
    ).status_code == 403

    buyer_client = login(Client(), buyer)
    own_attempt = post_offer(buyer_client, own_listing)
    assert own_attempt.status_code == 200
    assert any(
        "your own listing" in error
        for error in own_attempt.context["offer_form"].non_field_errors()
    )
    assert not Inquiry.objects.exists()

    sent = post_offer(buyer_client, listing)
    assert sent.status_code == 302
    assert Inquiry.objects.count() == 1

    duplicate = post_offer(buyer_client, listing)
    assert duplicate.status_code == 200
    assert any(
        "already have a pending offer" in error
        for error in duplicate.context["offer_form"].non_field_errors()
    )
    assert Inquiry.objects.count() == 1


# --------------------------------------------------------------------------- 5
@pytest.mark.django_db
def test_05_phone_privacy_before_after_acceptance_and_third_parties(
    farmer, buyer, third_party, onion
):
    listing = make_listing(farmer, onion)
    detail_url = reverse("marketplace:listing_detail", args=[listing.pk])
    dashboard_url = reverse("accounts:dashboard")

    farmer_client = login(Client(), farmer)
    buyer_client = login(Client(), buyer)
    third_client = login(Client(), third_party)

    for client in (Client(), farmer_client, buyer_client, third_client):
        html = client.get(detail_url).content.decode()
        assert FARMER_PHONE not in html
        assert BUYER_PHONE not in html

    inquiry = services.create_inquiry(
        buyer=buyer,
        listing=listing,
        offered_price=Decimal("2450"),
        quantity_qtl=Decimal("20"),
    )
    assert services.visible_counterparty_phone(inquiry, farmer) == ""
    assert services.visible_counterparty_phone(inquiry, buyer) == ""
    assert BUYER_PHONE not in farmer_client.get(dashboard_url + "?tab=offers").content.decode()
    assert FARMER_PHONE not in buyer_client.get(dashboard_url).content.decode()
    assert BUYER_PHONE not in farmer_client.get(detail_url).content.decode()

    services.respond_to_inquiry(inquiry, actor=farmer, accept=True)
    assert services.visible_counterparty_phone(inquiry, farmer) == BUYER_PHONE
    assert services.visible_counterparty_phone(inquiry, buyer) == FARMER_PHONE
    assert services.visible_counterparty_phone(inquiry, third_party) == ""

    farmer_html = farmer_client.get(dashboard_url + "?tab=offers").content.decode()
    buyer_html = buyer_client.get(dashboard_url).content.decode()
    assert BUYER_PHONE in farmer_html
    assert f"tel:{BUYER_PHONE}" in farmer_html
    assert FARMER_PHONE in buyer_html
    assert f"tel:{FARMER_PHONE}" in buyer_html
    assert BUYER_PHONE in farmer_client.get(detail_url).content.decode()

    for html in (
        third_client.get(dashboard_url).content.decode(),
        third_client.get(detail_url).content.decode(),
    ):
        assert FARMER_PHONE not in html
        assert BUYER_PHONE not in html


# --------------------------------------------------------------------------- 6
@pytest.mark.django_db
def test_06_reference_hint_presence_neutral_and_25_percent_warning(onion, recorded_price):
    url = reverse("marketplace:reference_price")
    params = {"commodity": onion.slug, "state": "Keralam"}

    present = Client().get(url, {**params, "asking_price": "2100"}).content.decode()
    assert "Today's reference price" in present
    assert "₹2000.00" in present
    assert "5.0% above" in present
    assert "double-check" not in present

    neutral = Client().get(
        url, {**params, "state": "Unknown State", "asking_price": "2100"}
    ).content.decode()
    assert "No recorded price" in neutral
    assert "no benchmark to show" in neutral
    assert "₹2000.00" not in neutral

    above = Client().get(url, {**params, "asking_price": "2600"}).content.decode()
    below = Client().get(url, {**params, "asking_price": "1400"}).content.decode()
    assert "30.0% above" in above and "double-check" in above
    assert "30.0% below" in below and "double-check" in below

    exact = Client().get(url, {**params, "asking_price": "2500"}).content.decode()
    assert "25.0% above" in exact
    assert "double-check" not in exact


# --------------------------------------------------------------------------- 7
@pytest.mark.django_db
def test_07_notifications_reach_only_the_intended_user(
    farmer, buyer, second_buyer, third_party, onion
):
    first_listing = make_listing(farmer, onion)
    second_listing = make_listing(farmer, onion)
    first = services.create_inquiry(
        buyer=buyer,
        listing=first_listing,
        offered_price=Decimal("2500"),
        quantity_qtl=Decimal("10"),
    )
    second = services.create_inquiry(
        buyer=second_buyer,
        listing=second_listing,
        offered_price=Decimal("2400"),
        quantity_qtl=Decimal("10"),
    )

    assert Notification.objects.filter(user=farmer).count() == 2
    assert not Notification.objects.filter(user=buyer).exists()
    assert not Notification.objects.filter(user=second_buyer).exists()

    services.respond_to_inquiry(first, actor=farmer, accept=True)
    accepted = Notification.objects.get(user=buyer)
    assert "was accepted" in accepted.message
    assert not Notification.objects.filter(
        user=second_buyer, message__contains="was accepted"
    ).exists()

    services.respond_to_inquiry(second, actor=farmer, accept=False)
    rejected = Notification.objects.get(user=second_buyer)
    assert "did not accept" in rejected.message
    assert not Notification.objects.filter(
        user=buyer, message__contains="did not accept"
    ).exists()
    assert not Notification.objects.filter(user=third_party).exists()
    assert Notification.objects.filter(user=farmer).count() == 2


# --------------------------------------------------------------------------- 8
@pytest.mark.django_db
def test_08_market_filters_and_htmx_partial(farmer, onion):
    wheat = Commodity.objects.create(name="Wheat")
    local = make_listing(farmer, onion, price=Decimal("2500"))
    costly = make_listing(
        farmer, onion, price=Decimal("3000"), state="Karnataka", district="Bengaluru"
    )
    other_commodity = make_listing(farmer, wheat, price=Decimal("1800"))
    url = reverse("marketplace:listings")

    full = Client().get(url)
    assert full.status_code == 200
    assert "<!DOCTYPE html>" in full.content.decode()
    assert "marketplace/listings.html" in [template.name for template in full.templates]

    def ids(params):
        response = Client().get(url, params, headers={"HX-Request": "true"})
        html = response.content.decode()
        assert response.status_code == 200
        assert "<!DOCTYPE html>" not in html
        assert "<html" not in html.lower()
        assert "<body" not in html.lower()
        assert "marketplace/_list.html" in [template.name for template in response.templates]
        return {item.pk for item in response.context["listings"]}

    assert ids({"commodity": onion.slug}) == {local.pk, costly.pk}
    assert ids({"state": "Keralam"}) == {local.pk, other_commodity.pk}
    assert ids({"min_price": "2600", "max_price": "3100"}) == {costly.pk}
    assert ids({"commodity": onion.slug, "state": "Karnataka"}) == {costly.pk}


# --------------------------------------------------------------------------- 9
@pytest.mark.django_db
def test_09_expire_command_uses_a_30_day_cutoff(farmer, onion):
    expired_open = make_listing(farmer, onion)
    expired_reserved = make_listing(farmer, onion, status=ListingStatus.RESERVED)
    boundary = make_listing(farmer, onion)
    recent = make_listing(farmer, onion)
    sold = make_listing(farmer, onion, status=ListingStatus.SOLD)

    for listing in (expired_open, expired_reserved):
        Listing.objects.filter(pk=listing.pk).update(
            created_at=timezone.now() - timedelta(days=31)
        )
    Listing.objects.filter(pk=boundary.pk).update(
        created_at=timezone.now() - timedelta(days=30)
    )
    Listing.objects.filter(pk=recent.pk).update(
        created_at=timezone.now() - timedelta(days=29)
    )

    call_command("expire_listings")
    for listing, expected in (
        (expired_open, ListingStatus.EXPIRED),
        (expired_reserved, ListingStatus.EXPIRED),
        (boundary, ListingStatus.OPEN),
        (recent, ListingStatus.OPEN),
        (sold, ListingStatus.SOLD),
    ):
        listing.refresh_from_db()
        assert listing.status == expected


# -------------------------------------------------------------------------- 10
@pytest.mark.django_db
def test_10_market_and_dashboard_query_counts_are_constant(
    farmer, buyer, second_buyer, onion
):
    first_listing = make_listing(farmer, onion)
    services.create_inquiry(
        buyer=buyer,
        listing=first_listing,
        offered_price=Decimal("2400"),
        quantity_qtl=Decimal("10"),
    )
    public_client = Client()
    farmer_client = login(Client(), farmer)
    buyer_client = login(Client(), buyer)
    market_url = reverse("marketplace:listings")
    farmer_url = reverse("accounts:dashboard") + "?tab=listings"
    buyer_url = reverse("accounts:dashboard")

    baseline = {
        "market": query_count(public_client, market_url),
        "farmer": query_count(farmer_client, farmer_url),
        "buyer": query_count(buyer_client, buyer_url),
    }

    for _ in range(12):
        listing = make_listing(farmer, onion)
        services.create_inquiry(
            buyer=buyer,
            listing=listing,
            offered_price=Decimal("2450"),
            quantity_qtl=Decimal("5"),
        )

    assert Listing.objects.count() == 13
    assert Inquiry.objects.count() == 13
    assert query_count(public_client, market_url) == baseline["market"]
    assert query_count(farmer_client, farmer_url) == baseline["farmer"]
    assert query_count(buyer_client, buyer_url) == baseline["buyer"]
