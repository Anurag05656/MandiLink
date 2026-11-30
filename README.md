# MandiLink

**Know your price before you sell. Find who will pay it.**

MandiLink is a Django web app that strengthens **market linkages and price discovery for farmers**.
A *mandi* is a wholesale agricultural market. *Price discovery* means seeing what produce actually
traded for across nearby mandis, rather than accepting the first quote you hear. *Market linkage*
means connecting a farmer to buyers beyond the nearest one or two mandis, with enough information
to choose where to sell. MandiLink shows real daily Agmarknet prices (via a data.gov.in mirror), compares
them with MSP and a 30-day average, and adds a marketplace where farmers list produce and buyers
send offers.

The project is complete through **Phase 10** (production hardening, deployment and final QA).
[`ARCHITECTURE.md`](ARCHITECTURE.md) remains the single source of truth.

---

## Stack

| Layer | Choice |
|---|---|
| Language / framework | Python 3.12, Django 5.2 |
| Frontend | HTMX, Alpine.js, Tailwind CSS, Chart.js (no React, no jQuery, no Bootstrap) |
| Database | SQLite in development, PostgreSQL in production |
| Serving | gunicorn + WhiteNoise |
| Config | django-environ (`.env`) |
| Quality | pytest, pytest-django, pytest-cov, ruff |
| Containers | Multi-stage Dockerfile, Docker Compose (Postgres, optional Redis) |

Tailwind is built with **`django-tailwind-cli`** (standalone CLI, no Node.js or `package.json`).
HTMX 2.0.4, Alpine.js 3.14.3 and Chart.js 4.4.7 are vendored in `static/vendor/js/`; nothing loads
JavaScript from a CDN at runtime.

---

## Screenshots

Captured at 1280 px from the running app (`docs/screenshots/`):

| Dashboard | Price Explorer |
|---|---|
| ![MandiLink dashboard](docs/screenshots/home.png) | ![Price Explorer](docs/screenshots/price-explorer.png) |

| Commodity detail | Best Market Finder |
|---|---|
| ![Commodity detail with trend chart](docs/screenshots/commodity-detail.png) | ![Best Market Finder](docs/screenshots/best-market-finder.png) |

![Marketplace listings](docs/screenshots/marketplace.png)

The UI is mobile-first, available in English, हिंदी and ਪੰਜਾਬੀ, and respects
`prefers-reduced-motion`.

---

## Requirements

- Python **3.12**
- Git
- Internet access on first run (Tailwind CLI download and the Agmarknet mirror sync)
- Optional: Docker + Docker Compose for production-style local runs

---

## Development setup

### 1. Create and activate a virtual environment

**Windows (PowerShell)**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks the script, run once:
`Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`

**Windows (cmd)**

```bat
python -m venv .venv
.venv\Scripts\activate.bat
```

**macOS / Linux**

```bash
python3.12 -m venv .venv
source .venv/bin/activate
```

### 2. Install dependencies

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Create your local environment file

```bash
cp .env.example .env        # Windows: copy .env.example .env
```

The app runs with the development defaults. Live prices need no API key: the keyless
[api.dharun.dev mirror](docs/api_notes.md) is used. `.env` is git-ignored: **never commit it
and never put secrets in code or templates.**

### 4. Apply migrations, sync prices, build CSS, run

```bash
python manage.py migrate
python manage.py sync_prices
python manage.py tailwind build
python manage.py runserver
```

`sync_prices` needs internet access but no credential. If the mirror is unavailable, the command
records a failed `SyncLog` and leaves previously stored prices untouched; you can still start the
site. Open <http://127.0.0.1:8000/>. Hindi and Punjabi translations ship as
compiled catalogs, so no gettext toolchain is needed. After editing a `.po` file, run
`python scripts/compile_translations.py` to regenerate the `.mo` files. The readiness probe is at
<http://127.0.0.1:8000/healthz> (also available at `/health` for generic monitors) and reports
database, cache and last-sync status.

`python manage.py sync_prices` fetches the unfiltered all-India snapshot. The client lists the
day's commodities, fetches each partition with `limit=1000`, and fails the sync if any partition is
truncated. The mirror refreshes every three hours and holds a daily snapshot, so run the sync each
day to build trend history; only states that reported that day appear in the filters.

The Best Market Finder can measure real road distances when you enter a ₹/quintal/km rate. It uses
the free OpenStreetMap Nominatim and OSRM endpoints, caches results for 30 days and throttles
requests. If a lookup fails, MandiLink uses your flat estimate for that row and labels it clearly;
it never invents a distance.

Each commodity page has a **Download price history (CSV)** link. It exports at most 365 days and
10,000 visible rows, with state and day filters, a UTF-8 BOM for Excel, and columns for source and
fetch time. Demo rows are labelled and only included in development.

The installable PWA caches only public price pages and static assets, so last-seen prices remain
available offline; account, alert, marketplace and CSV paths are never cached. Service-worker
updates are versioned, and the CSP allows its manifest and worker. Icons can be regenerated with
`python scripts/generate_pwa_icons.py`.

SMS/WhatsApp alerts are intentionally not included: no free automated channel exists for Indian
numbers (SMS gateways charge per message and need DLT templates; WhatsApp charges for proactive
alerts). Price alerts stay in the app and in email.

To reproduce the production CSP locally:

```powershell
$env:CSP_ENABLED='True'
python manage.py runserver
```

---

## Environment variables

Settings are split as `config/settings/{base,dev,prod}.py`. `manage.py` defaults to
`config.settings.dev`; `config/wsgi.py` and `config/asgi.py` default to `config.settings.prod`.

| Key | Purpose | Dev default |
|---|---|---|
| `DEBUG` | Debug mode | `True` |
| `SECRET_KEY` | Django secret key | development-only default (refused in prod) |
| `ALLOWED_HOSTS` | Comma-separated hosts | `localhost,127.0.0.1` |
| `DATABASE_URL` | Database connection | `sqlite:///db.sqlite3` |
| `CACHE_URL` | Cache backend | `locmemcache://` |
| `EMAIL_URL` | django-environ email backend | `consolemail://` (prints to console) |
| `EMAIL_HOST` | SMTP host; takes priority over `EMAIL_URL` | empty |
| `EMAIL_PORT` / `EMAIL_USE_TLS` / `EMAIL_USE_SSL` | SMTP transport | `587` / `True` / `False` |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | SMTP credentials | empty |
| `DEFAULT_FROM_EMAIL` | Password-reset sender | `MandiLink <no-reply@mandilink.local>` |
| `DEFAULT_STATE` | Optional state pre-filter (prices need no API key) | empty |
| `CSRF_TRUSTED_ORIGINS` | Production HTTPS origins | empty (required in prod) |
| `SECURE_HSTS_SECONDS` | HSTS max age | `31536000` |
| `LOG_LEVEL` | Structured log level | `INFO` |
| `HEALTH_MAX_SYNC_AGE_HOURS` | Sync age considered stale | `36` |
| `DISTANCE_GEOCODE_URL` | Nominatim geocoding endpoint | public OSM endpoint |
| `DISTANCE_ROUTE_URL` | OSRM routing endpoint | public OSRM demo endpoint |
| `DISTANCE_CACHE_TTL` | Geocode/route cache lifetime (seconds) | `2592000` |
| `DISTANCE_MIN_INTERVAL_SECONDS` | Throttle between shared-provider calls | `1` |
| `DISTANCE_USER_AGENT` | User-Agent sent to the shared providers | `MandiLink/1.0 …` |
| `DISTANCE_TIMEOUT` / `DISTANCE_MAX_KM` | HTTP timeout / plausible-route ceiling | `8` / `4000` |
| `PWA_ENABLED` | Installable app + offline price cache | `False` in `DEBUG`, `True` otherwise |
| `CSP_ENABLED` | Enable the CSP header | `False` (prod forces `True`) |
| `SENTRY_DSN` | Sentry DSN; empty disables Sentry | empty |
| `SENTRY_ENVIRONMENT` | Sentry environment label | `production` |
| `SENTRY_RELEASE` | Sentry release label | empty |
| `SENTRY_TRACES_SAMPLE_RATE` | Sentry tracing sample rate | `0` |

Password-reset delivery uses SMTP whenever `EMAIL_HOST` is set; otherwise it falls back
to `EMAIL_URL` (console backend by default in a fresh dev setup). A failed SMTP send is
reported on the reset form instead of showing a server error.

Generate a production secret with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

---

## Everyday commands

```bash
python manage.py check
python manage.py check --deploy --settings=config.settings.prod
python manage.py makemigrations --check --dry-run
python manage.py migrate
python manage.py runserver

python manage.py sync_prices [--state X] [--commodity Y] [--limit 1-1000] [--dry-run]
python manage.py seed_demo_history --days 45   # development only
python manage.py import_msp path/to/official-msp.csv
python manage.py expire_listings
python manage.py healthcheck

pytest                          # test suite
pytest --cov=apps               # with coverage
ruff check .                    # lint
python manage.py tailwind build # after template/style changes; CI builds it before tests
```

Production `check --deploy` needs dummy env values in CI and real values in deployment:

```bash
SECRET_KEY=<long-random-key> \
ALLOWED_HOSTS=mandilink.example \
CSRF_TRUSTED_ORIGINS=https://mandilink.example \
DATABASE_URL=postgres://user:pass@localhost:5432/mandilink \
python manage.py check --deploy --settings=config.settings.prod
```

---

## Data, sync and scheduling

- Prices are **rupees per quintal (100 kg)**. The UI may also show ₹/kg (divide by 100).
- Real data comes from **Agmarknet via api.dharun.dev**, a keyless mirror of the official data.gov.in resource. Prices are never hard-coded.
- Demo data is `source='demo'`, generated only by `seed_demo_history`, refused when
  `DEBUG=False`, and labelled "Demo data" in the UI.
- MSP values are entered by an administrator from official sources; MandiLink never invents them.
- Sync is idempotent and fails safe: errors are recorded in `SyncLog` and the site keeps serving
  the last stored data. A "Last updated" badge shows the latest successful sync and arrival date.
- Every page showing prices states how fresh they are.

`deploy/crontab` schedules `sync_prices` at 01:15 and 13:15 and `expire_listings` at 02:30 daily.
On the free Render setup, GitHub-hosted Actions creates the same two scheduled jobs; no
self-hosted runner is needed. [`render.yaml`](render.yaml) defines only the free web service.
See [`docs/scheduling.md`](docs/scheduling.md) for cron, GitHub Actions, Railway/Fly.io setup
and verification. Query-plan evidence for the main filters is in
[`docs/performance.md`](docs/performance.md).

---

## Deployment

### Docker Compose

```bash
cp .env.example .env
# Edit .env: set SECRET_KEY, ALLOWED_HOSTS, CSRF_TRUSTED_ORIGINS, POSTGRES_PASSWORD.
docker compose up -d --build
```

`web` runs gunicorn + WhiteNoise as a non-root user. The entrypoint runs `migrate` and
`collectstatic` before starting the server. Postgres is healthy-gated; Redis is optional:

```bash
# Optional Redis cache
CACHE_URL=redis://redis:6379/1 docker compose --profile redis up -d
```

`SECURE_PROXY_SSL_HEADER` trusts `X-Forwarded-Proto: https`, so terminate TLS at a reverse proxy
or platform load balancer. Set `CSRF_TRUSTED_ORIGINS` to the public `https://` origin.

### Render free deployment

Render's own cron jobs are paid, so the free setup uses GitHub-hosted Actions as
the scheduler. Deploy the web service on Render and use Neon for permanent free
Postgres:

1. **New → Web Service**: connect `Anurag05656/MandiLink`, branch `main`,
   runtime **Docker**, free plan, region Singapore, health check `/healthz`.
2. Create a permanent free Postgres database on **Neon**. Copy Neon's **pooled
   connection string** into the web service's `DATABASE_URL` environment
   variable. Neon Free does not expire or pause for inactivity; Render Postgres
   expires after 30 days.
3. Set the web service environment variables: `DJANGO_SETTINGS_MODULE`,
   `SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `CACHE_URL`,
   `SECURE_HSTS_SECONDS`, `LOG_LEVEL`, `HEALTH_MAX_SYNC_AGE_HOURS` and the SMTP
   variables from `.env.example`. No price API key is needed.
4. Add these GitHub repository secrets: `DATABASE_URL` (the same Neon pooled
   string) and `SECRET_KEY`. `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` are
   optional there because scheduled commands serve no HTTP; they fall back to
   `mandilink-ejti.onrender.com` when unset. Remove old `DATA_GOV_API_KEY`,
   `DATA_GOV_RESOURCE_ID`, `RENDER_URL`, `SYNC_TOKEN` and any self-hosted runner.
5. [`scheduled-jobs.yml`](.github/workflows/scheduled-jobs.yml) runs
   `sync_prices --limit 1000` at 13:15 and 01:15 IST and `expire_listings` at
   02:30 IST on `ubuntu-latest`. It fails with a named error if a required
   secret is missing, checks that the schema is migrated, and prints the
   health-check JSON afterwards so the log shows data freshness. Trigger it once
   from **Actions → Scheduled jobs → Run workflow**, then check
   `https://<your-host>/healthz`.

See [`docs/scheduling.md`](docs/scheduling.md) for every value and verification
steps.

### Render Blueprint

[`render.yaml`](render.yaml) provisions only the free web service; you supply the
Neon `DATABASE_URL`. Scheduling remains in GitHub Actions — the Blueprint does
not create paid cron jobs or Render Postgres.

### Manual / platform deployment

1. Provision PostgreSQL and set `DATABASE_URL` (SQLite is refused in production).
2. Set `SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` and optionally `CACHE_URL` (Redis)
   from the platform's secret store.
3. Run `tailwind build`, `collectstatic --noinput` and `migrate --noinput` in the image build or
   release phase.
4. Start gunicorn: `gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3`.
5. Point the platform health check at `/healthz`.
6. Add the two scheduled jobs from [`docs/scheduling.md`](docs/scheduling.md).
7. Run `python manage.py check --deploy --settings=config.settings.prod` in the release phase.

Logs are JSON lines on stdout. Sentry is off unless `SENTRY_DSN` is set; deployments that want it
must also add `sentry-sdk` to their image.

### Content-Security-Policy

Production sends a nonce-based CSP per request. `request.csp_nonce` is exposed to templates and
inline scripts use `nonce="{{ csp_nonce }}"`. External local scripts, styles and fonts are
allow-listed; dynamic Chart.js loading from `static/` is allowed by `script-src 'self'`.

Alpine's **CSP build** avoids `'unsafe-eval'`, but this app uses Alpine expressions with globals,
optional chaining and arrow functions that the CSP build explicitly does not support. Rewriting
them into `Alpine.data()` components would be a large, separate change. The current policy keeps
the full Alpine build and therefore includes `'unsafe-eval'` for Alpine expressions and htmx
`hx-on` handlers, while still blocking inline event attributes and nonce-less inline scripts.
This trade-off is deliberate and should be revisited if the inline expressions are extracted.

---

## Project layout

```
manage.py
config/
  settings/{base,dev,prod}.py
  middleware.py  context_processors.py  logging.py  sentry.py
  urls.py  wsgi.py  asgi.py
apps/
  core/          # landing, about, health, sitemap, robots, error pages
  prices/        # Commodity, Market, PriceRecord, MSP, SyncLog, sync pipeline
  insights/      # pure analytics functions (trend, spread, signal, best market)
  accounts/      # Profile, auth, roles, language persistence
  marketplace/   # Listing, Inquiry
  alerts/        # PriceAlert, Notification
templates/
  base.html  partials/  components/  <app>/...
static/
  vendor/js/  js/  css/
deploy/crontab  render.yaml
docs/scheduling.md  docs/performance.md  docs/screenshots/
tests/
```

---

## CI

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on pushes and pull requests:

- `ruff check .`
- `python manage.py makemigrations --check --dry-run`
- `python manage.py check --deploy --settings=config.settings.prod` with dummy env values
- `pytest --cov=apps` with an XML coverage artifact

---

## Limitations

- Agmarknet data is daily and can be late or missing for a mandi; freshness badges make this
  visible. "No stored prices" means no imported rows, not that no trading happened.
- Sell signals and market rankings are informational only — **not financial advice**.
- MSP is a floor reference, not a guaranteed price, and only appears when an admin has entered it.
- Transport cost in Best Market Finder is an estimate supplied by the user, not a live rate.
- Contact numbers stay hidden until a buyer's inquiry is accepted.
- The app is not a commodity exchange and does not execute trades.
