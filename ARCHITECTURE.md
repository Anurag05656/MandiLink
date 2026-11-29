# MandiLink — Architecture

> **Project topic:** Strengthening market linkages and price discovery for farmers
> **Stack:** Django 5 · HTMX · Alpine.js · Tailwind CSS · Chart.js · PostgreSQL (SQLite in dev)
> **Data source:** Agmarknet daily mandi prices via the data.gov.in API

This file is the single source of truth. Every prompt in `prompts.md` tells the agent to read it first. If code and this file disagree, fix the code, or update this file deliberately.

---

## 1. The topic, explained accurately

### 1.1 The problem
Most Indian farmers are small and sell soon after harvest, often to a local trader or commission agent (*arhtiya*) near their village or mandi. Three things go wrong:

1. **Information asymmetry.** The trader knows today's price in many mandis; the farmer usually knows one or two. A farmer can't tell if the offered price is fair.
2. **Limited market access.** A better price may exist in another mandi or from another buyer (FPO, processor, exporter, retailer), but the farmer doesn't know who or where.
3. **Weak bargaining position.** Without a reference price, trend, or the minimum support price (MSP), the farmer negotiates blind and often accepts the first offer.

### 1.2 Two key concepts
| Term | Meaning | What our project does about it |
|---|---|---|
| **Price discovery** | The process by which the market arrives at a price through supply, demand and, critically, *information*. Better and more transparent information gives a fairer price. | Shows real mandi prices (min / max / modal), trends, price spread across markets, and comparison with MSP. |
| **Market linkage** | Connecting producers to buyers and markets beyond their immediate locality, with fewer intermediaries. | A marketplace where farmers list produce and verified buyers send offers, plus a best-market finder. |

### 1.3 Existing government context (for the About page; keep it factual)
- **Agmarknet** (Agricultural Marketing Information Network) publishes daily arrivals and prices from mandis across India. The data.gov.in dataset we use comes from it.
- **e-NAM** (National Agriculture Market) is the government's pan-India electronic trading platform that links mandis.
- **MSP** (Minimum Support Price) is a price the government announces for selected crops. It is a floor reference, not a guarantee that every farmer sells at MSP.

MandiLink is **not** a replacement for these. It is a simple, farmer-friendly layer that makes this information easy to read and act on, and adds direct farmer-to-buyer linkage.

### 1.4 Terms used in the data
- **Min price / Max price / Modal price:** lowest, highest, and the most common traded price for that commodity in that mandi that day.
- **Arrival date:** the date of the price record.
- **Unit:** the dataset reports prices in **₹ per quintal** (1 quintal = 100 kg). The UI should be able to show ₹/kg too (divide by 100).

---

## 2. Product vision
**"Know your price before you sell. Find who will pay it."**

### 2.1 Users
| Role | Goal |
|---|---|
| **Farmer** | Check today's price across mandis, see trend vs MSP, decide where/when to sell, list produce, receive offers. |
| **Buyer** (trader, FPO, processor, retailer) | Discover available produce by commodity and location, send offers to farmers. |
| **Visitor** | Browse public prices with no login. |
| **Admin** | Manage MSP data, moderate listings, view sync logs. |

### 2.2 Feature set
**MVP (must ship)**
1. Live mandi price dashboard (data.gov.in) with state / district / commodity filters
2. Price detail page per commodity: markets table, min/modal/max, trend chart
3. Daily price snapshots stored in our DB, so trend history builds over time
4. Best Market Finder: compares markets for a commodity and quantity, estimates net gain vs local mandi
5. MSP comparison and a simple, clearly-labelled "sell signal" (above/below 30-day average)
6. Accounts with Farmer / Buyer roles
7. Marketplace: listings, inquiries and offers, accept/reject
8. Price alerts with in-app notifications (email via console backend in dev)
9. Minimal, attractive, mobile-first UI, English + Hindi + Punjabi

**Stretch (only after MVP passes QA)**
- Punjabi language
- Real distance-based transport cost
- CSV export of price history
- PWA (installable, offline cache of last-seen prices)
- SMS/WhatsApp alerts — deliberately skipped (2026-11-29): Indian SMS needs DLT registration and paid per-message gateways (free signup credits are not a free channel); WhatsApp Cloud API bills proactive utility/template alerts, and its free tiers cover only user-initiated replies or ad-click windows. In-app notifications and email remain the supported alert channels.

**Non-goals:** online payments, logistics booking, price *prediction* with ML, real-time trading.

---

## 3. Data source: data.gov.in (Agmarknet)

- **Dataset:** "Current Daily Price of Various Commodities from Various Markets (Mandi)"
- **Endpoint pattern:** `https://api.data.gov.in/resource/<RESOURCE_ID>?api-key=<KEY>&format=json&limit=<N>&offset=<M>&filters[...]=...`
- **Resource ID (commonly used for this dataset):** `9ef84268-d588-465a-a308-a864a43d0070`. **Phase 0 must verify it with a live call**; do not assume.
- **Typical fields:** `state, district, market, commodity, variety, grade, arrival_date (DD/MM/YYYY), min_price, max_price, modal_price`. Field names and filter syntax (e.g. `filters[state]` vs `filters[state.keyword]`) must be **confirmed from a real response in Phase 0**, and the confirmed shape documented in `docs/api_notes.md`.
- **Behaviour to expect:** returns current/recent-day data, not deep history. So we **store a snapshot every day** and our history grows from the day we deploy. Some price values may be empty or non-numeric (treat as null). Page with `limit` + `offset` until a page returns fewer rows than `limit`.
- **Secrets:** key lives in `.env` as `DATA_GOV_API_KEY`. Never commit it, never log it, never expose it to the browser.

---

## 4. Tech stack and why

| Layer | Choice | Reason |
|---|---|---|
| Language / framework | Python 3.12, **Django 5.x** | Batteries included: ORM, auth, admin, i18n, security. |
| Frontend interactivity | **HTMX** + **Alpine.js** | Dynamic feel (filters, live search, modals) with server-rendered templates. No SPA, no build complexity. |
| Styling | **Tailwind CSS** (via `django-tailwind-cli` or the standalone Tailwind CLI) | Fast, consistent, minimal design. No Node project needed. |
| Charts | **Chart.js** (static file or CDN) | Light, good-looking, mobile friendly. |
| HTTP client | `httpx` (or `requests`) with timeouts + retries | Reliable API calls. |
| DB | SQLite in dev, **PostgreSQL** in prod via `dj-database-url` | Easy dev, production-grade deploy. |
| Cache | Django cache (LocMem dev, Redis prod, optional) | Cut API/DB load for dashboard aggregates. |
| Scheduling | Django **management command** `sync_prices` run by cron / platform scheduler | Simple and robust. (Celery is optional later; do not add it now.) |
| Static files | **WhiteNoise** | Simple production static serving. |
| Server | **gunicorn** | Standard WSGI server. |
| Config | `django-environ` | 12-factor config. |
| Quality | `pytest`, `pytest-django`, `ruff`, `pre-commit` (optional) | Tests + linting. |
| i18n | Django `gettext` (`en`, `hi`, `pa`) | Farmer-friendly. |

**Rules:** no React, no jQuery, no Bootstrap, no heavy admin themes. Keep dependencies few, pinned in `requirements.txt`.

---

## 5. Project structure

```
mandilink/
├── ARCHITECTURE.md              # this file
├── PROMPTS.md
├── README.md
├── manage.py
├── requirements.txt
├── .env.example
├── Dockerfile / docker-compose.yml   (Phase 9)
├── docs/api_notes.md            # confirmed API shape (Phase 0)
├── config/
│   ├── settings/{base,dev,prod}.py
│   ├── urls.py  wsgi.py  asgi.py
├── apps/
│   ├── core/        # layout, landing, about, error pages, template tags
│   ├── prices/      # Commodity, Market, PriceRecord, MSP, SyncLog, services, views
│   ├── insights/    # pure-function analytics (trend, spread, signal, best market)
│   ├── accounts/    # Profile, signup/login, role logic
│   ├── marketplace/ # Listing, Inquiry
│   └── alerts/      # PriceAlert, Notification
├── templates/
│   ├── base.html  partials/  components/
│   └── <app>/...
├── static/ (css, js, img)
└── tests/
```

Business logic lives in `services.py` / `insights/` as plain functions that are easy to test. Views stay thin.

---

## 6. Data model

All prices stored as `DecimalField(max_digits=10, decimal_places=2)`, unit **₹/quintal**.

### prices
- **Commodity**: `name` (unique), `slug`, `name_hi` (optional), `category` (optional, set by admin)
- **Market**: `state`, `district`, `name`; unique together (`state`, `district`, `name`); indexes on state, district
- **PriceRecord**: `commodity` FK, `market` FK, `variety`, `grade`, `arrival_date` (Date), `min_price`, `max_price`, `modal_price` (nullable), `source` (`api` | `demo`), `fetched_at`
  - unique (`market`, `commodity`, `variety`, `grade`, `arrival_date`) so syncs are idempotent
  - indexes: (`commodity`, `arrival_date`), (`market`, `arrival_date`)
- **MSP**: `commodity` FK, `season` (e.g. Kharif/Rabi), `marketing_year`, `price_per_quintal`, `source_url`. **Filled by the admin from official sources; the agent must never invent values.**
- **SyncLog**: `started_at`, `finished_at`, `status`, `rows_fetched`, `rows_created`, `rows_updated`, `rows_skipped`, `error`

### accounts
- **Profile**: `user` 1-1, `role` (`farmer` | `buyer`), `phone`, `state`, `district`, `village`/`business_name`, `language`, `is_verified` (admin-set, buyers show a "Verified" badge)
- **Authentication decision:** use Django's built-in `User` unchanged with **email + password**. The normalised lowercase email is stored in `username` (unique) and mirrored in `email`, so no custom user model or third-party auth package is needed. The 10-digit Indian mobile number lives only on `Profile` and is validated at signup/profile edit. Buyers default to `is_verified=False`; only staff may change it.

### marketplace
- **Listing**: `farmer` FK, `commodity` FK, `variety`, `quantity_qtl`, `asking_price`, `state`, `district`, `available_from`, `notes`, `status` (`open` | `reserved` | `sold` | `expired`), timestamps
- **Inquiry**: `listing` FK, `buyer` FK, `offered_price`, `quantity_qtl`, `message`, `status` (`pending` | `accepted` | `rejected` | `withdrawn`), timestamps
  - Phone numbers are revealed to the other party **only after `accepted`**.
  - **Acceptance policy (deliberate):** accepting an offer sets the listing to `reserved` but leaves every other pending inquiry `pending`. MandiLink never auto-rejects other buyers; only the farmer decides each offer separately (accept another, reject, or mark the listing sold). Reserved listings stay visible with a banner but do not accept new offers.

### alerts
- **PriceAlert**: `user`, `commodity`, `state` (optional), `market` (optional), `condition` (`above` | `below`), `threshold`, `is_active`, `last_triggered_at`
- **Notification**: `user`, `message`, `url`, `is_read`, `created_at`

---

## 7. Data pipeline

```
data.gov.in API ──► ApiClient (paginate, retry, timeout)
                 ──► Normalizer (trim, title-case, parse DD/MM/YYYY, Decimal or None)
                 ──► Upsert (get_or_create Commodity/Market, bulk upsert PriceRecord)
                 ──► SyncLog  ──► evaluate alerts ──► invalidate cache
```

- Command: `python manage.py sync_prices [--state X] [--commodity Y] [--limit N] [--dry-run]`
- Idempotent: running twice creates no duplicates.
- Fails safe: network/API errors are logged in `SyncLog`; the site keeps serving the last stored data.
- UI shows a **"Last updated"** badge from the latest successful `SyncLog` and the latest `arrival_date`, so users know how fresh the data is.
- Optional `seed_demo_history` command: generates **clearly flagged demo** history (`source='demo'`) for UI development only. It must refuse to run when `DEBUG=False`, and the UI must show a "Demo data" badge whenever demo rows are included.

---

## 8. Insight logic (pure functions in `apps/insights`)

| Insight | Definition |
|---|---|
| **Latest price per market** | Most recent `arrival_date` record per (market, commodity). |
| **State/national average** | Mean of `modal_price` across markets for a date. |
| **Price change (n days)** | `(avg_today − avg_n_days_ago) / avg_n_days_ago × 100`, using the nearest available date. Return `None` if there is no history. |
| **Spread** | `max(modal) − min(modal)` across markets on the latest date. Larger spread means more benefit from choosing a market. |
| **Volatility (30d)** | Std dev ÷ mean of the daily average modal price. |
| **Sell signal** | `ratio = latest_avg / avg_30d`. `≥ 1.05` → "Above 30-day average"; `≤ 0.95` → "Below 30-day average"; else "Near average". Needs ≥ 7 days of history, else "Not enough history yet". **Informational only. Label: "Not financial advice."** |
| **MSP gap** | `(modal − msp) / msp × 100` where MSP exists. Badge: above / near / below MSP. |
| **Best Market Finder** | Input: commodity, state, quantity (qtl), own district, optional transport rate ₹/qtl/km, and a flat fallback ₹/qtl. When the rate is supplied, geocode the district and each non-local market with OpenStreetMap Nominatim, get road distance from OSRM, and use `transport = rate × km`; otherwise use the flat estimate. Local markets pay zero. `net_per_qtl = modal − transport`; `total = net_per_qtl × qty`; `gain_vs_local = net_per_qtl − local_modal`. Rank by `net_per_qtl`. Failed lookups fall back to the flat estimate and are labelled; no distance is invented. |
| **Freshness** | `today − latest arrival_date`: 0–1 d fresh, 2–3 d aging, >3 d stale (visible badge). |

---

## 9. Pages and routes

| Route | Page | Auth |
|---|---|---|
| `/` | Landing + live dashboard (ticker, top movers, search) | public |
| `/prices/` | Price Explorer (filters, table, HTMX) | public |
| `/prices/<commodity-slug>/` | Commodity detail: KPIs, trend chart, markets table, MSP, signal | public |
| `/prices/<commodity-slug>/export.csv?state=&days=` | Bounded CSV of stored price history (≤365 days, ≤10,000 rows) | public; demo rows only in `DEBUG` |
| `/compare/` | Best Market Finder | public |
| `/market/` | Marketplace listings (filter/search) | public (contact hidden) |
| `/market/new/` | Create listing | farmer |
| `/market/<id>/` | Listing detail + inquiry form | public / buyer |
| `/me/` | My dashboard (my listings, inquiries, alerts) | login |
| `/alerts/` | Manage alerts and notifications | login |
| `/accounts/signup|login|logout/` | Auth | public |
| `/about/` | The problem, concepts, data source | public |
| `/api/prices/trend/?commodity=&state=&days=` | JSON for Chart.js | public |
| `/healthz`, `/health` | Health check (`/health` is a compatibility alias for generic probes) | public |
| `/manifest.webmanifest`, `/sw.js`, `/offline/` | Installable PWA metadata, root service worker, offline notice | public |
| `/admin/` | Admin | staff |

HTMX partials (`/prices/_table/`, `/market/_list/` ...) return HTML fragments, so filtering never reloads the full page.

The CSV export reuses `selectors.records()`, so production never exports demo rows; in development `source=demo` is a column value and the page keeps its Demo data badge. Each row keeps `arrival_date`, market identity, variety/grade, the three ₹/quintal prices, `source` and `fetched_at`. Spreadsheet-formula prefixes in text cells are neutralised.

The PWA is controlled by `PWA_ENABLED`. Its root service worker uses versioned caches: network-first for public price pages and the trend API (falling back to the last cached copy, then `/offline/`), and cache-first for static assets. Accounts, alerts, marketplace and CSV downloads are never cached. The app shell is pre-cached from URLs supplied by Django templates, so hashed static filenames stay correct. Icons are generated by `scripts/generate_pwa_icons.py`.

---

## 10. Design system

**Feel:** calm, earthy, uncluttered, like a good notebook, not a trading terminal.

- **Palette:** background cream `#FAF8F3` · surface `#FFFFFF` · ink `#1B1F1A` · muted `#6B7266` · primary forest green `#1F5C3A` · primary-soft `#E6F0E9` · accent amber `#E0A030` · up `#2E7D4F` · down `#C0392B` · border `#E8E4DA`
- **Type:** headings *Fraunces* (serif), body *Inter*; Devanagari and Gurmukhi fallbacks *Noto Sans Devanagari* / *Noto Sans Gurmukhi* so Hindi and Punjabi render well. Base 16px; large tap targets (min 44px).
- **Shape:** `rounded-2xl` cards, 1px borders, almost no shadows, 8px spacing scale, generous whitespace.
- **Components:** price card (commodity, ₹ modal, change chip ▲▼), stat tile, data table (sticky header, zebra off), filter bar (selects with search), empty state, skeleton loader, toast, badge (Fresh/Stale/Verified/Demo), modal, tabs.
- **Motion:** subtle only (150–200 ms fades; number count-up optional). Respect `prefers-reduced-motion`.
- **Responsive:** mobile-first; tables become stacked cards on small screens.
- **Accessibility:** WCAG AA contrast, visible focus rings, labels on inputs, `lang` attribute switches with language, charts get a text summary.
- **Icons:** inline SVG (Lucide set), no icon fonts.

---

## 11. Security and privacy
- Env-driven `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, API key.
- Prod: HTTPS redirect, secure cookies, HSTS, `X-Content-Type-Options`, clickjacking protection (`python manage.py check --deploy` must pass).
- CSRF on all forms (including HTMX: send the token via `hx-headers`).
- Authorization checks on every write (only the owner edits a listing; only the listing owner answers inquiries; only the buyer withdraws an offer).
- Phone/contact info hidden until an inquiry is accepted.
- Rate-limit signup/login/inquiry creation (simple cache-based throttle).
- Validate and bound all numeric input; escape output (Django default); no `|safe` on user content.
- No API key in templates, JS or logs.

## 12. Performance
- `select_related` / `prefetch_related`, indexes as in §6, pagination (25/page).
- Cache dashboard aggregates 15 min; invalidate after a successful sync.
- Cache geocoding and road routes for `DISTANCE_CACHE_TTL` (30 days by default) and throttle the shared OpenStreetMap/OSRM endpoints to `DISTANCE_MIN_INTERVAL_SECONDS` (one request per second by default).
- Keep pages under roughly 150 KB without images; lazy-load charts.

## 13. Testing strategy
- **Unit:** normalizer, insights functions, alert evaluation.
- **Integration:** sync command with a mocked API (fixture JSON), idempotency, views (status, filters, permissions).
- **Permissions tests:** every protected route redirects or 403s correctly.
- **Smoke:** `manage.py check`, `check --deploy`, `makemigrations --check`, `ruff check`.
- Target: all tests green and 80%+ coverage on `services/` and `insights/`.

## 14. Configuration (`.env.example`)
```
DEBUG=True
SECRET_KEY=change-me
ALLOWED_HOSTS=localhost,127.0.0.1
DATABASE_URL=sqlite:///db.sqlite3
DATA_GOV_API_KEY=
DATA_GOV_RESOURCE_ID=9ef84268-d588-465a-a308-a864a43d0070
DEFAULT_STATE=
CACHE_URL=locmemcache://
EMAIL_URL=consolemail://
```

## 15. Deployment (Phase 9)
- Docker image (gunicorn + WhiteNoise), Postgres, scheduled job `python manage.py sync_prices` once or twice daily (the data is daily).
- Any of Render / Railway / Fly.io / a VPS works. Health check at `/healthz`.

## 16. Phase roadmap

| Phase | Outcome |
|---|---|
| 0 | Project skeleton, env, API recon (`docs/api_notes.md`) |
| 1 | Data layer: models, API client, sync command, admin |
| 2 | Design system + base layout |
| 3 | Dashboard + Price Explorer + Commodity detail with charts |
| 4 | Insights: MSP, signal, Best Market Finder |
| 5 | Accounts and roles |
| 6 | Marketplace (listings, inquiries) |
| 7 | Alerts and notifications |
| 8 | Hindi i18n, About page, polish, accessibility |
| 9 | Production hardening and deployment |
| 10 | Final QA and README |

## 17. Definition of done
- All phase verification prompts pass with no failing checks.
- `pytest` green, `ruff` clean, `check --deploy` clean.
- A fresh clone runs with: install, copy `.env`, `migrate`, `sync_prices`, `runserver`.
- Every number on screen comes from the DB or API, with no hard-coded fake prices (demo data always labelled).
- UI looks good at 375 px and 1280 px.

## 18. Glossary
**Mandi** wholesale market · **Arhtiya** commission agent · **Quintal** 100 kg · **Modal price** most frequent traded price · **MSP** minimum support price · **FPO** farmer producer organisation · **Agmarknet** agricultural marketing information network · **e-NAM** national agriculture market portal.
