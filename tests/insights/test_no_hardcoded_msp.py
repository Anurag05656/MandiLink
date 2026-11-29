"""Guard against hard-coded MSP values in application code and migrations.

Test fixtures are allowed to use made-up prices because they never reach the
site's database. Application code and schema migrations are not: every MSP
value must be entered by an admin at runtime (see ``import_msp``).
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCAN_ROOTS = (ROOT / "apps", ROOT / "config")

FORBIDDEN_PATTERNS = {
    "literal price_per_quintal assignment": re.compile(
        r"price_per_quintal\s*=\s*(?:Decimal\()?\s*\d"
    ),
    "numeric value in an MSP constructor": re.compile(
        r"\bMSP\s*\([^)]*\b\d{3,}(?:\.\d+)?\b", re.DOTALL
    ),
    "literal MSP value in a migration field": re.compile(
        r"['\"]price_per_quintal['\"]\s*,[^)]*\b\d{3,}(?:\.\d+)?\b", re.DOTALL
    ),
    "raw MSP insert in a migration": re.compile(
        r"insert\s+into\s+['\"`]?prices_msp\b", re.IGNORECASE
    ),
}


def python_files() -> list[Path]:
    files = []
    for root in SCAN_ROOTS:
        if root.exists():
            files.extend(path for path in root.rglob("*.py") if "__pycache__" not in path.parts)
    return files


def test_no_hardcoded_msp_values_in_code_or_migrations():
    offenders = []
    for path in python_files():
        text = path.read_text(encoding="utf-8")
        for label, pattern in FORBIDDEN_PATTERNS.items():
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                offenders.append(
                    f"{path.relative_to(ROOT)}:{line} ({label}): "
                    f"{match.group(0).splitlines()[0][:120]}"
                )

    assert offenders == [], "Hard-coded MSP value(s) found:\n" + "\n".join(offenders)


def test_migrations_only_define_the_msp_schema():
    """No data migration may seed MSP rows; the admin is the only source."""
    offenders = []
    for path in (ROOT / "apps").rglob("migrations/*.py"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"\b(RunPython|RunSQL)\b", text):
            offenders.append(str(path.relative_to(ROOT)))

    assert offenders == [], f"MSP data migrations are not allowed: {offenders}"
