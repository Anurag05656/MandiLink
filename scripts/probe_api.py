#!/usr/bin/env python
"""Probe the data.gov.in Agmarknet daily mandi price API and print what it really returns.

Reads DATA_GOV_API_KEY and DATA_GOV_RESOURCE_ID from .env via django-environ.

The API key is never printed, logged or written to disk: every string that leaves this
script goes through ``redact()``, and the key is only ever placed in the query string by
httpx (never in a URL we print).

Usage:
    python scripts/probe_api.py
    python scripts/probe_api.py --quick   # base probe only
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

import environ
import httpx

ROOT = Path(__file__).resolve().parent.parent
environ.Env.read_env(ROOT / ".env")
env = environ.Env()

API_KEY = env("DATA_GOV_API_KEY", default="")
RESOURCE_ID = env("DATA_GOV_RESOURCE_ID", default="")
BASE_URL = "https://api.data.gov.in/resource/"

PRICE_FIELDS = ("min_price", "max_price", "modal_price")
NAME_FIELDS = ("state", "district", "market", "commodity", "variety", "grade")
IDENTITY_FIELDS = ("state", "district", "market", "commodity", "variety", "grade", "arrival_date")

_request_count = 0


# --------------------------------------------------------------------------- output
def redact(text: object) -> str:
    """Remove the API key from anything we are about to print."""
    out = str(text)
    if API_KEY:
        out = out.replace(API_KEY, "***REDACTED***")
    return re.sub(r"(api-key=)[^&\s\"']+", r"\1***REDACTED***", out)


def p(*parts: object) -> None:
    print(redact(" ".join(str(part) for part in parts)), flush=True)


def rule(title: str) -> None:
    p("")
    p("=" * 78)
    p(title)
    p("=" * 78)


# ----------------------------------------------------------------------------- http
def fetch(
    *,
    filters: dict[str, str] | None = None,
    limit: int = 100,
    offset: int = 0,
    retries: int = 4,
) -> dict:
    """GET the resource, retrying the failures this API actually produces.

    Observed failure modes: read timeouts, 502s and empty/non-JSON bodies. Retries use
    linear backoff. The key is only ever passed as a query parameter by httpx.
    """
    global _request_count
    params: dict[str, object] = {"format": "json", "limit": limit, "offset": offset}
    for name, value in (filters or {}).items():
        params[f"filters[{name}]"] = value

    last_error = "not attempted"
    for attempt in range(retries):
        if attempt:
            time.sleep(3 * attempt)
        if _request_count:
            time.sleep(1.2)  # be polite to a public API
        _request_count += 1

        started = time.perf_counter()
        try:
            response = httpx.get(
                BASE_URL + RESOURCE_ID,
                params={**params, "api-key": API_KEY},
                timeout=90.0,
                follow_redirects=True,
                headers={"User-Agent": "MandiLink-probe/0.1"},
            )
        except httpx.HTTPError as exc:
            last_error = f"{type(exc).__name__}: {redact(exc)}"
            p(f"  retry {attempt + 1}/{retries} ({type(exc).__name__})")
            continue

        if response.status_code != 200:
            last_error = f"HTTP {response.status_code}"
            p(f"  retry {attempt + 1}/{retries} ({last_error})")
            continue
        try:
            payload = response.json()
        except ValueError:
            last_error = "non-JSON body"
            p(f"  retry {attempt + 1}/{retries} (non-JSON body)")
            continue

        return {
            "status": response.status_code,
            "elapsed": round(time.perf_counter() - started, 2),
            "payload": payload,
        }

    return {"status": None, "error": last_error, "payload": None}


def records(result: dict) -> list[dict]:
    payload = result.get("payload")
    if isinstance(payload, dict):
        found = payload.get("records")
        if isinstance(found, list):
            return [row for row in found if isinstance(row, dict)]
    return []


def meta(result: dict) -> dict:
    payload = result.get("payload")
    if not isinstance(payload, dict):
        return {}
    keys = (
        "title",
        "desc",
        "status",
        "message",
        "created_date",
        "updated_date",
        "source",
        "org",
        "index_name",
        "total",
        "count",
        "limit",
        "offset",
    )
    return {key: payload.get(key) for key in keys}


def norm(value: object) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().lower()


def field_schema(payload: object) -> list[dict]:
    if not isinstance(payload, dict):
        return []
    schema = payload.get("field") or payload.get("fields") or []
    if not isinstance(schema, list):
        return []
    return [
        {"id": item.get("id"), "name": item.get("name"), "type": item.get("type")}
        for item in schema
        if isinstance(item, dict)
    ]


# ---------------------------------------------------------------------------- probes
def probe_base() -> dict:
    rule("1. BASE REQUEST (limit=5)")
    result = fetch(limit=5)
    if result.get("status") != 200:
        p("HTTP status:", result.get("status"), "| error:", result.get("error"))
        return result

    p("HTTP status      :", result["status"], f"({result['elapsed']}s)")
    p("total / count    :", meta(result).get("total"), "/", meta(result).get("count"))
    p("limit / offset   :", meta(result).get("limit"), "/", meta(result).get("offset"))
    p("meta             :", json.dumps(meta(result), ensure_ascii=False))
    p("field schema     :", json.dumps(field_schema(result.get("payload")), ensure_ascii=False))
    p("")
    for index, record in enumerate(records(result)[:3], start=1):
        p(f"sample record {index}:")
        p(json.dumps(record, indent=2, ensure_ascii=False, default=str))
    return result


def probe_filters(sample: list[dict]) -> None:
    rule("2. FILTER SYNTAX")

    state = next((row.get("state") for row in sample if row.get("state")), None)
    commodity = next((row.get("commodity") for row in sample if row.get("commodity")), None)
    dates = [row.get("arrival_date") for row in sample if row.get("arrival_date")]
    date = Counter(dates).most_common(1)[0][0] if dates else None
    iso_date = None
    if date:
        match = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", str(date))
        if match:
            iso_date = f"{match.group(3)}-{match.group(2)}-{match.group(1)}"

    p(f"probe values: state={state!r} commodity={commodity!r} date={date!r} iso={iso_date!r}")
    p("")
    header = f"{'filter':<44} {'status':>6} {'total':>8} {'rows':>5} {'match':>6}"
    p(header)
    p("-" * len(header))

    def run(label: str, filters: dict[str, str]) -> list[dict]:
        result = fetch(filters=filters, limit=200)
        rows = records(result)
        total = meta(result).get("total")
        field = next(iter(filters)).split(".", 1)[0]
        wanted = next(iter(filters.values()))
        matched = sum(1 for row in rows if norm(row.get(field)) == norm(wanted))
        rate = matched / len(rows) if rows else 0.0
        p(
            f"{label:<44} {str(result.get('status')):>6} {str(total):>8} "
            f"{len(rows):>5} {rate:>5.0%}"
        )
        return rows

    run("(no filter)", {})

    if state:
        run("filters[state]", {"state": state})
        keyword_rows = run("filters[state.keyword]", {"state.keyword": state})
        p("    keyword states:", Counter(r.get("state") for r in keyword_rows).most_common(5))
    if commodity:
        commodity_rows = run("filters[commodity]", {"commodity": commodity})
        p(
            "    commodities returned:",
            Counter(r.get("commodity") for r in commodity_rows).most_common(5),
        )
        run("filters[commodity.keyword]", {"commodity.keyword": commodity})
    if state and commodity:
        combined = run(
            "filters[state] + filters[commodity]",
            {"state": state, "commodity": commodity},
        )
        p(
            "    pairs returned:",
            Counter((r.get("state"), r.get("commodity")) for r in combined).most_common(5),
        )
    if date:
        run(f"filters[arrival_date]={date}", {"arrival_date": str(date)})
    if iso_date:
        run(f"filters[arrival_date]={iso_date}", {"arrival_date": iso_date})


def probe_pagination() -> None:
    rule("3. PAGINATION AND LIMIT")
    p(f"{'params':<26} {'status':>6} {'total':>8} {'rows':>6} {'first record':<30}")
    p("-" * 82)

    def run(label: str, **params: object) -> list[dict]:
        result = fetch(**params)
        rows = records(result)
        first = rows[0] if rows else {}
        sample = " | ".join(str(first.get(key)) for key in ("market", "commodity", "arrival_date"))
        p(
            f"{label:<26} {str(result.get('status')):>6} {str(meta(result).get('total')):>8} "
            f"{len(rows):>6} {sample[:30]:<30}"
        )
        return rows

    page_one = run("limit=100 offset=0", limit=100, offset=0)
    page_two = run("limit=100 offset=100", limit=100, offset=100)
    keys_one = {json.dumps(row, sort_keys=True) for row in page_one}
    overlap = sum(1 for row in page_two if json.dumps(row, sort_keys=True) in keys_one)
    p("overlap between page 1 and page 2:", overlap, "(0 = offset works)")

    largest = 0
    for limit in (1000, 5000, 10000, 25000):
        rows = run(f"limit={limit}", limit=limit, offset=0)
        if not rows:
            break
        largest = max(largest, len(rows))
    p("largest page observed:", largest, "records")


def probe_quality(rows: list[dict]) -> None:
    rule("4. DATA QUALITY")
    if not rows:
        p("no records to analyse")
        return

    p("records analysed:", len(rows))

    date_shapes: Counter = Counter()
    for value in {str(row.get("arrival_date")) for row in rows}:
        if re.fullmatch(r"\d{2}/\d{2}/\d{4}", value):
            date_shapes["DD/MM/YYYY"] += 1
        elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            date_shapes["YYYY-MM-DD"] += 1
        else:
            date_shapes[f"other: {value[:20]}"] += 1
    dates = Counter(str(row.get("arrival_date")) for row in rows)
    p("arrival_date shapes:", dict(date_shapes))
    p("distinct dates in this fetch:", len(dates), "| range:", min(dates), "..", max(dates))

    p("")
    p("price field types and empties:")
    for field in PRICE_FIELDS:
        values = [row.get(field) for row in rows]
        types = Counter(type(value).__name__ for value in values)
        blanks = sum(1 for value in values if value in ("", None))
        na_like = sum(
            1
            for value in values
            if isinstance(value, str) and norm(value) in {"na", "n/a", "n.a.", "-"}
        )
        numeric = sum(
            1
            for value in values
            if (isinstance(value, (int, float)))
            or (isinstance(value, str) and re.fullmatch(r"\d+(\.\d+)?", value.strip()))
        )
        p(f"  {field:<12} types={dict(types)} empty={blanks} NA-like={na_like} numeric={numeric}")

    p("")
    for field in NAME_FIELDS:
        values = [str(row.get(field)) for row in rows if row.get(field) not in (None, "")]
        distinct = Counter(values)
        messy = sum(1 for value in values if value != re.sub(r"\s+", " ", value).strip())
        casing: Counter = Counter()
        for value in set(values):
            if value.isupper():
                casing["UPPER"] += 1
            elif value.islower():
                casing["lower"] += 1
            elif value.istitle():
                casing["Title"] += 1
            else:
                casing["Mixed"] += 1
        p(
            f"{field:<10} distinct={len(distinct):>4} missing={len(rows) - len(values):>4} "
            f"needs_trim={messy:>3} casing={dict(casing)}"
        )
        p("           top:", [value for value, _ in distinct.most_common(3)])

    p("")
    identity = Counter(tuple(str(row.get(field)) for field in IDENTITY_FIELDS) for row in rows)
    duplicates = sum(count - 1 for count in identity.values() if count > 1)
    p("duplicate rows on the proposed unique key:", duplicates)

    keys: Counter = Counter()
    for row in rows:
        keys.update(row.keys())
    missing = {key: len(rows) - seen for key, seen in keys.items() if seen < len(rows)}
    p("keys missing from some records:", missing)

    prices = []
    for row in rows:
        value = row.get("modal_price")
        is_number = isinstance(value, (int, float))
        is_numeric_text = isinstance(value, str) and bool(
            re.fullmatch(r"\d+(\.\d+)?", value.strip())
        )
        if is_number or is_numeric_text:
            prices.append(float(value))
    if prices:
        p(
            "modal_price range:",
            f"{min(prices):.0f} .. {max(prices):.0f}",
            "| median:",
            f"{statistics.median(prices):.0f}",
        )


# ------------------------------------------------------------------------------ main
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="base probe only")
    args = parser.parse_args()

    if not API_KEY:
        p("DATA_GOV_API_KEY is empty in .env - cannot probe.")
        return 1

    p("resource id:", RESOURCE_ID)

    base = probe_base()
    if base.get("status") != 200:
        p("")
        p("The configured resource id did not work. Stopping - no substitute id will be guessed.")
        return 2

    full = fetch(limit=25000)
    rows = records(full)
    p("")
    p("full fetch:", len(rows), "rows | total:", meta(full).get("total"))

    if not args.quick:
        probe_filters(rows)
        probe_pagination()
        probe_quality(rows)

    p("")
    p("done; requests made:", _request_count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
