"""Phase 1.1 verification of the prices models, migrations and admin."""

import datetime
import os
import re
import sqlite3
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils.text import slugify

from apps.prices.admin import PriceRecordAdmin, SyncLogAdmin
from apps.prices.models import MSP, Commodity, Market, PriceRecord, SourceChoices, SyncLog

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ADMIN_MODELS = (Commodity, Market, PriceRecord, MSP, SyncLog)


@pytest.fixture
def commodity(db):
    return Commodity.objects.create(name="Onion")


@pytest.fixture
def market(db):
    return Market.objects.create(state="Maharashtra", district="Nashik", name="Nashik APMC")


@pytest.fixture
def admin_client(client, db):
    user = get_user_model().objects.create_superuser(
        username="phase1-admin",
        email="admin@example.com",
        password="not-a-real-password",
    )
    client.force_login(user)
    return client


# ------------------------------------------------------------------ check 1
def test_commodity_name_is_unique(db):
    Commodity.objects.create(name="Onion")

    with pytest.raises(IntegrityError), transaction.atomic():
        Commodity.objects.create(name="Onion")


def test_commodity_slugs_are_unique_and_url_safe(db):
    first = Commodity.objects.create(name="Bajra (Pearl Millet)")
    second = Commodity.objects.create(name="Bajra-Pearl-Millet")

    assert first.slug == "bajra-pearl-millet"
    assert second.slug == "bajra-pearl-millet-2"
    for item in (first, second):
        assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", item.slug)
        assert item.slug == slugify(item.name) or item.slug.endswith("-2")


def test_commodity_slug_follows_a_rename(db):
    item = Commodity.objects.create(name="Onion")
    item.name = "Red Onion"
    item.save(update_fields=["name"])
    item.refresh_from_db()

    assert item.slug == "red-onion"


# ------------------------------------------------------------------ check 2
def test_market_unique_constraint_is_enforced(db):
    Market.objects.create(state="Maharashtra", district="Nashik", name="Nashik APMC")

    with pytest.raises(IntegrityError), transaction.atomic():
        Market.objects.create(state="Maharashtra", district="Nashik", name="Nashik APMC")

    # A different district or state is a different market and must be allowed.
    Market.objects.create(state="Maharashtra", district="Pune", name="Nashik APMC")


# ------------------------------------------------------------------ check 3
def test_price_record_unique_constraint_is_enforced(commodity, market):
    PriceRecord.objects.create(
        commodity=commodity,
        market=market,
        arrival_date=datetime.date(2026, 11, 28),
        variety="Bold",
        grade="FAQ",
    )

    with pytest.raises(IntegrityError), transaction.atomic():
        PriceRecord.objects.create(
            commodity=commodity,
            market=market,
            arrival_date=datetime.date(2026, 11, 28),
            variety="Bold",
            grade="FAQ",
        )

    # A different variety breaks the identity and is a legitimate new row.
    PriceRecord.objects.create(
        commodity=commodity,
        market=market,
        arrival_date=datetime.date(2026, 11, 28),
        variety="Other",
        grade="FAQ",
    )


# ------------------------------------------------------------------ check 4
def test_price_record_allows_null_modal_price(commodity, market):
    row = PriceRecord.objects.create(
        commodity=commodity,
        market=market,
        arrival_date=datetime.date(2026, 11, 28),
        min_price=Decimal("2000.50"),
        modal_price=None,
    )
    row.refresh_from_db()

    assert row.modal_price is None
    assert row.min_price == Decimal("2000.50")


def test_price_record_requires_arrival_date(commodity, market):
    with pytest.raises(IntegrityError), transaction.atomic():
        PriceRecord.objects.create(
            commodity=commodity,
            market=market,
            arrival_date=None,
        )


# ------------------------------------------------------------------ check 5
def test_makemigrations_check_is_clean():
    result = subprocess.run(
        [sys.executable, "manage.py", "makemigrations", "--check", "--dry-run"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_migrations_apply_from_scratch_on_fresh_sqlite(tmp_path):
    fresh_db = tmp_path / "fresh.sqlite3"
    environment = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{fresh_db.as_posix()}",
    }
    result = subprocess.run(
        [sys.executable, "manage.py", "migrate", "--noinput"],
        cwd=PROJECT_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "prices.0001_initial" in result.stdout

    with sqlite3.connect(fresh_db) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert {
        "prices_commodity",
        "prices_market",
        "prices_pricerecord",
        "prices_msp",
        "prices_synclog",
    } <= tables


# ------------------------------------------------------------------ check 6
@pytest.mark.parametrize("model", ADMIN_MODELS, ids=lambda model: model.__name__)
def test_admin_changelist_returns_200_for_superuser(admin_client, model):
    url = reverse(f"admin:prices_{model._meta.model_name}_changelist")
    response = admin_client.get(url)

    assert response.status_code == 200


# ------------------------------------------------------- extra Phase 1 coverage
def test_decimal_prices_and_demo_source(commodity, market):
    row = PriceRecord.objects.create(
        commodity=commodity,
        market=market,
        arrival_date=datetime.date(2026, 11, 27),
        modal_price=Decimal("2500.75"),
        source=SourceChoices.DEMO,
    )
    row.refresh_from_db()

    assert row.modal_price == Decimal("2500.75")
    assert row.source == "demo"


def test_sync_log_admin_is_read_only():
    sync_admin = admin.site._registry[SyncLog]
    assert isinstance(sync_admin, SyncLogAdmin)
    assert set(sync_admin.readonly_fields) == {field.name for field in SyncLog._meta.fields}
    assert sync_admin.has_add_permission(None) is False
    assert sync_admin.has_change_permission(None) is False
    assert sync_admin.has_delete_permission(None) is False


def test_price_record_admin_filters_by_state_commodity_and_arrival_date():
    price_admin = admin.site._registry[PriceRecord]
    assert isinstance(price_admin, PriceRecordAdmin)
    assert price_admin.date_hierarchy == "arrival_date"
    assert {"market__state", "commodity", "arrival_date"} <= set(price_admin.list_filter)
