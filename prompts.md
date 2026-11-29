# MandiLink — Prompts for the AI Agent (Antigravity / Cursor / Claude Code / any agent)

## How to use this file
1. Create an empty project folder. Put `architecture.md` in it as **`ARCHITECTURE.md`** (this is the source of truth).
2. Paste prompts **one at a time, in order**. Never paste the next prompt until the verify prompt for the current one shows **all PASS**.
3. After each phase, commit: `git add -A && git commit -m "phase N done"`.
4. If a verify prompt reports FAIL, paste the output back to the agent: *"Fix these failures, then re-run the verification."*
5. Keep your data.gov.in key in `.env` only. Never paste it into the chat with the agent.

**Each prompt is labelled:** `BUILD` (make the thing) or `VERIFY` (test it, fix only what fails).

---

## PHASE 0 — Foundation and API reconnaissance
*Goal: a running empty Django project and a confirmed understanding of the real API response.*

### Prompt 0.1 — Global rules (BUILD) — paste this first, once
```text
You are a senior Django engineer. We are building "MandiLink", a Django web app on the topic
"Strengthening market linkages and price discovery for farmers".

FIRST: read ARCHITECTURE.md fully. It is the source of truth for stack, structure, data model,
routes, design and security. Create a file AGENTS.md in the project root that restates these
working rules so you keep following them in later prompts:

- Stack: Python 3.12, Django 5.x, HTMX, Alpine.js, Tailwind CSS, Chart.js, PostgreSQL in prod / SQLite in dev,
  WhiteNoise, gunicorn, django-environ, httpx, pytest, pytest-django, ruff. No React, jQuery, Bootstrap, or Celery.
- Apps live in apps/ (core, prices, insights, accounts, marketplace, alerts). Settings are split into
  config/settings/{base,dev,prod}.py.
- Business logic goes in services.py or apps/insights as plain testable functions. Views stay thin.
- Never hard-code fake prices. Real data comes from data.gov.in. Any demo data must be flagged source='demo'
  and labelled in the UI.
- Never commit secrets. Config is read from .env via django-environ.
- Work phase by phase. Only do what the current prompt asks. Do not start later phases.
- After every task: run `python manage.py check`, `ruff check .` and the tests, and fix what breaks.
- Prices are in rupees per quintal (100 kg).

Do NOT write any code yet. Reply with (a) a 10-line summary of the project and (b) the list of phases
from ARCHITECTURE.md section 16, so I can confirm you understood.
```

### Prompt 0.2 — Project skeleton (BUILD)
```text
Read ARCHITECTURE.md and AGENTS.md. Do Phase 0 only: the skeleton.

1. Create a virtualenv instructions in README.md, and requirements.txt with pinned, current stable versions of:
   Django, django-environ, httpx, whitenoise, gunicorn, psycopg[binary], dj-database-url, pytest, pytest-django,
   pytest-cov, ruff, django-tailwind-cli (or use the standalone Tailwind CLI; pick one and document it).
2. Create the Django project with the settings split exactly as in ARCHITECTURE.md section 5:
   config/settings/base.py, dev.py, prod.py. DJANGO_SETTINGS_MODULE defaults to config.settings.dev.
   Read all config from .env with django-environ. Create .env.example matching ARCHITECTURE.md section 14,
   and a .gitignore that ignores .env, db.sqlite3, __pycache__, node_modules, staticfiles.
3. Create empty Django apps inside apps/: core, prices, insights, accounts, marketplace, alerts
   (set each AppConfig name to "apps.<name>") and register them in INSTALLED_APPS.
4. Add a /healthz endpoint in core that returns JSON {"status":"ok"}.
5. Add pytest.ini (pytest-django), a ruff config in pyproject.toml, and one test that checks /healthz returns 200.
6. Make LANGUAGE_CODE='en', USE_I18N=True, TIME_ZONE='Asia/Kolkata', LANGUAGES=[('en','English'),('hi','Hindi')].

Constraints: no models yet, no templates beyond a placeholder home page that says "MandiLink".
Stop when `python manage.py runserver` works and `pytest` passes.
```

### Prompt 0.3 — Verify skeleton (VERIFY)
```text
Act as a strict QA engineer for Phase 0. Do not add features. Run each check and report a table
with columns: Check | Command | Result (PASS/FAIL) | Notes.

Checks:
1. `python manage.py check` shows no issues.
2. `python manage.py makemigrations --check --dry-run` shows no pending changes.
3. `pytest -q` passes.
4. `ruff check .` is clean.
5. Start the server in the background and `curl -s localhost:8000/healthz` returns {"status":"ok"}; `curl -I localhost:8000/` returns 200.
6. The tree matches ARCHITECTURE.md section 5 (list any missing folder/file).
7. `.env` is in .gitignore, `.env.example` has every variable from section 14, and no secret appears in tracked files (grep for "api-key" and long random strings).
8. settings/base.py reads SECRET_KEY, DEBUG, ALLOWED_HOSTS, DATABASE_URL from the environment.

If any check fails, fix it and re-run only the failed checks. End with the final table.
```

### Prompt 0.4 — API reconnaissance (BUILD)
```text
Goal: learn the REAL shape of the data.gov.in mandi price API before we design code around it.
I have put my key in .env as DATA_GOV_API_KEY. Never print the key or write it to any file or log.

1. Write a small standalone script scripts/probe_api.py (uses httpx, reads .env via django-environ) that calls:
   https://api.data.gov.in/resource/<DATA_GOV_RESOURCE_ID>?api-key=<KEY>&format=json&limit=5
   Print: HTTP status, top-level JSON keys, the "total"/"count" values, the list of field names, and 3 sample records.
2. Test and record which filter syntax works: filters[state]=..., filters[state.keyword]=..., filters[commodity]=...,
   and whether filtering by arrival_date works. Test pagination with offset and the maximum limit that is accepted.
3. Check data quality: date format, whether min/max/modal prices are strings, empty values, "NA" values,
   casing/spacing of state, district, market, commodity names, how many distinct dates are present in one fetch.
4. Create docs/api_notes.md documenting everything confirmed (with an example response, redacting the key),
   plus a short list of normalisation rules the importer must apply.
5. If the default DATA_GOV_RESOURCE_ID does not work, find out what the error is and tell me. Do not guess new IDs silently.

Do not create Django models yet. Report findings in the chat as a short summary.
```

### Prompt 0.5 — Verify recon (VERIFY)
```text
Verify Phase 0.4. Report PASS/FAIL for each:
1. scripts/probe_api.py runs successfully and prints status 200 with real records.
2. docs/api_notes.md exists and states: exact field names, date format, working filter syntax, max page size,
   pagination method, observed data quality issues, and the unit of price.
3. grep the whole repo (including docs and git-tracked files) to prove my API key value appears nowhere.
4. The notes contain at least 3 real sample records.
5. The notes list concrete normalisation rules (trim, title-case, DD/MM/YYYY parsing, price -> Decimal or None).
Fix any gap, then show the final table.
```

---

## PHASE 1 — Data layer
*Goal: real prices stored in our database through an idempotent sync.*

### Prompt 1.1 — Models and admin (BUILD)
```text
Read ARCHITECTURE.md section 6 and docs/api_notes.md. Implement Phase 1 models in apps/prices ONLY:

Commodity, Market, PriceRecord, MSP, SyncLog exactly as specified (fields, unique constraints, indexes,
source field with choices api/demo). Use DecimalField for prices (₹ per quintal).
- Commodity.slug is auto-generated and unique (use slugify, handle collisions).
- Add sensible __str__, Meta ordering, and verbose names.
- Register all models in admin with list_display, search_fields, list_filter (state, commodity, arrival_date),
  date_hierarchy on arrival_date for PriceRecord, and make SyncLog read-only in admin.
- Create and apply migrations.
Do not create the API client yet.
```

### Prompt 1.2 — Verify models (VERIFY)
```text
Verify Phase 1.1 by writing and running tests in tests/prices/test_models.py:
1. Creating Commodity twice with the same name fails; slugs are unique and URL-safe.
2. Market unique constraint (state, district, name) is enforced.
3. PriceRecord unique constraint (market, commodity, variety, grade, arrival_date) is enforced.
4. PriceRecord allows null modal_price but not a null arrival_date.
5. `makemigrations --check` is clean and migrations apply from scratch on a fresh SQLite DB.
6. Admin changelist pages for every model return 200 for a superuser (use the test client).
Report PASS/FAIL per check, fix failures, re-run.
```

### Prompt 1.3 — API client, normalizer and sync command (BUILD)
```text
Implement the data pipeline from ARCHITECTURE.md section 7 in apps/prices, using the confirmed API shape in docs/api_notes.md.

Files:
- apps/prices/services/api_client.py: class DataGovClient using httpx with timeout (15s), 3 retries with
  exponential backoff, pagination via limit/offset until a short page, optional filters (state, commodity).
  Reads DATA_GOV_API_KEY and DATA_GOV_RESOURCE_ID from settings. Never logs the key or full URLs containing it.
- apps/prices/services/normalizer.py: pure functions: clean_text (trim, collapse spaces, title-case),
  parse_date (DD/MM/YYYY -> date), parse_price (-> Decimal or None for blank/NA/non-numeric),
  normalize_record(raw) -> dict or None (skip rows with missing commodity/market/date).
- apps/prices/services/sync.py: run_sync(state=None, commodity=None, limit=None, dry_run=False) that
  get_or_creates Commodity and Market, bulk upserts PriceRecord idempotently (use bulk_create with
  update_conflicts, or update_or_create in batches), records counts in SyncLog (created/updated/skipped/fetched),
  catches API errors and stores them in SyncLog.error without crashing the site.
- management command: python manage.py sync_prices [--state X] [--commodity Y] [--limit N] [--dry-run]

Add a mock-able design: the client is injected so tests can pass a fake.
```

### Prompt 1.4 — Verify pipeline (VERIFY)
```text
Verify Phase 1.3 with automated tests (tests/prices/test_normalizer.py and test_sync.py) AND a live run.

Unit tests (use a fixture JSON of ~20 records including bad rows: "NA" price, blank price, missing market,
weird casing, extra spaces):
1. parse_date handles DD/MM/YYYY and rejects garbage.
2. parse_price returns Decimal for "2150", None for "", "NA", "abc".
3. normalize_record skips rows missing commodity, market or date.
4. run_sync with a fake client creates expected Commodity, Market, PriceRecord counts.
5. Running run_sync twice on the same data creates ZERO new rows the second time (idempotent) and SyncLog shows updated/skipped counts.
6. An API failure (fake client raises) produces a SyncLog with status 'failed' and the error text, and no exception escapes.
7. The API key never appears in any log output (capture logs and assert).

Live run:
8. `python manage.py sync_prices --limit 200` runs against the real API. Report rows fetched/created, number of
   distinct states, commodities, markets, and the latest arrival_date found.
9. Run it again: confirm no duplicates (count of PriceRecord unchanged).
10. `python manage.py sync_prices --state <any state present in your data> --dry-run` writes nothing.
Print the final PASS/FAIL table and fix anything that failed.
```

### Prompt 1.5 — Demo history seeder (BUILD, optional but recommended)
```text
The real API gives current data, so trend charts will be empty on day one. Create a management command
`seed_demo_history --days 45` in apps/prices that, for existing commodity+market combinations in the DB,
generates realistic-looking past PriceRecord rows with source='demo' (random walk around the latest real modal
price, +/-2% daily, min<=modal<=max).

Hard rules:
- It must REFUSE to run if settings.DEBUG is False.
- Never touch or overwrite source='api' rows.
- Provide a flag --clear to delete only source='demo' rows.
- Add a helper `prices.selectors.include_demo()` that returns True only when DEBUG is True, so later queries can exclude demo rows in production.
```

### Prompt 1.6 — Verify seeder (VERIFY)
```text
Verify Phase 1.5:
1. With DEBUG=False the command exits with an error and creates nothing (test with override_settings).
2. With DEBUG=True it creates demo rows only with source='demo', and the count of source='api' rows is unchanged.
3. Generated rows satisfy min_price <= modal_price <= max_price and dates are strictly in the past.
4. `--clear` removes only demo rows.
5. Running it twice does not create duplicates.
Report PASS/FAIL and fix failures.
```

---

## PHASE 2 — Design system and layout
*Goal: a minimal, attractive, aesthetic shell that every page reuses.*

### Prompt 2.1 — Base layout and design system (BUILD)
```text
Read ARCHITECTURE.md section 10 (Design system). Implement Phase 2: UI foundation only, no business pages yet.

1. Set up Tailwind CSS (django-tailwind-cli or the standalone CLI, as chosen in Phase 0) with a tailwind config that defines
   the exact palette (cream bg, forest green primary, amber accent, up/down colours, border) and fonts
   (Fraunces for headings, Inter for body, Noto Sans Devanagari fallback) from section 10. Load fonts with display=swap.
2. templates/base.html: sticky minimal top nav (logo "MandiLink" with a small leaf SVG, links: Prices, Compare, Marketplace, About;
   right side: language switcher, Login/Sign up or user menu), mobile hamburger using Alpine.js, footer with data-source credit
   ("Data: Agmarknet via data.gov.in") and a Last-updated badge slot.
3. Include HTMX and Alpine.js (pin versions; serve locally from static/ rather than from a CDN) and a CSRF header setup for HTMX (hx-headers on <body>).
4. Reusable template components in templates/components/ (use {% include %} with parameters): stat_tile, price_card (with ▲▼ change chip),
   badge (fresh/aging/stale/verified/demo), empty_state, skeleton, toast container (Alpine), section_heading, button (primary/secondary/ghost).
5. A page /design/ (only available when DEBUG=True) that showcases every component, typography scale and colour swatch so I can review the look.
6. Respect prefers-reduced-motion, visible focus rings, minimum 44px tap targets, and AA contrast.
7. Custom 404 and 500 pages in the same style.

The result must look calm, earthy and uncluttered: rounded-2xl cards, 1px borders, almost no shadows, generous whitespace. Mobile-first.
```

### Prompt 2.2 — Verify design (VERIFY)
```text
Verify Phase 2.1. Use automated checks plus visual inspection (use the browser tool if you have one, otherwise describe what you can verify from HTML/CSS):
1. `/design/` returns 200 in DEBUG and 404 when DEBUG=False.
2. The compiled CSS contains the custom palette colours and the build command in README works from scratch.
3. HTMX and Alpine are served from /static (no external script tags to CDNs).
4. base.html passes a basic accessibility check: lang attribute, one h1 per page, labelled nav, skip-to-content link, focus styles.
5. Take screenshots of /design/ at 375px and 1280px widths and confirm there is no horizontal scrolling and the nav collapses on mobile.
6. 404 and 500 templates render with the base style (test 404 with the test client).
7. Contrast: list the text/background colour pairs used and confirm each meets WCAG AA (4.5:1 body).
Report PASS/FAIL and fix failures.
```

---

## PHASE 3 — Dashboard, Price Explorer, Commodity detail
*Goal: farmers can see real prices, filter them instantly and view trends.*

### Prompt 3.1 — Selectors and JSON trend API (BUILD)
```text
Create apps/prices/selectors.py (read-only query functions, all use select_related and exclude source='demo' unless include_demo() is True):
- latest_prices(filters: state, district, commodity, search, ordering) -> queryset of the latest record per (market, commodity, variety, grade)
- distinct_states(), districts_for(state), commodities_list(state=None)
- commodity_snapshot(commodity, state=None) -> dict: latest date, number of markets, avg/min/max modal, cheapest and highest market
- daily_average_series(commodity, state=None, days=30) -> list of {date, avg_modal, min, max}
- top_movers(days=1 or 7, limit=5, state=None) -> gainers and losers by % change in average modal price; skip commodities without enough history
- latest_sync() -> latest successful SyncLog, and freshness_status(latest arrival_date) -> fresh/aging/stale

Add JSON endpoint GET /api/prices/trend/?commodity=<slug>&state=&days=30 returning {labels:[...], avg:[...], min:[...], max:[...]} (validate params, 400 on bad input, 404 on unknown commodity, cache 15 min).
Write unit tests for the selectors using small fixtures.
```

### Prompt 3.2 — Verify selectors (VERIFY)
```text
Verify Phase 3.1 with tests and live data:
1. latest_prices returns exactly one row per (market, commodity, variety, grade) even when multiple dates exist.
2. Demo rows are excluded when DEBUG=False and included when DEBUG=True.
3. daily_average_series returns dates sorted ascending with correct averages (check against a hand-computed fixture).
4. top_movers skips commodities with insufficient history and computes percentages correctly (test with a fixture where you know the answer).
5. The trend API returns 200 with valid params, 400 for days=abc or days=-1, 404 for unknown slug, and is cached (second call hits no DB; use assertNumQueries).
6. N+1 check: latest_prices with 100 rows executes a constant number of queries.
Report PASS/FAIL and fix failures.
```

### Prompt 3.3 — Home dashboard and Price Explorer (BUILD)
```text
Build the public pages using the design components from Phase 2. Use only real DB data. Server-render with Django templates; use HTMX for filtering.

HOME (/):
- Hero: headline "Know your price before you sell." + one-line subtitle + a search box (commodity autocomplete via HTMX, min 2 chars).
- Row of 4 stat tiles: commodities tracked, mandis covered, states covered, data last updated (with freshness badge).
- "Today's prices" strip: 6 price_cards for popular commodities (most records) showing modal price in ₹/qtl and change vs previous available date.
- "Top movers": two small lists (gainers, losers) with ▲▼ chips; show a friendly "building history" empty state if not enough history.
- A short 3-step "How MandiLink helps" section (Check price -> Compare mandis -> Connect with buyers).

PRICE EXPLORER (/prices/):
- Filter bar: State, District (dependent on state via HTMX), Commodity, free-text search, unit toggle (₹/quintal vs ₹/kg, Alpine, instant).
- Results table (HTMX swap of a partial, no full reload): Commodity, Market, District, Min, Modal, Max, Date. Sortable columns, 25 per page with pagination preserving filters, URL updates with hx-push-url.
- On mobile the table becomes stacked cards.
- Empty state when no results; skeleton while loading.

Every commodity name links to /prices/<slug>/ (built next).
```

### Prompt 3.4 — Commodity detail page (BUILD)
```text
Build /prices/<commodity-slug>/ (404 if unknown):
- Header: commodity name, state selector (HTMX/Alpine, defaults to DEFAULT_STATE setting or "All India"), freshness badge.
- 4 stat tiles: Average modal price, Lowest market, Highest market, Spread (high - low). All in the selected unit.
- Trend chart with Chart.js (served locally from static): line for average modal, shaded band for min-max, range tabs 7D / 30D / 90D
  (Alpine tabs that refetch /api/prices/trend/). If fewer than 3 days of history, show a friendly empty state
  "History builds up daily as we collect prices" instead of an empty chart. Add a visually-hidden text summary of the chart for accessibility.
- "Markets" table of all markets for this commodity on the latest date, sorted by modal price high -> low, with a small inline bar showing relative price.
- Placeholders (empty containers, not fake data) for MSP and sell-signal sections that Phase 4 fills.
```

### Prompt 3.5 — Verify pages (VERIFY)
```text
Verify Phase 3.3 and 3.4 with integration tests plus a live browser pass (use screenshots if a browser tool is available):
1. GET / returns 200 with real data from the DB; no hard-coded price numbers exist in templates (grep templates for ₹ followed by digits and report).
2. Home shows correct counts that match DB queries.
3. /prices/ with ?state=X&commodity=Y returns only matching rows; an HTMX request (HX-Request header) returns only the partial, not the full page.
4. Dependent district dropdown returns only districts of the chosen state.
5. Sorting and pagination keep filters in the URL; page 2 differs from page 1; invalid page numbers don't crash.
6. Unit toggle converts ₹/qtl to ₹/kg correctly (value/100) without a page reload.
7. /prices/<valid-slug>/ returns 200; invalid slug returns 404; with <3 days of history it shows the empty state; with seeded demo history (DEBUG) it renders the chart with the correct data points.
8. Page weight: each of /, /prices/, /prices/<slug>/ is under ~150KB of HTML+CSS+JS excluding fonts (report sizes).
9. Screenshots at 375px and 1280px show no overflow, readable tables/cards and consistent styling.
10. Query count: no page executes more than 15 queries (report per page).
Report PASS/FAIL and fix failures.
```

---

## PHASE 4 — Insights: MSP, sell signal, Best Market Finder
*Goal: turn raw prices into decisions.*

### Prompt 4.1 — Insight functions (BUILD)
```text
Implement ARCHITECTURE.md section 8 as pure, well-documented functions in apps/insights/calculations.py (no ORM inside; they take plain lists/dicts so they are trivially testable):
- pct_change(current, previous) -> float|None
- spread(prices) -> Decimal
- volatility(series) -> float|None (std/mean)
- sell_signal(latest_avg, avg_30d, days_of_history) -> dict {code: 'above'|'near'|'below'|'insufficient', ratio, message}
  using thresholds 1.05 / 0.95 and a minimum of 7 days of history. Message wording is informational and ends with "Not financial advice."
- msp_gap(modal, msp) -> dict {pct, status: 'above'|'near'|'below'} (near = within +/-2%)
- best_markets(markets, quantity_qtl, own_district, transport_cost_per_qtl) -> ranked list with net_per_qtl, total, gain_vs_local,
  where markets is a list of {name, district, modal}. If no market exists in own_district, gain_vs_local is None and a note explains the baseline.
In apps/insights/services.py add thin functions that pull data via prices.selectors and call these.
For MSP: do NOT invent any MSP values. Add an admin-friendly CSV import command `import_msp path/to/file.csv`
(columns: commodity, season, marketing_year, price_per_quintal, source_url) with validation, and document it in README.
```

### Prompt 4.2 — Verify insight functions (VERIFY)
```text
Write exhaustive tests in tests/insights/ and run them:
1. pct_change: normal, previous=0 -> None, negative change.
2. spread: single price -> 0, empty -> None-safe behaviour documented.
3. sell_signal: ratio 1.06 -> above; 0.94 -> below; 1.0 -> near; 3 days of history -> insufficient; boundary values 1.05 and 0.95 behave as specified.
4. msp_gap: modal above/below/near MSP; msp None -> handled.
5. best_markets: ranking order, transport cost only applied outside own district, total = net*qty, gain_vs_local correct, and the no-local-market case.
6. import_msp: valid CSV imports; unknown commodity row is reported not crashed; bad price rejected; running twice does not duplicate.
7. Confirm no MSP values are hard-coded anywhere (grep code and migrations).
Report PASS/FAIL and fix failures.
```

### Prompt 4.3 — Insight UI (BUILD)
```text
Wire the insights into the UI with the existing design system.

1. Commodity detail page: fill the placeholders.
   - "Sell signal" card: coloured chip (above/near/below/insufficient), the message, the 30-day average vs today, and a small "How is this calculated?" Alpine popover. Always show "Informational only. Not financial advice."
   - "MSP" card: shows MSP, season/year and source link if an MSP exists for the commodity; shows a gap chip (above/near/below MSP). If no MSP exists, show a neutral "MSP not available for this crop" state.
2. New page /compare/ "Best Market Finder":
   - Form (HTMX, no reload): commodity (autocomplete), state, quantity in quintals (validated 0.1 to 10000), my district (dependent on state),
     extra transport cost in ₹ per quintal for markets outside my district (default 0, validated).
   - Results: top 10 markets as cards: market, district, modal price, net per quintal, total for my quantity, gain vs my local mandi (green/red).
     A highlighted "Best option" card on top. A short note stating transport is a user-provided estimate.
   - Friendly errors for invalid input and empty states for no data.
3. Link /compare/ from the nav and from a CTA on each commodity page ("Find the best market for this crop", prefilled).
```

### Prompt 4.4 — Verify insight UI (VERIFY)
```text
Verify Phase 4.3:
1. Commodity page with <7 days of history shows the "insufficient" signal state; with seeded demo history (DEBUG) it shows above/near/below correctly - verify by constructing known data.
2. With an MSP row present the MSP card shows the correct value and gap chip; without MSP it shows the neutral state.
3. The "Not financial advice" text appears on every signal card.
4. /compare/ validates inputs: quantity 0, negative, 'abc', and 100000 all produce friendly errors, not 500s. Transport cost negative is rejected.
5. Submit the finder with a known fixture and compare displayed numbers against hand-calculated values (net per qtl, total, gain).
6. HTMX submit returns only the results partial; direct GET with query params also renders results (shareable URL).
7. The prefilled CTA from commodity page lands on /compare/ with the commodity selected.
8. Screenshots at 375px and 1280px look clean.
Report PASS/FAIL and fix failures.
```

---

## PHASE 5 — Accounts and roles
*Goal: farmers and buyers can sign up and manage a profile.*

### Prompt 5.1 — Auth, profiles, roles (BUILD)
```text
Implement apps/accounts per ARCHITECTURE.md (Profile model, roles farmer/buyer).
Use Django's built-in auth (User with username = phone number OR email; choose email+password and keep phone on Profile;
document the decision). Do not add third-party auth packages.

- Signup page: choose role (Farmer / Buyer) with a segmented control, name, email, phone (validated Indian 10-digit mobile), state, district
  (dependent dropdown), village (farmer) or business name (buyer), password. Creates User + Profile atomically.
- Login, logout (POST), password change, password reset (console email backend in dev).
- Profile page /me/profile/ to edit details and language preference.
- Decorators/mixins: farmer_required, buyer_required with a friendly 403 page.
- Buyers have is_verified=False by default; admin can set it. Show a "Verified" badge for verified buyers.
- Simple cache-based throttle: max 5 failed logins per 10 minutes per IP+username, and max 10 signups per hour per IP.
- Style all forms with the design system (inline error messages, helpful hints, large inputs).
- Nav shows user menu (My dashboard, Profile, Logout).
```

### Prompt 5.2 — Verify accounts (VERIFY)
```text
Write tests in tests/accounts/ and run them, then report PASS/FAIL:
1. Signup as farmer and as buyer creates User and Profile with the correct role; failure midway leaves no orphan User (atomic).
2. Invalid phone numbers (9 digits, letters, +91 prefix handled or rejected as documented) are rejected; duplicate email rejected.
3. Login/logout work; logout requires POST; logged-in users are redirected away from signup.
4. farmer_required blocks buyers (403 page) and anonymous users (redirect to login with next=); buyer_required blocks farmers.
5. Throttle: the 6th failed login within 10 minutes is blocked with a friendly message; the counter doesn't lock out other users.
6. Password reset flow sends an email to the console backend (check mail.outbox).
7. A user cannot edit another user's profile (permission test).
8. Passwords are hashed, and the forms have CSRF tokens.
9. Screenshots of signup/login at 375px look clean, errors are readable.
Fix failures and re-run.
```

---

## PHASE 6 — Marketplace (market linkage)
*Goal: farmers list produce, buyers send offers, both stay in control.*

### Prompt 6.1 — Listings and inquiries (BUILD)
```text
Implement apps/marketplace per ARCHITECTURE.md (Listing, Inquiry).

Farmer features:
- /market/new/: create a listing (commodity autocomplete, variety, quantity in quintals, asking price ₹/qtl, state/district prefilled from profile,
  available from date, notes). Show a "Today's reference price" hint next to the asking price field pulled from our price data for that
  commodity+state (HTMX) so the farmer sees a fair benchmark, and a gentle warning if asking price deviates more than 25% from the reference.
- Edit / mark sold / close own listings. Only the owner can.
- My dashboard /me/: tabs "My listings" and "Offers received" with counts.
- Accept / reject offers. Accepting an offer changes the listing status to 'reserved'. Other pending offers stay pending (they are NOT
  auto-rejected); show the farmer a banner that the listing is reserved. Only the farmer decides. Document this choice.

Buyer features:
- /market/: public listing grid with filters (commodity, state, district, price range, quantity) via HTMX, 12 per page, newest first.
- /market/<id>/: detail page with the reference price comparison, farmer's village/district and a "Send offer" form (price, quantity <= available, message).
  Buyers must be logged in (redirect with next=). Farmers cannot offer on their own listing or as a buyer role.
- Buyer's /me/ shows "My offers" with statuses and a withdraw button (pending only).

Privacy: phone numbers are hidden until an inquiry is accepted; then each party sees the other's phone and a "Call" / "WhatsApp" link on the accepted inquiry only.
Auto-expire: management command `expire_listings` marks listings older than 30 days as expired.
In-app notifications (use the alerts.Notification model; create it minimally now if needed) for: new offer, offer accepted/rejected.
```

### Prompt 6.2 — Verify marketplace (VERIFY)
```text
Write tests in tests/marketplace/ and run them. Report PASS/FAIL per item:
1. Only farmers can create listings; buyers get 403; anonymous users are redirected to login.
2. Only the owner can edit/close/mark sold a listing (another farmer gets 403/404).
3. Quantity and price validation: zero, negative, absurdly large values rejected; offer quantity cannot exceed listing quantity.
4. A farmer cannot send an offer on their own listing; a buyer can; duplicate pending offer from the same buyer on the same listing is blocked.
5. Phone numbers: NOT present in the HTML of the listing page or the inquiry before acceptance (assert the digits are absent); present for both parties after acceptance; third parties never see them.
6. Reference-price hint appears when price data exists and shows a neutral message when it doesn't; the 25% deviation warning triggers correctly.
7. Notifications are created for new offer and for accept/reject, delivered to the right user only.
8. Filters on /market/ work (commodity, state, price range) and HTMX returns only the partial.
9. `expire_listings` expires only listings older than 30 days and leaves others.
10. N+1 check on /market/ and /me/ (constant query count).
11. Screenshots at 375px and 1280px of /market/, /market/<id>/, /me/ look clean and consistent.
Fix failures and re-run.
```

---

## PHASE 7 — Price alerts
*Goal: users get told when a price crosses their threshold.*

### Prompt 7.1 — Alerts and notifications (BUILD)
```text
Implement apps/alerts per ARCHITECTURE.md (PriceAlert, Notification).

- /alerts/: list of the user's alerts, create form (commodity, optional state, optional market, condition above/below, threshold in ₹/qtl), toggle active, delete.
  Limit 10 active alerts per user. Validate the threshold against sensible bounds (> 0).
- Alert evaluation: function evaluate_alerts() in apps/alerts/services.py, called at the end of a successful sync.
  For each active alert, compare against the latest modal price (market-specific, state-average, or all-India average depending on filters).
  When triggered, create a Notification and send an email (console backend in dev), then set last_triggered_at.
  Do not re-trigger the same alert more than once per 24 hours.
- Notification bell in the navbar with unread count (HTMX polling every 60s is acceptable), dropdown with last 5, "mark all read", and a full page /alerts/notifications/.
- "Create alert" shortcut button on the commodity page, prefilled.
```

### Prompt 7.2 — Verify alerts (VERIFY)
```text
Write tests in tests/alerts/ and run them. Report PASS/FAIL:
1. Create/toggle/delete alerts work and only for the owner; the 11th active alert is rejected.
2. evaluate_alerts triggers an 'above' alert when the latest price exceeds the threshold and not when equal/below; same for 'below'.
3. Market-specific, state-level and all-India alerts compare against the correct price series (fixtures with known numbers).
4. No re-trigger within 24 hours; triggers again after 24 hours (use time freezing or manual timestamp).
5. A Notification and an email (mail.outbox) are created on trigger, addressed to the right user.
6. A full sync_prices run on fixture data calls evaluate_alerts and the SyncLog still succeeds even if alert evaluation fails (error isolated).
7. The navbar unread count is correct, "mark all read" works, and users can't see others' notifications.
8. Screenshots at 375px and 1280px of /alerts/ and the bell dropdown look clean.
Fix failures and re-run.
```

---

## PHASE 8 — Hindi, About page, polish
*Goal: accessible to more farmers, explains the "why", and feels finished.*

### Prompt 8.1 — i18n, About page, polish (BUILD)
```text
1. Internationalisation: wrap all user-facing strings in templates ({% trans %}/{% blocktrans %}) and Python (gettext_lazy).
   Create Hindi translations (locale/hi/LC_MESSAGES/django.po) for the entire UI. Use clear, simple, farmer-friendly Hindi, not stiff
   literary Hindi. Compile messages. Add LocaleMiddleware, a language switcher (POST to set_language) in the navbar, and store the preference in the profile for logged-in users.
   Commodity names stay as they come from the data (optionally use name_hi if the admin fills it).
   Format numbers with Indian digit grouping (e.g. 1,25,000) via a template filter for ₹ amounts.
2. /about/ page in the same design: sections "The problem" (information asymmetry, limited access, weak bargaining),
   "What is price discovery?", "What is market linkage?", "How MandiLink helps", "Where the data comes from"
   (Agmarknet via data.gov.in, daily, units explained, min/max/modal explained), "How to read a price" and "Limitations"
   (data may be delayed, not all mandis report daily, signals are informational). Use the wording from ARCHITECTURE.md section 1 and keep claims factual
   with no invented statistics.
3. Polish: consistent empty states, loading skeletons, toasts for success/error, favicon + OpenGraph tags, page titles/meta descriptions per page,
   sitemap.xml and robots.txt, and a subtle number count-up on home stat tiles (disabled with prefers-reduced-motion).
4. Accessibility pass: labels, aria attributes on HTMX regions (aria-live for results), keyboard navigation for dropdowns/modals, alt text, focus management.
```

### Prompt 8.2 — Verify polish (VERIFY)
```text
Verify Phase 8.1 and report PASS/FAIL:
1. Switching to Hindi changes nav, buttons, form labels, empty states and the About page; no raw English strings remain on the main pages (crawl /, /prices/, a commodity page, /compare/, /market/, /about/, /accounts/login/ and list any untranslated strings).
2. `<html lang>` updates with the language; Devanagari renders with the correct fallback font.
3. Indian number grouping filter works: 125000 -> 1,25,000; decimals and None handled.
4. /about/ contains all required sections and no invented statistics (list any numbers it contains and where they came from).
5. Page titles and meta descriptions are unique per page; sitemap.xml and robots.txt return 200.
6. Accessibility: run an automated check if available (e.g. axe via a browser tool, or pa11y/lighthouse) on /, /prices/, /compare/, /market/ and report violations; fix all "serious/critical" ones.
7. Keyboard-only walkthrough of the Price Explorer filters and the nav on mobile works (describe steps and result).
8. prefers-reduced-motion disables the count-up animation.
Fix failures and re-run.
```

---

## PHASE 9 — Production hardening and deployment
*Goal: safe, fast, deployable.*

### Prompt 9.1 — Production readiness (BUILD)
```text
Make the project production grade, following ARCHITECTURE.md sections 11, 12, 15.

1. config/settings/prod.py: DEBUG=False, secure cookies, SECURE_SSL_REDIRECT, HSTS, SECURE_PROXY_SSL_HEADER, CSRF_TRUSTED_ORIGINS from env,
   X-Content-Type-Options, referrer policy, clickjacking protection, WhiteNoise with compressed manifest storage, DATABASE_URL (Postgres),
   cache config from CACHE_URL (Redis optional), structured logging to stdout, and Sentry-ready (optional, off by default).
   `python manage.py check --deploy` must be clean.
2. Add a basic Content-Security-Policy that works with our local HTMX/Alpine/Chart.js (note: Alpine may need 'unsafe-eval' unless using the CSP build; prefer Alpine's CSP build if feasible and document the trade-off).
3. Dockerfile (multi-stage, non-root user, gunicorn) and docker-compose.yml (web + postgres + optional redis), with an entrypoint that runs migrate and collectstatic.
4. Scheduled sync: document and provide config for running `python manage.py sync_prices` once or twice a day (cron, or the platform's scheduler), and `expire_listings` daily.
5. DB indexes review: use EXPLAIN on the main queries (latest_prices, daily_average_series, listings filter) and add missing indexes.
6. Custom management command `healthcheck` (DB, cache, last successful sync age) and make /healthz report DB status and last sync age (HTTP 503 if DB is down).
7. GitHub Actions workflow .github/workflows/ci.yml running ruff, makemigrations --check, check --deploy (with dummy env), and pytest with coverage.
8. README.md: what the project is (use the topic explanation), screenshots section, setup, env vars, commands, deployment steps, data source and limitations.
```

### Prompt 9.2 — Verify production readiness (VERIFY)
```text
Verify Phase 9.1 and report PASS/FAIL:
1. `python manage.py check --deploy` is clean when run with the prod settings and dummy env vars.
2. `docker compose up --build` starts web + db; migrations run automatically; /healthz returns 200 with DB status; static files (CSS, JS, fonts) load with correct headers and caching.
3. With DEBUG=False, visiting a missing URL shows the custom 404; raising an error shows the custom 500 and doesn't leak a traceback.
4. Response headers include HSTS (behind proxy header), X-Content-Type-Options, a CSP, and cookies are Secure + HttpOnly (+ SameSite).
5. `grep -R "SECRET_KEY\|api-key\|DATA_GOV_API_KEY"` over tracked files shows no real secrets.
6. Running `sync_prices` inside the container works against the real API and updates the "Last updated" badge on the home page.
7. EXPLAIN output for the three key queries uses indexes (paste the plans); no query on pages takes more than 100 ms with the current dataset.
8. CI workflow runs green locally (simulate with `act` if available, otherwise run the same commands manually).
9. Seeder `seed_demo_history` refuses to run in the prod settings.
10. Load test: 50 concurrent requests to /, /prices/ and a commodity page (use `hey` or `ab` or a Python script) with 0 errors; report p95 latency.
Fix failures and re-run.
```

---

## PHASE 10 — Final QA
*Goal: confirm the whole product works end to end and matches the topic.*

### Prompt 10.1 — End-to-end acceptance test (VERIFY)
```text
Perform final acceptance for MandiLink. Start from a fresh clone in a temp folder and follow ONLY README.md:
install, create .env, migrate, sync_prices, runserver. Fail the check if README steps are wrong or incomplete (then fix README).

Then run these user journeys in a browser (or with the Django test client + Playwright if available) and report PASS/FAIL with screenshots:

A. VISITOR: open / -> search "wheat" (or any commodity that exists) -> open its page -> change state -> switch chart range -> open /compare/ with the CTA ->
   enter quantity and own district -> see ranked markets -> read /about/ -> switch to Hindi and back.
B. FARMER: sign up -> create a price alert -> create a listing with the reference price hint -> see it in /market/ -> receive an offer from a buyer ->
   accept it -> see the buyer's phone only now.
C. BUYER: sign up -> browse /market/ with filters -> open a listing -> send an offer -> see a notification on acceptance -> see the farmer's phone.
D. ADMIN: log in to /admin/ -> add an MSP row for a crop -> verify it appears on that commodity page -> check SyncLog entries -> verify a buyer using the admin and see the Verified badge.
E. ALERT: with a test alert near the current price, run sync_prices and confirm a notification arrives.

Also check the global quality bar from ARCHITECTURE.md section 17:
- pytest green, coverage >= 80% on services and insights, ruff clean, check --deploy clean.
- No hard-coded prices in templates or code; demo data labelled whenever visible.
- Looks good at 375px and 1280px. Lighthouse (or equivalent) scores: Performance >= 85, Accessibility >= 90, Best Practices >= 90 on /, /prices/ and a commodity page.

Finish with: (1) a final PASS/FAIL table, (2) a list of known limitations, (3) a "next steps" list drawn from the Stretch section of ARCHITECTURE.md.
```

---

## Appendix A — If the agent goes off track
Paste this:
```text
Stop. Re-read ARCHITECTURE.md and AGENTS.md. List what you changed in the last step, which files, and whether each change was requested by the current prompt.
Revert anything that was not requested. Then continue only with the current prompt.
```

## Appendix B — If a phase is too big for one go
```text
Split the last prompt into 3 smaller steps and show me the plan first. Wait for my "go" before implementing step 1.
```

## Appendix C — Quick commands you will use
```
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # then add your DATA_GOV_API_KEY
python manage.py migrate
python manage.py sync_prices --limit 500
python manage.py createsuperuser
python manage.py runserver
pytest -q && ruff check .
```
