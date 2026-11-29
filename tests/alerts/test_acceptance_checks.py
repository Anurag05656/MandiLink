"""Explicit Phase 7 acceptance checks (one test per reported item)."""

from __future__ import annotations

import struct
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Role
from apps.accounts.services import create_account
from apps.alerts import services
from apps.alerts.models import AlertCondition, Notification, PriceAlert
from apps.prices.models import Commodity, Market, PriceRecord, SourceChoices, SyncStatus
from apps.prices.services import sync as sync_module

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "qa_screenshots" / "phase7"
PASSWORD = "Acceptance!2026#Safe"


@pytest.fixture(autouse=True)
def empty_mailbox():
    mail.outbox.clear()


@pytest.fixture
def owner(db):
    return _user("accept-owner@example.com", "9811111111", "Owner")


@pytest.fixture
def stranger(db):
    return _user("accept-stranger@example.com", "9822222222", "Stranger")


@pytest.fixture
def onion(db):
    return Commodity.objects.create(name="Onion")


@pytest.fixture
def market(db):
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


def sign_in(client: Client, user):
    client.force_login(user)
    return client


def price(commodity, market, modal, *, day=None):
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


def alert(user, commodity, *, threshold, condition=AlertCondition.ABOVE, **scope):
    return services.create_alert(
        user=user,
        commodity=commodity,
        threshold=Decimal(threshold),
        condition=condition,
        **scope,
    )


def post_payload(commodity, *, threshold="4321", condition=AlertCondition.ABOVE):
    return {
        "commodity": commodity.pk,
        "state": "",
        "market": "",
        "condition": condition,
        "threshold": threshold,
    }


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} is not a PNG"
    return struct.unpack(">II", data[16:24])


# ------------------------------------------------------------------------ 1
@pytest.mark.django_db
def test_01_crud_owner_and_eleventh_active_rejected(owner, stranger, onion):
    client = sign_in(Client(), owner)
    url = reverse("alerts:manage")

    created = client.post(url, post_payload(onion))
    assert created.status_code == 302
    mine = PriceAlert.objects.get()
    assert mine.user == owner

    stranger_client = sign_in(Client(), stranger)
    assert stranger_client.post(
        reverse("alerts:alert_toggle", args=[mine.pk])
    ).status_code == 404
    assert stranger_client.post(
        reverse("alerts:alert_delete", args=[mine.pk])
    ).status_code == 404
    assert "4321.00" not in stranger_client.get(url).content.decode()

    assert client.post(reverse("alerts:alert_toggle", args=[mine.pk])).status_code == 302
    mine.refresh_from_db()
    assert not mine.is_active
    assert client.post(reverse("alerts:alert_toggle", args=[mine.pk])).status_code == 302
    mine.refresh_from_db()
    assert mine.is_active

    for index in range(services.MAX_ACTIVE_ALERTS - 1):
        alert(owner, onion, threshold=str(2600 + index))
    blocked = client.post(url, post_payload(onion, threshold="9999"))
    assert blocked.status_code == 200
    assert "at most 10 active alerts" in blocked.content.decode()
    assert PriceAlert.objects.filter(user=owner, is_active=True).count() == 10

    assert client.post(reverse("alerts:alert_delete", args=[mine.pk])).status_code == 302
    assert not PriceAlert.objects.filter(pk=mine.pk).exists()


# ------------------------------------------------------------------------ 2
@pytest.mark.django_db
def test_above_and_below_strict_boundaries(owner, onion, market):
    price(onion, market, Decimal("2000"))

    above_lower = alert(owner, onion, market=market, threshold="1999")
    above_equal = alert(owner, onion, market=market, threshold="2000")
    above_higher = alert(owner, onion, market=market, threshold="2001")
    below_higher = alert(
        owner, onion, market=market, threshold="2001", condition=AlertCondition.BELOW
    )
    below_equal = alert(
        owner, onion, market=market, threshold="2000", condition=AlertCondition.BELOW
    )
    below_lower = alert(
        owner, onion, market=market, threshold="1999", condition=AlertCondition.BELOW
    )

    assert services.evaluate_alerts() == 2

    fired = {above_lower.pk, below_higher.pk}
    for candidate in (
        above_lower, above_equal, above_higher,
        below_higher, below_equal, below_lower,
    ):
        candidate.refresh_from_db()
        assert (candidate.last_triggered_at is not None) == (candidate.pk in fired)


# ------------------------------------------------------------------------ 3
@pytest.mark.django_db
def test_scope_series_use_known_numbers(owner, onion):
    kerala_a = Market.objects.create(
        state="Keralam", district="Ernakulam", name="Ernakulam APMC"
    )
    kerala_b = Market.objects.create(
        state="Keralam", district="Kozhikode", name="Kozhikode Market"
    )
    karnataka = Market.objects.create(
        state="Karnataka", district="Bengaluru", name="Bengaluru APMC"
    )
    price(onion, kerala_a, Decimal("2000"))
    price(onion, kerala_b, Decimal("2200"))
    price(onion, karnataka, Decimal("2400"))

    market_alert = alert(owner, onion, market=kerala_a, threshold="1900")
    state_alert = alert(owner, onion, state="Keralam", threshold="2050")
    national_alert = alert(
        owner, onion, threshold="2300", condition=AlertCondition.BELOW
    )

    assert services.latest_modal_price(market_alert)[0] == Decimal("2000.00")
    assert services.latest_modal_price(state_alert)[0] == Decimal("2100.00")
    assert services.latest_modal_price(national_alert)[0] == Decimal("2200.00")
    assert services.evaluate_alerts() == 3

    messages = [n.message for n in Notification.objects.filter(user=owner)]
    assert any("Ernakulam APMC" in message and "₹2000.00" in message for message in messages)
    assert any("Keralam" in message and "₹2100.00" in message for message in messages)
    assert any("All India" in message and "₹2200.00" in message for message in messages)


# ------------------------------------------------------------------------ 4
@pytest.mark.django_db
def test_cooldown_blocks_23h_and_allows_after_25h(owner, onion, market):
    price(onion, market, Decimal("2000"))
    watched = alert(owner, onion, market=market, threshold="1900")
    now = timezone.now()

    PriceAlert.objects.filter(pk=watched.pk).update(
        last_triggered_at=now - timedelta(hours=23)
    )
    assert services.evaluate_alerts(now=now) == 0
    assert not Notification.objects.exists()

    PriceAlert.objects.filter(pk=watched.pk).update(
        last_triggered_at=now - timedelta(hours=25)
    )
    assert services.evaluate_alerts(now=now) == 1
    watched.refresh_from_db()
    assert watched.last_triggered_at == now
    assert Notification.objects.count() == 1


# ------------------------------------------------------------------------ 5
@pytest.mark.django_db
def test_trigger_creates_notification_and_email_for_right_user(
    owner, stranger, onion, market
):
    price(onion, market, Decimal("2000"))
    alert(owner, onion, market=market, threshold="1900")

    assert services.evaluate_alerts() == 1
    notice = Notification.objects.get()
    assert notice.user == owner
    assert "Onion" in notice.message
    assert notice.url == f"{reverse('explorer:detail', args=[onion.slug])}?state=Keralam"

    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [owner.email]
    assert "Onion" in mail.outbox[0].subject
    assert not Notification.objects.filter(user=stranger).exists()


# ------------------------------------------------------------------------ 6
@pytest.mark.django_db
def test_sync_calls_evaluate_and_isolates_evaluation_failure(monkeypatch, db):
    calls = []
    monkeypatch.setattr(sync_module, "evaluate_alerts", lambda: calls.append(1) or 0)
    raw = {
        "state": "Keralam",
        "district": "Ernakulam",
        "market": "Ernakulam APMC",
        "commodity": "Onion",
        "variety": "",
        "grade": "",
        "arrival_date": timezone.localdate().strftime("%d/%m/%Y"),
        "min_price": 1800,
        "max_price": 2200,
        "modal_price": 2000,
    }

    class FakeClient:
        def iter_records(self, **kwargs):
            return iter([raw])

    first = sync_module.run_sync(client=FakeClient())
    assert first.status == SyncStatus.SUCCESS
    assert first.rows_created == 1
    assert calls == [1]

    def explode():
        calls.append(1)
        raise RuntimeError("alert engine unavailable")

    monkeypatch.setattr(sync_module, "evaluate_alerts", explode)
    second = sync_module.run_sync(client=FakeClient())
    assert second.status == SyncStatus.SUCCESS
    assert second.error == ""
    assert second.rows_updated == 1
    assert calls == [1, 1]


# ------------------------------------------------------------------------ 7
@pytest.mark.django_db
def test_bell_count_mark_all_read_and_private_notifications(owner, stranger):
    for index in range(6):
        services.notify(user=owner, message=f"Owner note {index}", url="/alerts/")
    for index in range(2):
        services.notify(user=stranger, message=f"Stranger secret {index}")

    bell = sign_in(Client(), owner).get(reverse("alerts:bell"))
    html = bell.content.decode()
    assert bell.context["bell_unread_count"] == 6
    assert "Owner note 5" in html
    assert "Owner note 0" not in html
    assert "Stranger secret" not in html
    assert "Notifications, 6 unread" in sign_in(Client(), owner).get("/").content.decode()

    full = sign_in(Client(), owner).get(reverse("alerts:notifications"))
    assert "Owner note 0" in full.content.decode()
    assert "Stranger secret" not in full.content.decode()

    marked = sign_in(Client(), owner).post(
        reverse("alerts:notifications_read_all"), {"next": "/alerts/"}
    )
    assert marked.url == "/alerts/"
    assert Notification.objects.filter(user=owner, is_read=False).count() == 0
    assert Notification.objects.filter(user=stranger, is_read=False).count() == 2
    assert "no unread messages" in sign_in(Client(), owner).get(
        reverse("alerts:bell")
    ).content.decode()


# ------------------------------------------------------------------------ 8
@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("alerts_375.png", (375, 900)),
        ("alerts_1280.png", (1280, 900)),
        ("bell_375.png", (375, 900)),
        ("bell_1280.png", (1280, 900)),
    ],
)
def test_responsive_screenshots_exist_at_both_widths(name, expected):
    path = SHOTS / name
    assert path.is_file(), f"Missing screenshot: {path}"
    assert path.stat().st_size > 5_000, f"{name} looks empty"
    assert png_size(path) == expected

