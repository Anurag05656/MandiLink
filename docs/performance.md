# Query-plan review

Plans were captured on the development SQLite database with Django's
`EXPLAIN QUERY PLAN`. PostgreSQL will choose different shapes, but the leading
index columns are the same in both engines. The queries reviewed are the three
hot paths named in the hardening request: `latest_prices`,
`daily_average_series` and the public listings filter.

Reproduce with `python manage.py shell` and:

```python
from django.db import connection
from apps.marketplace.selectors import filtered_listings
from apps.prices.selectors import latest_prices

qs = latest_prices(commodity="onion", state="Andhra Pradesh")
sql, params = qs.query.sql_with_params()
with connection.cursor() as cursor:
    cursor.execute("EXPLAIN QUERY PLAN " + sql, params)
    for row in cursor.fetchall():
        print(row)
```

## Before

| Query | Notable plan lines |
|---|---|
| `latest_prices` | `SCAN prices_pricerecord USING INDEX prices_rec_commodity_date_idx`; correlated subquery used the unique `(market, commodity, variety, grade, arrival_date)` index correctly. |
| `daily_average_series` | `SCAN prices_pricerecord USING INDEX prices_rec_commodity_date_idx`; `USE TEMP B-TREE FOR GROUP BY`. |
| listings filter | `SEARCH marketplace_listing USING INDEX marketplace_listing_status_80f83eaf (status=?)`; `USE TEMP B-TREE FOR ORDER BY`. |
| `latest_sync()` | No dedicated index on `SyncLog(status, finished_at)`; required a sort over all sync rows. |

## After

| Query | Notable plan lines |
|---|---|
| `latest_prices` | Still uses `prices_rec_commodity_date_idx` for the outer scan and the covering unique index for the correlated subquery. The index was widened to include `modal_price`, so price reads no longer need a table lookup. |
| `daily_average_series` | Still uses `prices_rec_commodity_date_idx` and a temp B-tree for `GROUP BY`. The 30-day window is bounded by `(commodity, arrival_date)`, so no extra index was justified. |
| listings filter | Uses `mkt_listing_status_created_idx`; the redundant single-column `status` index was removed so the planner can consider the composite indexes. |
| `latest_sync()` | New `prices_sync_success_idx` on `(status, -finished_at)` removes the sort for the health check and every "Last updated" badge. |

## Decisions

- **Kept** `(commodity, arrival_date)` as the leading columns of
  `prices_rec_commodity_date_idx`; added `modal_price` to make common reads covering.
- **Kept** the unique constraint on
  `(market, commodity, variety, grade, arrival_date)`; it already provides the exact
  lookup used by the `latest_prices` correlated subquery. No duplicate index added.
- **Replaced** `Listing.status` `db_index=True` with composite indexes that begin with
  `status` and also carry `commodity` or `state, district`, plus `created_at/id` to match
  the default ordering. Keeping both would let SQLite pick the narrowest index and ignore
  the useful prefixes.
- **Added** `prices_sync_success_idx` for the frequent "latest successful sync" query.

## Known remaining cost

SQLite still reports a temp B-tree for listings ordering. Two things cause it: the public
filter uses `status__in` with two active statuses, so rows from each status range must be
merged, and text filters use `iexact`, which wraps columns in `UPPER(...)` and cannot use
plain B-tree indexes on the raw text columns. With 25 rows per page this is acceptable.
If profiling on production data shows this path is hot, revisit `filtered_listings` (for
example, a single materialised "active" flag) and add functional indexes on
`UPPER(state)` / `UPPER(district)`. No speculative functional index was added here.
