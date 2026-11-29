# data.gov.in Agmarknet daily mandi price API — confirmed notes

Probed **2026-11-28** against the resource id configured in `.env.example`
(`9ef84268-d588-465a-a308-a864a43d0070`). It works: HTTP 200, real rows. No substitute id
was guessed.

All observations below came from live calls made by `scripts/probe_api.py` (httpx + django-environ,
reads `.env`). That script redacts the API key from every line it prints. **The key is not in this
document and must never be committed.**

---

## 1. Endpoint and request shape

```
GET https://api.data.gov.in/resource/<RESOURCE_ID>
      ?api-key=<KEY>&format=json&limit=<N>&offset=<M>&filters[state]=<value>
```

- Response is `application/json`; filters use literal square brackets in the parameter name
  (httpx URL-encodes them).
- Auth is a query parameter, `api-key`. There is no other auth header.
- Observed response headers include `x-ratelimit-limit: -1` and `x-ratelimit-remaining: 0`.
  Their meaning is unclear and they did not reliably predict failures — do not build logic on them.

## 2. Top-level response keys (confirmed)

```
active, catalog_uuid, count, created, created_date, desc, external_ws, external_ws_url,
field, field_exposed, index_name, limit, message, offset, org, org_type, records, sector,
source, status, target_bucket, title, total, updated, updated_date, version, visualizable
```

- `total` = **13,548** rows in the whole resource.
- `count` = number of rows in *this* response (5 when `limit=5`, 100 when `limit=100`).
- `limit` and `offset` are echoed back.
- `updated_date` is an ISO-8601 dataset timestamp, e.g. `2026-11-28T12:00:51Z`.
  This is metadata about the resource, **not** the arrival date of the price rows.

## 3. Record fields (confirmed)

Exactly ten fields, present on every sampled record:

```
state, district, market, commodity, variety, grade,
arrival_date, min_price, max_price, modal_price
```

The response's `field` array confirms the exact names and declared types:

| `id` (record key) | `name` (API display name) | `type` |
|---|---|---|
| `state` | `State` | `keyword` |
| `district` | `District` | `keyword` |
| `market` | `Market` | `keyword` |
| `commodity` | `Commodity` | `keyword` |
| `variety` | `Variety` | `keyword` |
| `grade` | `Grade` | `keyword` |
| `arrival_date` | `Arrival_Date` | `date` |
| `min_price` | `Min_x0020_Price` | `double` |
| `max_price` | `Max_x0020_Price` | `double` |
| `modal_price` | `Modal_x0020_Price` | `double` |

Use the `id` values as Python/Django field names; the `name` values contain SharePoint-style
encodings (`x0020` = space) and are not suitable as identifiers. `field_exposed` is separate
metadata, not the record shape.

### Example response (key redacted, one record shown)

```json
{
  "created_date": "2021-08-02T21:19:28Z",
  "updated_date": "2026-11-28T12:00:51Z",
  "active": "1",
  "index_name": "9ef84268-d588-465a-a308-a864a43d0070",
  "org": [
    "Ministry of Agriculture and Farmers Welfare",
    "Department of Agriculture and Farmers Welfare"
  ],
  "org_type": "Central",
  "total": 13548,
  "count": 5,
  "limit": 5,
  "offset": 0,
  "records": [
    {
      "state": "Andhra Pradesh",
      "district": "Prakasam",
      "market": "Maddipadu APMC",
      "commodity": "Bajra(Pearl Millet/Cumbu)",
      "variety": "Bold",
      "grade": "FAQ",
      "arrival_date": "28/11/2026",
      "min_price": 2900,
      "max_price": 2900,
      "modal_price": 2900
    },
    {
      "state": "Keralam",
      "district": "Kozhikode(Calicut)",
      "market": "Mukkom Market",
      "commodity": "Amaranthus",
      "variety": "Amaranthus",
      "grade": "FAQ",
      "arrival_date": "28/11/2026",
      "min_price": 3600,
      "max_price": 3900,
      "modal_price": 3800
    },
    {
      "state": "Keralam",
      "district": "Kozhikode(Calicut)",
      "market": "Mukkom Market",
      "commodity": "Ashgourd",
      "variety": "Other",
      "grade": "FAQ",
      "arrival_date": "28/11/2026",
      "min_price": 2400,
      "max_price": 2600,
      "modal_price": 2500
    }
  ]
}
```

These are three **real, unmodified records** from the live `limit=5` response (the other two rows
are omitted for brevity).

## 4. Filter syntax (confirmed by live comparison)

Probe values: `state="Andhra Pradesh"`, `commodity="Bajra(Pearl Millet/Cumbu)"`,
`date="28/11/2026"`. "Match" is the share of returned rows whose field actually equals the
requested value (whitespace/case-normalised).

| Request | HTTP | `total` | Rows | Match | Verdict |
|---|---:|---:|---:|---:|---|
| no filter | 200 | 13,548 | 100 | — | baseline |
| `filters[state]=Andhra Pradesh` | 200 | 1,822 | 100 | 100% | **works, exact** |
| `filters[state.keyword]=Andhra Pradesh` | 200 | 297 | 100 | 100% | works but a *different* result set; not interchangeable |
| `filters[commodity]=Bajra(Pearl Millet/Cumbu)` | 200 | 104 | 100 | 89% | **not exact** — 11% of rows have another commodity |
| `filters[commodity.keyword]=Bajra(Pearl Millet/Cumbu)` | 200 | 89 | 89 | 100% | exact for this value, but a different total again |
| `filters[state]=…` + `filters[commodity]=…` | 200 | 35 | 35 | 6% | **unreliable when combined** |
| `filters[arrival_date]=28/11/2026` | 200 | 13,548 | 100 | 100% | total unchanged — filter appears ignored |
| `filters[arrival_date]=2026-11-28` | 200 | 13,548 | 100 | 0% | ISO format does not filter |

**Implications for the importer**

- Use `filters[state]` for state-level syncs. Do **not** use `.keyword` when an exact match is meant.
- Do not trust a server-side commodity filter by itself: always verify each returned row's
  `commodity` before storing it (parentheses, slashes and spaces in names are likely the cause).
- Do not rely on combining filters; fetch by state and verify commodity client-side.
- Do **not** rely on `filters[arrival_date]`. The resource currently contains a single arrival
  date, so a correct date filter would be indistinguishable from "ignored" here; `total` staying
  at 13,548 shows it is not narrowing the result set. Filter by date after fetching.

## 5. Pagination and limits (confirmed)

| Params | HTTP | `total` | Rows | Notes |
|---|---:|---:|---:|---|
| `limit=100&offset=0` | 200 | 13,548 | 100 | first page |
| `limit=100&offset=100` | 200 | 13,548 | 100 | **0 rows overlap** with page 1 → offset works |
| `limit=1000` | 200 | 13,548 | 1000 | accepted |
| `limit=5000` | 200 | 13,548 | 5000 | accepted |
| `limit=10000` | 200 | 13,548 | 10000 | accepted |
| `limit=25000` | 200 | 13,548 | 13548 | accepted; returned the entire resource in one page |

- No upper cap was observed up to 25,000. Because the whole resource is only 13,548 rows, we
  cannot determine a hard cap beyond that from this dataset.
- Recommended sync loop: `limit=1000` (or 5000), increment `offset` by the number of rows
  received, stop when `offset >= total` or a page returns fewer rows than `limit`.
- `total` is stable across pages.

## 6. Data quality (confirmed on the first 1,000 rows)

- `arrival_date` is **`DD/MM/YYYY`** as a string (e.g. `28/11/2026`). No ISO dates in the data.
- Only **1 distinct date** in a 1,000-row fetch: the resource is a *current-day* snapshot, not
  history. Daily snapshots are therefore required to build a trend (as §3 of the architecture says).
- `min_price`, `max_price`, `modal_price` arrive as **JSON numbers** (mostly integers, sometimes
  floats), not strings. No empty or `NA` values in this sample.
- Values are in **₹ per quintal**.
- Name hygiene: state 17 distinct / 0 needing trim; district 108 / 0; market 204 / **47 needing
  trim** (e.g. `Ranipettai(Uzhavar Sandhai )`), 93 Mixed-case and 2 UPPER; commodity 107 / 4
  needing trim, 6 Mixed and 1 lower-case; variety 137 / 4 needing trim; grade 8 distinct.
- Spelling to be aware of: the API uses **`Keralam`**, not `Kerala`.
- 0 duplicate rows on (state, district, market, commodity, variety, grade, arrival_date) in the
  sample; every record had all ten keys.

## 7. Reliability (confirmed)

Requests intermittently returned **HTTP 502**, read timeouts, or an empty/non-JSON body, even with
a valid key. The importer must retry with backoff and treat these as a failed sync rather than an
empty dataset. This is exactly why `SyncLog` must record errors and the site must keep serving the
last stored data.

The resource also stalled on the default `python-httpx/...` User-Agent while accepting an explicit
identifiable `MandiLink/1.0 ...` header (and curl) immediately. `DataGovClient` therefore sends a
fixed `User-Agent` and `Accept: application/json` on every request; keep those headers when
changing the client.

---

## 8. Normalisation rules the importer must apply

1. **Dates:** parse `arrival_date` strictly as `%d/%m/%Y` → `datetime.date`. Reject malformed dates
   into `SyncLog` rather than guessing.
2. **Prices:** coerce each value to `Decimal`, quantised to 2 places; treat `null`, `""`, `NA`,
   `N/A` and non-numeric strings as `None`, never `0`. Keep the unit ₹/quintal; divide by 100 only
   in the UI for ₹/kg.
3. **Whitespace:** collapse runs of whitespace and strip leading/trailing space on `state`,
   `district`, `market`, `commodity`, `variety`, `grade` before using them as lookup keys.
4. **Casing — no title-case conversion:** do **not** apply title-case (`str.title()`) to API
   names. Preserve the API casing as the display value: title-casing would break `FAQ`, `APMC`,
   `Min_x0020_Price`-style data and Indian place names. Use a casefolded form only for dedupe and
   matching.
5. **Identity:** upsert `Commodity`/`Market` on the normalised name and store `PriceRecord` with the
   unique key (`market`, `commodity`, `variety`, `grade`, `arrival_date`) from §6 of the architecture.
6. **Verification:** when using any server-side filter, verify the returned rows actually match
   the requested state/commodity/date before storing; discard non-matches.
7. **Freshness:** record our own `fetched_at` and the max `arrival_date` separately from the
   resource's `updated_date`; the UI badge uses the successful `SyncLog` and latest arrival date.
8. **Idempotency:** re-running a sync over the same day must update, not duplicate, rows.
