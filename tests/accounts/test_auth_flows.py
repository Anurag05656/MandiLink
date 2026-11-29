"""Account creation, login/logout, throttles and password recovery."""

from __future__ import annotations

import re
from smtplib import SMTPException

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from apps.accounts import services, throttles, views
from apps.accounts.forms import (
    CURRENT_PASSWORD_ERROR,
    INPUT_CLASS,
    PASSWORD_HELP,
    SignupForm,
    StyledSetPasswordForm,
)
from apps.accounts.models import Role
from apps.accounts.services import create_account

PASSWORD = "MandiLink!2026#Safe"
NEW_PASSWORD = "FreshMandi!2027#Safe"


def _input_tag(html: str, field_id: str) -> str:
    match = re.search(rf'<input[^>]*\bid="{re.escape(field_id)}"[^>]*>', html)
    assert match, field_id
    return match.group(0)


@pytest.fixture(autouse=True)
def clean_state():
    cache.clear()
    mail.outbox.clear()
    yield
    cache.clear()
    mail.outbox.clear()


@pytest.fixture
def locations(monkeypatch):
    """Use a small, deterministic state/district pair without seeding prices."""
    monkeypatch.setattr(views, "distinct_states", lambda: ["Keralam"])
    monkeypatch.setattr(
        views,
        "districts_for",
        lambda state: ["Ernakulam"] if state else [],
    )


def payload(role: str, email: str, **overrides) -> dict[str, str]:
    data = {
        "role": role,
        "name": "Test User",
        "email": email,
        "phone": "9876543210",
        "state": "Keralam",
        "district": "Ernakulam",
        "village": "Test Village",
        "business_name": "Test Traders",
        "password": PASSWORD,
        "password2": PASSWORD,
    }
    data.update(overrides)
    return data


@pytest.mark.django_db
def test_signup_has_segmented_role_control_and_dependent_districts(locations, client):
    body = client.get(reverse("accounts:signup")).content.decode()

    assert 'role="radiogroup"' in body
    assert 'value="farmer"' in body
    assert 'value="buyer"' in body
    assert 'hx-get="/accounts/_districts/"' in body
    assert 'id="id_district"' in body
    assert str(PASSWORD_HELP) in body

    districts = client.get(reverse("accounts:districts"), {"state": "Keralam"})
    assert districts.status_code == 200
    assert "Ernakulam" in districts.content.decode()


@pytest.mark.django_db
def test_signup_creates_farmer_and_buyer_with_correct_role(locations):
    for role, email in ((Role.FARMER, "farmer@example.com"), (Role.BUYER, "buyer@example.com")):
        client = Client()
        response = client.post(reverse("accounts:signup"), payload(role, email))

        assert response.status_code == 302
        assert response.url == "/me/"
        user = get_user_model().objects.get(email=email)
        assert user.username == email
        assert user.get_full_name() == "Test User"
        assert user.check_password(PASSWORD)
        assert user.profile.role == role
        assert user.profile.is_verified is False
        if role == Role.FARMER:
            assert user.profile.village == "Test Village"
            assert user.profile.business_name == ""
        else:
            assert user.profile.business_name == "Test Traders"
            assert user.profile.village == ""


@pytest.mark.django_db
def test_create_account_is_atomic(monkeypatch):
    def boom(**kwargs):
        raise RuntimeError("profile write failed")

    monkeypatch.setattr(services.Profile.objects, "create", boom)
    email = "rollback@example.com"

    with pytest.raises(RuntimeError, match="profile write failed"):
        create_account(
            role=Role.FARMER,
            name="Rollback User",
            email=email,
            phone="9876543210",
            state="Keralam",
            district="Ernakulam",
            village="Test Village",
            password=PASSWORD,
        )

    assert not get_user_model().objects.filter(username=email).exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "phone",
    ["987654321", "abcdefghij", "+919876543210", "98765432101"],
)
def test_invalid_indian_mobile_numbers_are_rejected(phone):
    form = SignupForm(
        data=payload(Role.FARMER, "phone@example.com", phone=phone),
        states=["Keralam"],
        districts=["Ernakulam"],
    )

    assert not form.is_valid()
    assert "10-digit Indian mobile number" in str(form.errors["phone"])


@pytest.mark.django_db
def test_duplicate_email_is_rejected(locations):
    client = Client()
    first = client.post(
        reverse("accounts:signup"), payload(Role.FARMER, "taken@example.com")
    )
    assert first.status_code == 302
    client.logout()

    duplicate = client.post(
        reverse("accounts:signup"),
        payload(Role.BUYER, "TAKEN@example.com", phone="9876543211"),
    )

    assert duplicate.status_code == 200
    assert "already exists" in duplicate.content.decode()
    assert get_user_model().objects.filter(email="taken@example.com").count() == 1


@pytest.mark.django_db
def test_login_logout_and_signup_redirect(locations):
    user, _ = create_account(
        role=Role.FARMER,
        name="Login User",
        email="login@example.com",
        phone="9876543210",
        state="Keralam",
        district="Ernakulam",
        village="Test Village",
        password=PASSWORD,
    )
    client = Client()

    login = client.post(
        reverse("accounts:login"),
        {"username": user.email.upper(), "password": PASSWORD},
    )
    assert login.status_code == 302
    assert login.url == "/me/"
    assert client.session["_auth_user_id"] == str(user.pk)

    assert client.get(reverse("accounts:signup")).url == "/me/"
    skipped = client.post(
        reverse("accounts:signup"), payload(Role.BUYER, "skip@example.com")
    )
    assert skipped.url == "/me/"
    assert not get_user_model().objects.filter(email="skip@example.com").exists()

    assert client.get(reverse("accounts:logout")).status_code == 405
    logout = client.post(reverse("accounts:logout"))
    assert logout.status_code == 302
    assert logout.url == "/"
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_sixth_failed_login_is_throttled_but_other_users_are_not():
    client = Client()
    data = {"username": "locked@example.com", "password": "wrong-password"}

    for _ in range(throttles.LOGIN_LIMIT):
        response = client.post(reverse("accounts:login"), data)
        assert response.status_code == 200

    blocked = client.post(reverse("accounts:login"), data)
    assert blocked.status_code == 200
    assert "Too many failed sign-in attempts" in blocked.content.decode()

    other = client.post(
        reverse("accounts:login"),
        {"username": "someone@example.com", "password": "wrong-password"},
    )
    assert other.status_code == 200
    assert "Too many failed sign-in attempts" not in other.content.decode()


@pytest.mark.django_db
def test_signup_throttle_limits_ten_attempts_per_ip(locations):
    client = Client()
    signup_url = reverse("accounts:signup")

    for index in range(throttles.SIGNUP_LIMIT):
        response = client.post(signup_url, payload(Role.FARMER, f"user{index}@example.com"))
        assert response.status_code == 302
        client.logout()

    blocked = client.post(signup_url, payload(Role.FARMER, "overflow@example.com"))
    assert blocked.status_code == 200
    assert "Too many accounts created" in blocked.content.decode()
    assert not get_user_model().objects.filter(email="overflow@example.com").exists()


@pytest.mark.django_db
def test_auth_inputs_use_the_same_site_input_style():
    client = Client()

    login_html = client.get(reverse("accounts:login")).content.decode()
    password_tag = _input_tag(login_html, "id_password")
    assert '<div class="mt-6">' in login_html
    assert 'class="mt-6 border-t border-line pt-5"' not in login_html
    assert INPUT_CLASS in _input_tag(login_html, "id_username")
    assert INPUT_CLASS in password_tag
    assert 'placeholder="Your password"' in password_tag
    assert str(PASSWORD_HELP) not in login_html
    assert "Use 8+ characters" not in login_html

    reset_html = client.get(reverse("accounts:password_reset")).content.decode()
    reset_tag = _input_tag(reset_html, "id_email")
    assert '<div class="mt-6">' in reset_html
    assert 'class="mt-6 border-t border-line pt-5"' not in reset_html
    assert INPUT_CLASS in reset_tag
    assert 'placeholder="you@example.com"' in reset_tag

    user = create_account(
        role=Role.FARMER,
        name="Style User",
        email="style@example.com",
        phone="9876543210",
        state="Keralam",
        district="Ernakulam",
        village="Test Village",
        password=PASSWORD,
    )
    client.force_login(user[0])
    change_html = client.get(reverse("accounts:password_change")).content.decode()
    for field_id in ("id_old_password", "id_new_password1", "id_new_password2"):
        assert INPUT_CLASS in _input_tag(change_html, field_id)

    confirm_form = StyledSetPasswordForm(get_user_model()())
    for name in ("new_password1", "new_password2"):
        assert INPUT_CLASS in confirm_form[name].as_widget()


@pytest.mark.django_db
def test_password_reset_sends_email_and_accepts_new_password():
    user, _ = create_account(
        role=Role.FARMER,
        name="Reset User",
        email="reset@example.com",
        phone="9876543210",
        state="Keralam",
        district="Ernakulam",
        village="Test Village",
        password=PASSWORD,
    )
    client = Client()

    # Django's test runner swaps the dev console backend for locmem, so the
    # sent message is available in mail.outbox.
    requested = client.post(reverse("accounts:password_reset"), {"email": user.email})
    assert requested.status_code == 302
    assert requested.url == "/accounts/password-reset/done/"
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [user.email]

    match = re.search(
        r"https?://testserver(/accounts/password-reset/[^/\s]+/[^/\s]+/)",
        mail.outbox[0].body,
    )
    assert match, mail.outbox[0].body
    link = match.group(1)

    reset_page = client.get(link, follow=True)
    reset_html = reset_page.content.decode()
    assert reset_page.status_code == 200
    assert "Choose a new password" in reset_html
    assert str(PASSWORD_HELP) in reset_html
    assert "too similar to your other personal information" not in reset_html
    assert "must contain at least 8 characters" not in reset_html
    confirm_url = reset_page.redirect_chain[-1][0]

    completed = client.post(
        confirm_url,
        {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD},
    )
    assert completed.status_code == 302
    assert completed.url == "/accounts/password-reset/complete/"

    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)
    assert not user.check_password(PASSWORD)


@pytest.mark.django_db
def test_password_reset_shows_friendly_error_when_smtp_fails(monkeypatch):
    user, _ = create_account(
        role=Role.FARMER,
        name="SMTP User",
        email="smtp@example.com",
        phone="9876543211",
        state="Keralam",
        district="Ernakulam",
        village="Test Village",
        password=PASSWORD,
    )

    def fail_send(self, *args, **kwargs):
        raise SMTPException("SMTP unavailable")

    monkeypatch.setattr(
        "django.core.mail.message.EmailMultiAlternatives.send", fail_send
    )

    response = Client().post(
        reverse("accounts:password_reset"), {"email": user.email}
    )

    assert response.status_code == 200
    assert "could not send the reset email" in response.content.decode().lower()


@pytest.mark.django_db
def test_password_change_requires_old_password_and_updates_hash():
    user, _ = create_account(
        role=Role.FARMER,
        name="Change User",
        email="change@example.com",
        phone="9876543210",
        state="Keralam",
        district="Ernakulam",
        village="Test Village",
        password=PASSWORD,
    )
    client = Client()
    client.force_login(user)

    wrong = client.post(
        reverse("accounts:password_change"),
        {
            "old_password": "not-the-password",
            "new_password1": NEW_PASSWORD,
            "new_password2": NEW_PASSWORD,
        },
    )
    assert wrong.status_code == 200
    assert "incorrect" in wrong.content.decode().lower()

    changed = client.post(
        reverse("accounts:password_change"),
        {
            "old_password": PASSWORD,
            "new_password1": NEW_PASSWORD,
            "new_password2": NEW_PASSWORD,
        },
    )
    assert changed.status_code == 302
    assert changed.url == reverse("accounts:profile")

    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)
    assert not user.check_password(PASSWORD)


@pytest.mark.django_db
def test_password_change_rejects_current_password_as_new():
    user, _ = create_account(
        role=Role.FARMER,
        name="Reuse User",
        email="reuse@example.com",
        phone="9876543210",
        state="Keralam",
        district="Ernakulam",
        village="Test Village",
        password=PASSWORD,
    )
    client = Client()
    client.force_login(user)

    response = client.post(
        reverse("accounts:password_change"),
        {
            "old_password": PASSWORD,
            "new_password1": PASSWORD,
            "new_password2": PASSWORD,
        },
    )

    assert response.status_code == 200
    assert str(CURRENT_PASSWORD_ERROR) in response.content.decode()
    user.refresh_from_db()
    assert user.check_password(PASSWORD)


@pytest.mark.django_db
def test_passwords_are_hashed_and_auth_forms_have_csrf_tokens():
    user, _ = create_account(
        role=Role.BUYER,
        name="Secure User",
        email="secure@example.com",
        phone="9876543210",
        state="Keralam",
        district="Ernakulam",
        business_name="Secure Traders",
        password=PASSWORD,
    )

    assert user.password != PASSWORD
    assert user.password.startswith(("pbkdf2_sha256$", "argon2"))

    client = Client()
    for url in (reverse("accounts:signup"), reverse("accounts:login")):
        assert 'name="csrfmiddlewaretoken"' in client.get(url).content.decode()

    strict_client = Client(enforce_csrf_checks=True)
    rejected_login = strict_client.post(
        reverse("accounts:login"), {"username": user.email, "password": PASSWORD}
    )
    assert rejected_login.status_code == 403
    rejected_signup = strict_client.post(
        reverse("accounts:signup"),
        payload(Role.FARMER, "csrf@example.com"),
    )
    assert rejected_signup.status_code == 403
    assert not get_user_model().objects.filter(email="csrf@example.com").exists()
