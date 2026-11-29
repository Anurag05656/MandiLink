"""Exhaustive Phase 4.2 tests for the admin-friendly MSP CSV import."""

from decimal import Decimal
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command

from apps.prices.models import MSP, Commodity

HEADER = "commodity,season,marketing_year,price_per_quintal,source_url\n"
SOURCE = "https://example.gov.in/official-notification"


def write_csv(path: Path, rows: list[str]) -> Path:
    path.write_text(HEADER + "".join(f"{row}\n" for row in rows), encoding="utf-8")
    return path


def run_import(path: Path) -> tuple[str, str]:
    stdout = StringIO()
    stderr = StringIO()
    call_command("import_msp", str(path), stdout=stdout, stderr=stderr)
    return stdout.getvalue(), stderr.getvalue()


@pytest.fixture
def onion(db):
    return Commodity.objects.create(name="Onion")


def test_valid_csv_imports_official_values(onion, tmp_path):
    path = write_csv(
        tmp_path / "valid.csv",
        [f"Onion,Rabi,2026-27,2500.50,{SOURCE}"],
    )

    stdout, stderr = run_import(path)

    assert "1 created" in stdout
    assert stderr == ""
    msp = MSP.objects.get()
    assert msp.commodity == onion
    assert msp.season == "Rabi"
    assert msp.marketing_year == "2026-27"
    assert msp.price_per_quintal == Decimal("2500.50")
    assert msp.source_url == SOURCE


def test_unknown_commodity_is_reported_without_crashing(onion, tmp_path):
    path = write_csv(
        tmp_path / "unknown.csv",
        [
            f"Onion,Rabi,2026-27,2500.00,{SOURCE}",
            f"Missing Crop,Kharif,2026-27,1800.00,{SOURCE}",
        ],
    )

    stdout, stderr = run_import(path)

    assert "1 created" in stdout
    assert "1 rejected" in stdout
    assert "unknown commodity" in stderr.lower()
    assert "Missing Crop" in stderr
    assert MSP.objects.count() == 1
    assert MSP.objects.get().commodity == onion


@pytest.mark.parametrize(
    "bad_price",
    ["abc", "", "-1", "0", "100.123", "100000000.00"],
)
def test_bad_price_is_rejected(onion, tmp_path, bad_price):
    path = write_csv(
        tmp_path / "bad-price.csv",
        [f"Onion,Rabi,2026-27,{bad_price},{SOURCE}"],
    )

    stdout, stderr = run_import(path)

    assert "0 created" in stdout
    assert "1 rejected" in stdout
    assert "price_per_quintal" in stderr
    assert MSP.objects.count() == 0


def test_invalid_source_url_is_rejected(onion, tmp_path):
    path = write_csv(
        tmp_path / "bad-url.csv",
        ["Onion,Rabi,2026-27,2500.00,not-a-url"],
    )

    stdout, stderr = run_import(path)

    assert "1 rejected" in stdout
    assert "source_url" in stderr
    assert MSP.objects.count() == 0


def test_running_twice_does_not_duplicate(onion, tmp_path):
    path = write_csv(
        tmp_path / "repeat.csv",
        [f"Onion,Rabi,2026-27,2500.00,{SOURCE}"],
    )

    first_stdout, _ = run_import(path)
    second_stdout, _ = run_import(path)

    assert "1 created" in first_stdout
    assert "1 unchanged" in second_stdout
    assert "0 created" in second_stdout
    assert MSP.objects.count() == 1


def test_same_key_with_corrected_value_updates_in_place(onion, tmp_path):
    first = write_csv(
        tmp_path / "first.csv",
        [f"Onion,Rabi,2026-27,2500.00,{SOURCE}"],
    )
    second = write_csv(
        tmp_path / "second.csv",
        [f"Onion,Rabi,2026-27,2600.00,{SOURCE}"],
    )

    run_import(first)
    stdout, _ = run_import(second)

    assert "1 updated" in stdout
    assert MSP.objects.count() == 1
    assert MSP.objects.get().price_per_quintal == Decimal("2600.00")


def test_missing_required_column_raises_clear_error(onion, tmp_path):
    path = tmp_path / "missing-column.csv"
    path.write_text("commodity,season,marketing_year\nOnion,Rabi,2026-27\n", encoding="utf-8")

    with pytest.raises(CommandError, match="price_per_quintal"):
        call_command("import_msp", str(path), stdout=StringIO(), stderr=StringIO())


def test_missing_file_raises_clear_error(tmp_path):
    with pytest.raises(CommandError, match="CSV file not found"):
        call_command("import_msp", str(tmp_path / "absent.csv"))
