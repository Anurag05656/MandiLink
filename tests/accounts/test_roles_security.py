"""Role guards, profile ownership and verified-buyer display."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import Client, RequestFactory
from django.urls import reverse
from django.views.generic import View

from apps.accounts import views
from apps.accounts.decorators import (
    BuyerRequiredMixin,
    FarmerRequiredMixin,
    buyer_required,
    farmer_required,
)
from apps.accounts.models import Role
from apps.accounts.services import create_account

PASSWORD = "MandiLink!2026#Safe"


@pytest.fixture(autouse=True)
def locations(monkeypatch):
    monkeypatch.setattr(views, "distinct_states", lambda: ["Keralam"])
    monkeypatch.setattr(
        views,
        "districts_for",
        lambda state: ["Ernakulam"] if state else [],
    )


def make_user(role: str, email: str, **extra):
    values = {
        "role": role,
        "name": f"{role.title()} User",
        "email": email,
        "phone": "9876543210",
        "state": "Keralam",
        "district": "Ernakulam",
        "village": "Test Village",
        "business_name": "Test Traders",
        "password": PASSWORD,
    }
    values.update(extra)
    return create_account(**values)[0]


@pytest.mark.django_db
def test_farmer_required_blocks_buyers_and_anonymous_users():
    farmer = make_user(Role.FARMER, "farmer@example.com")
    buyer = make_user(Role.BUYER, "buyer@example.com")

    @farmer_required
    def farmer_only(request):
        return HttpResponse("farmer ok")

    factory = RequestFactory()

    allowed = factory.get("/farmer-only/")
    allowed.user = farmer
    assert farmer_only(allowed).content == b"farmer ok"

    denied = factory.get("/farmer-only/")
    denied.user = buyer
    response = farmer_only(denied)
    assert response.status_code == 403
    assert "for your account" in response.content.decode()
    assert "for farmer accounts" in response.content.decode()

    anonymous = factory.get("/farmer-only/")
    anonymous.user = AnonymousUser()
    redirect = farmer_only(anonymous)
    assert redirect.status_code == 302
    assert redirect.url.startswith("/accounts/login/")
    assert "next=/farmer-only/" in redirect.url


@pytest.mark.django_db
def test_buyer_required_blocks_farmers():
    farmer = make_user(Role.FARMER, "farmer@example.com")
    buyer = make_user(Role.BUYER, "buyer@example.com")

    @buyer_required
    def buyer_only(request):
        return HttpResponse("buyer ok")

    factory = RequestFactory()
    allowed = factory.get("/buyer-only/")
    allowed.user = buyer
    assert buyer_only(allowed).content == b"buyer ok"

    denied = factory.get("/buyer-only/")
    denied.user = farmer
    response = buyer_only(denied)
    assert response.status_code == 403
    assert "for buyer accounts" in response.content.decode()


@pytest.mark.django_db
def test_role_mixins_match_the_function_decorators():
    farmer = make_user(Role.FARMER, "farmer@example.com")
    buyer = make_user(Role.BUYER, "buyer@example.com")

    class FarmerView(FarmerRequiredMixin, View):
        def get(self, request):
            return HttpResponse("farmer ok")

    class BuyerView(BuyerRequiredMixin, View):
        def get(self, request):
            return HttpResponse("buyer ok")

    factory = RequestFactory()
    request = factory.get("/guarded/")
    request.user = buyer
    assert FarmerView.as_view()(request).status_code == 403

    request = factory.get("/guarded/")
    request.user = farmer
    assert BuyerView.as_view()(request).status_code == 403


@pytest.mark.django_db
def test_user_cannot_edit_another_users_profile():
    first = make_user(Role.FARMER, "first@example.com")
    second = make_user(
        Role.BUYER, "second@example.com", business_name="Second Traders"
    )
    client = Client()
    client.force_login(first)

    assert client.get(f"/me/profile/{second.pk}/").status_code == 404

    response = client.post(
        reverse("accounts:profile"),
        {
            # A forged target id must not let one user edit someone else's profile.
            "user_id": str(second.pk),
            "profile_id": str(second.profile.pk),
            "name": "First User",
            "email": "second@example.com",
            "phone": "9876543210",
            "state": "Keralam",
            "district": "Ernakulam",
            "village": "Changed Village",
            "business_name": "",
            "language": "en",
        },
    )

    assert response.status_code == 200
    assert "already exists" in response.content.decode()

    second.refresh_from_db()
    second.profile.refresh_from_db()
    assert second.profile.business_name == "Second Traders"
    assert second.profile.village == ""  # buyers never store a village
    assert second.email == "second@example.com"
    assert second.first_name == "Buyer User"


@pytest.mark.django_db
def test_profile_page_updates_language_and_role_specific_details():
    user = make_user(Role.FARMER, "profile@example.com")
    client = Client()
    client.force_login(user)

    response = client.post(
        reverse("accounts:profile"),
        {
            "name": "Renamed User",
            "email": "profile@example.com",
            "phone": "9123456789",
            "state": "Keralam",
            "district": "Ernakulam",
            "village": "New Village",
            "business_name": "Ignored Traders",
            "language": "hi",
        },
    )

    assert response.status_code == 302
    assert response.url == reverse("accounts:profile")
    user.refresh_from_db()
    user.profile.refresh_from_db()
    assert user.first_name == "Renamed User"
    assert user.profile.phone == "9123456789"
    assert user.profile.village == "New Village"
    assert user.profile.business_name == ""
    assert user.profile.language == "hi"


@pytest.mark.django_db
def test_buyers_start_unverified_and_admin_can_verify():
    user = make_user(Role.BUYER, "verify@example.com")
    assert user.profile.is_verified is False

    user.profile.is_verified = True
    user.profile.save(update_fields=["is_verified"])
    user.profile.refresh_from_db()
    assert user.profile.is_verified is True

    client = Client()
    client.force_login(user)
    body = client.get(reverse("accounts:dashboard")).content.decode()
    assert "Verified" in body
