# Agmarknet mandi price mirror — confirmed API notes

MandiLink reads daily mandi prices from **api.dharun.dev**, a free, keyless mirror of the
official Agmarknet resource published on data.gov.in. Notes below come from the published
documentation at <https://api.dharun.dev/docs/mandi> and live calls made on **2026-11-30**.

## Why the mirror

The direct endpoint `https://api.data.gov.in/resource/<RESOURCE_ID>?api-key=...` works from a
home/office connection but blocks or stalls on GitHub-hosted runner and Render datacenter IPs.
That makes unattended scheduling impossible. The Dharun mirror republishes the **same official
resource**:

- Resource: <https://www.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070>
- Name: “Current daily price of various commodities from various markets (Mandi)”
- Licence: **Government Open Data License – India** (redistribution with attribution allowed)
- Attribution shown in the UI: “Agmarknet via api.dharun.dev”
- Refresh: the mirror checks the source **every 3 hours** and keeps the last **30 days**
- No API key is needed for basic use. A free key only raises the rate limit; MandiLink does not
  use one, so no price credential exists to leak.

The mirror's server code is AGPL-3.0. Calling a public API does not require licensing the
MandiLink codebase under AGPL; the *data* keeps its Government Open Data Licence terms.

---

## 1. Request shape

```
GET https://api.dharun.dev/v1/mandi?state=<value>&district=<value>&commodity=<value>&market=<value>&date=YYYY-MM-DD&limit=<N>
GET https://api.dharun.dev/v1/mandi/commodities?state=<value>
```

- All parameters are optional and ordinary query strings (no `api-key`, no header auth).
- `limit` is 1–1000. There is **no usable `offset`**: `offset=2` returned the same first rows.
- `date` accepts `YYYY-MM-DD` within the last 30 days; omitting it returns the latest day.
- `/v1/mandi/commodities` lists every commodity reported on the latest day (optionally filtered
  by state), with each commodity's market count and modal-price range.
- Rate limit: 600 units/minute keyless (3000 with a free key). A full all-India sync uses about
  168 requests (one catalogue call + one call per commodity), comfortably below the limit.
- Send an explicit `User-Agent: MandiLink/1.0 ...` and `Accept: application/json`.

## 2. Response envelope

```json
{
  "data": [ /* records */ ],
  "meta": {
    "total": 7996,
    "source": {
      "name": "Current daily price of various commodities from various markets (Mandi)",
      "url": "https://www.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070",
      "licence": "Government Open Data License - India",
      "retrieved": "2026-11-29T12:34:22Z",
      "attribution": "Mandi prices from Agmarknet, published on data.gov.in under the Government Open Data License - India."
    },
    "note": "Rupees a quintal (100 kg), as the market reported to Agmarknet: modal_price is the price most trades were made at. Not every market reports every day."
  }
}
```

`meta.total` is the number of matching rows **before** `limit` is applied. `meta.retrieved` is
the mirror's source-fetch time, not the price date.

## 3. Record fields (all ten, confirmed)

| Field | Type | Meaning |
|---|---|---|
| `date` | `YYYY-MM-DD` string | Arrival/price date. Stored as `PriceRecord.arrival_date`. |
| `state` | string | State as reported by Agmarknet (e.g. `Keralam`). |
| `district` | string | District. |
| `market` | string | Mandi name. |
| `commodity` | string | Commodity, sometimes with parentheses/slashes. |
| `variety` | string | Variety. |
| `grade` | string | Grade (often `FAQ`). |
| `min_price` | number or `null` | Lowest traded price, ₹/quintal. |
| `max_price` | number or `null` | Highest traded price, ₹/quintal. |
| `modal_price` | number or `null` | Most common traded price, ₹/quintal. |

Real sample from the live `limit=2` call:

```json
{
  "date": "2026-11-29",
  "state": "Andhra Pradesh",
  "district": "Anakapally",
  "market": "Anakapally APMC",
  "commodity": "Gur(Jaggery)",
  "variety": "Anakapalli",
  "grade": "Grade Range-2",
  "min_price": 5250,
  "max_price": 5250,
  "modal_price": 5250
}
```

The direct data.gov.in resource used `arrival_date` in `DD/MM/YYYY`. The normaliser still accepts
that legacy shape, but new syncs use `date` in ISO form.

## 4. Full-snapshot strategy

Because `limit=1000` is a hard cap and there is no offset, a single request cannot return the
whole day (7,996 rows on 2026-11-29; Tamil Nadu alone had 6,207). Partition by commodity:

1. `GET /v1/mandi/commodities` → 167 commodity names for the latest day.
2. For each name: `GET /v1/mandi?commodity=<name>&limit=1000`.
3. Check `meta.total <= len(data)`. If any partition is truncated, raise and fail the sync.
4. Verify `state`/`commodity` client-side before storing, then normalise and upsert.

Observed 2026-11-29: all 167 commodity partitions had `total <= 1000` and their totals summed to
7,996 — exactly the unfiltered `meta.total`. A state-scoped run passes `state` to both endpoints.

## 5. Reliability and normalisation

- Retry transport errors, HTTP 429 and HTTP 5xx with exponential backoff; other HTTP statuses fail
  immediately. Error messages are sanitised before reaching `SyncLog`.
- Treat missing/non-numeric prices as `None`, never zero. Quantise to two decimal places.
- Collapse whitespace, then trim and title-case text fields per ARCHITECTURE.md §7.
- Upsert key: (`market`, `commodity`, `variety`, `grade`, `arrival_date`); re-running a day updates
  rows instead of duplicating them.
- Fetch the complete snapshot before writing anything, so a late failure leaves the previous data
  serving. Freshness in the UI uses the latest successful `SyncLog` and latest `arrival_date`.

## 6. Alternatives checked (and rejected)

| Source | Reason not used |
|---|---|
| Direct `api.data.gov.in` | Blocked/stalled from GitHub-hosted and Render datacenter IPs; needs a key. |
| eNAM | Partial market coverage only. |
| Agmarknet 2.0 full report | Captcha / authentication required. |
| `mandi-api.onrender.com` | Covers only five states. |

The Dharun mirror is the only free source found with full Agmarknet coverage, machine-readable
output, and reliable access from both Render and GitHub Actions.
