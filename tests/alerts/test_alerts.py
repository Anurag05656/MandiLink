"""Phase 7 verification: alert CRUD, evaluation, cooldown and notifications."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.conf import settings
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Role
from apps.accounts.services import create_account
from apps.alerts import services
from apps.alerts.models import AlertCondition, Notification, PriceAlert
from apps.prices.models import Commodity, Market, PriceRecord, SourceChoices
from apps.prices.services import sync as sync_module

PASSWORD = "Alerts!2026#Safe"


@pytest.fixture(autouse=True)
def clear_mailbox():
    mail.outbox.clear()


@pytest.fixture
def user(db):
    return _user("alert-user@example.com", "9876543210", "Alert User")


@pytest.fixture
def other_user(db):
    return _user("alert-other@example.com", "9123456789", "Other User")


@pytest.fixture
def onion(db):
    return Commodity.objects.create(name="Onion")


@pytest.fixture
def wheat(db):
    return Commodity.objects.create(name="Wheat")


@pytest.fixture
def kerala_market(db):
    return Market.objects.create(
        state="Keralam", district="Ernakulam", name="Ernakulam APMC"
    )


def _user(email: str, phone: str, name: str):
    return create_account(
        role=Role.FARMER,
        name=name,
        email=email,
        phone=phone,
        state="Keralam",
        district="Ernakulam",
        village="Village",
        password=PASSWORD,
    )[0]


def login(client: Client, user):
    client.force_login(user)
    return client


def make_price(commodity, market, modal, *, day=None):
    return PriceRecord.objects.create(
        commodity=commodity,
        market=market,
        variety="",
        grade="",
        arrival_date=day or timezone.localdate(),
        min_price=modal - Decimal("100"),
        max_price=modal + Decimal("100"),
        modal_price=modal,
        source=SourceChoices.API,
    )


def payload(commodity, *, threshold="2500", condition=AlertCondition.ABOVE, **extra):
    data = {
        "commodity": commodity.pk,
        "state": "Keralam",
        "market": "",
        "condition": condition,
        "threshold": threshold,
    }
    data.update(extra)
    return data


# ----------------------------------------------------------------------- pages
@pytest.mark.django_db
def test_manage_requires_login_and_only_lists_own_alerts(user, other_user, onion, wheat):
    mine = services.create_alert(
        user=user, commodity=onion, state="Keralam",
        condition=AlertCondition.ABOVE, threshold=Decimal("2500"),
    )
    theirs = services.create_alert(
        user=other_user, commodity=wheat, state="Keralam",
        condition=AlertCondition.BELOW, threshold=Decimal("7777.77"),
    )

    url = reverse("alerts:manage")
    anonymous = Client().get(url)
    assert anonymous.status_code == 302
    assert anonymous.url.startswith(reverse("accounts:login"))
    assert f"next={url}" in anonymous.url

    response = login(Client(), user).get(url)
    assert response.status_code == 200
    assert [alert.pk for alert in response.context["alerts"]] == [mine.pk]
    assert theirs.pk not in [alert.pk for alert in response.context["alerts"]]
    assert "7777.77" not in response.content.decode()


@pytest.mark.django_db
def test_commodity_shortcut_prefills_and_form_validates_threshold(
    user, onion, kerala_market
):
    make_price(onion, kerala_market, Decimal("2000"))

    detail = Client().get(
        reverse("explorer:detail", args=[onion.slug]), {"state": "Keralam"}
    )
    html = detail.content.decode()
    assert "/alerts/?commodity=onion" in html
    assert "state=Keralam" in html
    assert "Create alert" in html

    url = reverse("alerts:manage")
    client = login(Client(), user)
    initial = client.get(url, {"commodity": onion.slug, "state": "Keralam"})
    assert initial.context["form"].initial["commodity"] == onion.pk
    assert initial.context["form"].initial["state"] == "Keralam"

    for bad in ("0", "-5"):
        response = client.post(url, payload(onion, threshold=bad))
        assert response.status_code == 200
        assert "Threshold must be more than zero" in response.content.decode()
    assert not PriceAlert.objects.exists()

    created = client.post(
        url, payload(onion, threshold="2600", condition=AlertCondition.ABOVE)
    )
    assert created.status_code == 302
    alert = PriceAlert.objects.get()
    assert alert.user == user
    assert alert.commodity == onion
    assert alert.state == "Keralam"
    assert alert.threshold == Decimal("2600.00")
    assert alert.is_active


@pytest.mark.django_db
def test_market_options_partial_filters_by_state_and_commodity(
    user, onion, wheat, kerala_market
):
    other_market = Market.objects.create(
        state="Karnataka", district="Bengaluru", name="Bengaluru APMC"
    )
    make_price(onion, kerala_market, Decimal("2000"))
    make_price(onion, other_market, Decimal("2100"))
    make_price(wheat, kerala_market, Decimal("2300"))

    response = login(Client(), user).get(
        reverse("alerts:market_options"),
        {"commodity": onion.pk, "state": "Keralam", "market": kerala_market.pk},
    )
    html = response.content.decode()
    assert "<html" not in html.lower()
    assert "Ernakulam APMC" in html
    assert "Bengaluru APMC" not in html
    assert f'value="{kerala_market.pk}" selected' in html


# ------------------------------------------------------------------ validation
@pytest.mark.django_db
def test_active_alert_cap_is_enforced_on_create_and_activation(user, onion):
    for index in range(services.MAX_ACTIVE_ALERTS):
        services.create_alert(
            user=user, commodity=onion, state="Keralam",
            condition=AlertCondition.ABOVE, threshold=Decimal(1000 + index),
        )

    with pytest.raises(ValidationError, match="at most 10 active alerts"):
        services.create_alert(
            user=user, commodity=onion, state="",
            condition=AlertCondition.ABOVE, threshold=Decimal("999"),
        )

    client = login(Client(), user)
    blocked = client.post(reverse("alerts:manage"), payload(onion, threshold="5000"))
    assert blocked.status_code == 200
    assert "at most 10 active alerts" in blocked.content.decode()
    assert PriceAlert.objects.count() == services.MAX_ACTIVE_ALERTS

    paused = PriceAlert.objects.filter(user=user, is_active=True).first()
    services.toggle_alert(paused, actor=user)
    assert client.post(
        reverse("alerts:manage"), payload(onion, threshold="5000")
    ).status_code == 302
    assert PriceAlert.objects.filter(user=user, is_active=True).count() == 10

    with pytest.raises(ValidationError, match="at most 10 active alerts"):
        services.toggle_alert(paused, actor=user)


@pytest.mark.django_db
def test_only_owner_can_toggle_or_delete(user, other_user, onion):
    alert = services.create_alert(
        user=user, commodity=onion, state="",
        condition=AlertCondition.ABOVE, threshold=Decimal("2000"),
    )
    toggle = reverse("alerts:alert_toggle", args=[alert.pk])
    delete = reverse("alerts:alert_delete", args=[alert.pk])

    stranger = login(Client(), other_user)
    assert stranger.post(toggle).status_code == 404
    assert stranger.post(delete).status_code == 404

    owner = login(Client(), user)
    assert owner.post(toggle).status_code == 302
    alert.refresh_from_db()
    assert not alert.is_active
    assert owner.post(toggle).status_code == 302
    alert.refresh_from_db()
    assert alert.is_active
    assert owner.post(delete).status_code == 302
    assert not PriceAlert.objects.exists()


@pytest.mark.django_db
def test_service_rejects_non_positive_and_out_of_range_thresholds(user, onion):
    for bad in (Decimal("0"), Decimal("-1"), Decimal("10000000000")):
        with pytest.raises(ValidationError):
            services.create_alert(
                user=user, commodity=onion, state="",
                condition=AlertCondition.ABOVE, threshold=bad,
            )
    assert not PriceAlert.objects.exists()


# ------------------------------------------------------------------ evaluation
@pytest.mark.django_db
def test_evaluate_uses_market_state_and_national_scopes(user, onion):
    kerala_a = Market.objects.create(
        state="Keralam", district="Ernakulam", name="Ernakulam APMC"
    )
    kerala_b = Market.objects.create(
        state="Keralam", district="Kozhikode", name="Kozhikode Market"
    )
    karnataka = Market.objects.create(
        state="Karnataka", district="Bengaluru", name="Bengaluru APMC"
    )
    make_price(onion, kerala_a, Decimal("2000"))
    make_price(onion, kerala_b, Decimal("2200"))
    make_price(onion, karnataka, Decimal("2400"))

    market_alert = services.create_alert(
        user=user, commodity=onion, market=kerala_a,
        condition=AlertCondition.ABOVE, threshold=Decimal("1900"),
    )
    state_alert = services.create_alert(
        user=user, commodity=onion, state="Keralam",
        condition=AlertCondition.ABOVE, threshold=Decimal("2050"),
    )
    national_alert = services.create_alert(
        user=user, commodity=onion, state="",
        condition=AlertCondition.BELOW, threshold=Decimal("2300"),
    )
    boundary_alert = services.create_alert(
        user=user, commodity=onion, state="Keralam",
        condition=AlertCondition.ABOVE, threshold=Decimal("2200"),
    )
    inactive_alert = services.create_alert(
        user=user, commodity=onion, state="",
        condition=AlertCondition.ABOVE, threshold=Decimal("1000"),
    )
    services.toggle_alert(inactive_alert, actor=user)

    assert services.latest_modal_price(market_alert)[0] == Decimal("2000.00")
    assert services.latest_modal_price(state_alert)[0] == Decimal("2100.00")
    assert services.latest_modal_price(national_alert)[0] == Decimal("2200.00")

    now = timezone.now()
    assert services.evaluate_alerts(now=now) == 3

    fired = {market_alert, state_alert, national_alert}
    for alert in fired:
        alert.refresh_from_db()
        assert alert.last_triggered_at == now
    for alert in (boundary_alert, inactive_alert):
        alert.refresh_from_db()
        assert alert.last_triggered_at is None

    messages = list(Notification.objects.filter(user=user).values_list("message", flat=True))
    assert len(messages) == 3
    assert any("Ernakulam APMC" in message for message in messages)
    assert any("Keralam" in message for message in messages)
    assert any("All India" in message for message in messages)

    assert len(mail.outbox) == 3
    assert {message.to[0] for message in mail.outbox} == {user.email}
    assert all("MandiLink price alert" in message.subject for message in mail.outbox)


@pytest.mark.django_db
def test_evaluate_does_not_retrigger_within_24_hours(user, onion, kerala_market):
    make_price(onion, kerala_market, Decimal("2000"))
    alert = services.create_alert(
        user=user, commodity=onion, market=kerala_market,
        condition=AlertCondition.ABOVE, threshold=Decimal("1900"),
    )
    now = timezone.now()

    PriceAlert.objects.filter(pk=alert.pk).update(last_triggered_at=now - timedelta(hours=23))
    assert services.evaluate_alerts(now=now) == 0
    assert not Notification.objects.exists()
    assert not mail.outbox

    PriceAlert.objects.filter(pk=alert.pk).update(last_triggered_at=now - timedelta(hours=25))
    assert services.evaluate_alerts(now=now) == 1
    assert Notification.objects.count() == 1
    assert len(mail.outbox) == 1
    alert.refresh_from_db()
    assert alert.last_triggered_at == now


@pytest.mark.django_db
def test_successful_sync_evaluates_alerts_but_failure_and_dry_run_do_not(monkeypatch, db):
    calls = []
    monkeypatch.setattr(sync_module, "evaluate_alerts", lambda: calls.append(True) or 0)

    raw = {
        "state": "Keralam",
        "district": "Ernakulam",
        "market": "Ernakulam APMC",
        "commodity": "Onion",
        "variety": "",
        "grade": "",
        "arrival_date": "29/11/2026",
        "min_price": 1800,
        "max_price": 2200,
        "modal_price": 2000,
    }

    class FakeClient:
        def __init__(self, rows=None, error=None):
            self.rows = rows or []
            self.error = error

        def iter_records(self, **kwargs):
            if self.error:
                raise self.error
            return iter(self.rows)

    success = sync_module.run_sync(client=FakeClient([raw]))
    assert success.status == "success"
    assert calls == [1]

    dry = sync_module.run_sync(client=FakeClient([raw]), dry_run=True)
    assert dry.status == "success"
    assert calls == [1]

    failed = sync_module.run_sync(client=FakeClient(error=RuntimeError("boom")))
    assert failed.status == "failed"
    assert calls == [1]


# ---------------------------------------------------------------- notifications
@pytest.mark.django_db
def test_bell_shows_unread_count_last_five_and_mark_all_read(user, other_user):
    for index in range(6):
        services.notify(user=user, message=f"Message {index}", url="/alerts/")
    services.notify(user=other_user, message="Other person's secret")

    bell_url = reverse("alerts:bell")
    response = login(
        Client(), user
    ).get(bell_url, {"bell_id": "test-bell", "next": "/alerts/"})
    html = response.content.decode()
    assert response.context["bell_unread_count"] == 6
    assert 'id="test-bell-content"' in html
    assert "hx-trigger=" not in html
    assert "Message 5" in html
    assert "Message 0" not in html
    assert "Other person's secret" not in html
    assert "Mark all read" in html
    assert 'name="next" value="/alerts/"' in html
    assert "Notifications, 6 unread" in login(Client(), user).get("/").content.decode()

    full = login(Client(), user).get(reverse("alerts:notifications"))
    assert "Message 0" in full.content.decode()

    marked = login(Client(), user).post(
        reverse("alerts:notifications_read_all"), {"next": "/alerts/"}
    )
    assert marked.status_code == 302
    assert marked.url == "/alerts/"
    assert Notification.objects.filter(user=user, is_read=False).count() == 0
    assert Notification.objects.filter(user=other_user, is_read=False).count() == 1
    assert "no unread messages" in login(Client(), user).get(bell_url).content.decode()


@pytest.mark.django_db
def test_navbar_bell_polling_and_protected_notification_route(user):
    url = reverse("alerts:notifications")
    anonymous = Client().get(url)
    assert anonymous.status_code == 302
    assert f"next={url}" in anonymous.url

    home = Client().get("/")
    assert "/alerts/_bell/" not in home.content.decode()

    signed_in = login(Client(), user).get("/").content.decode()
    assert 'hx-trigger="load, every 60s"' in signed_in
    assert "next=" in signed_in
    assert "notification-bell-desktop" in signed_in
    assert "notification-bell-mobile" in signed_in
    assert 'href="/alerts/"' in signed_in
    assert 'href="/alerts/notifications/"' in signed_in


def test_email_backend_follows_env_configuration():
    # Django's test runner swaps EMAIL_BACKEND for locmem, so assert the resolved
    # configuration captured at settings-import time instead.
    config = getattr(settings, "EMAIL_CONFIG", {})
    if config.get("EMAIL_HOST"):
        assert config["EMAIL_BACKEND"] == (
            "django.core.mail.backends.smtp.EmailBackend"
        )
    else:
        assert config["EMAIL_BACKEND"] == (
            "django.core.mail.backends.console.EmailBackend"
        )
