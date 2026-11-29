# AGENTS.md — MandiLink working rules

`ARCHITECTURE.md` is the single source of truth (stack, structure, data model, routes, design,
security). If code and the architecture disagree, fix the code — or update the architecture
deliberately. Re-read it at the start of every phase.

## Stack (do not substitute)

- Python 3.12, Django 5.x.
- Frontend: HTMX + Alpine.js, Tailwind CSS (via `django-tailwind-cli` or standalone CLI), Chart.js.
- DB: PostgreSQL in prod, SQLite in dev.
- Serving/ops: WhiteNoise, gunicorn, django-environ.
- Libraries: httpx, pytest, pytest-django, ruff. Dependencies pinned in `requirements.txt`.
- **Forbidden:** React, jQuery, Bootstrap, Celery, heavy admin themes. No SPA, no Node build pipeline.

## Structure

- Apps live in `apps/`: `core`, `prices`, `insights`, `accounts`, `marketplace`, `alerts`.
- Settings are split: `config/settings/{base,dev,prod}.py`.
- Templates in `templates/` (`base.html`, `partials/`, `components/`, per-app folders); static in `static/`.
- Tests in `tests/`.

## Code rules

- Business logic goes in `services.py` or `apps/insights` as plain, testable functions. **Views stay thin** —
  they parse input, call a service, pick a template.
- Insights are pure functions with no ORM calls where practical: latest price per market, averages,
  % change over n days, spread, 30-day volatility, sell signal, MSP gap, best market finder, freshness.
- All prices are `DecimalField(max_digits=10, decimal_places=2)` in **₹ per quintal (100 kg)**.
  UI may also show ₹/kg (divide by 100).
- HTMX partials return HTML fragments so filtering never reloads the full page.

## Data rules

- **Never hard-code fake prices.** Real data comes from data.gov.in (Agmarknet daily mandi prices).
- Demo data must be flagged `source='demo'`, generated only by `seed_demo_history`, refused when
  `DEBUG=False`, and clearly labelled with a "Demo data" badge in the UI.
- Sync is idempotent (unique constraint on market/commodity/variety/grade/arrival_date) and fails safe:
  errors are recorded in `SyncLog`, the site keeps serving the last stored data.
- Never invent MSP values — MSP rows are entered by the admin from official sources.
- Treat empty/non-numeric prices as null; parse `arrival_date` as DD/MM/YYYY.
- Always show data freshness ("Last updated" from the latest successful `SyncLog` and latest `arrival_date`).

## Config and security

- Never commit secrets. All config comes from `.env` via django-environ; keep `.env.example` current.
- `DATA_GOV_API_KEY` never appears in templates, JS, logs, or error messages.
- CSRF on every form, including HTMX (token via `hx-headers`).
- Authorization on every write: only the owner edits a listing, only the listing owner answers inquiries,
  only the buyer withdraws an offer.
- Phone/contact details are hidden until an inquiry is `accepted`.
- Rate-limit signup/login/inquiry creation with a simple cache-based throttle.
- Validate and bound all numeric input; escape output (Django default); no `|safe` on user content.
- Prod must pass `python manage.py check --deploy`.

## Process

- **Work phase by phase.** Only do what the current prompt asks. Do not start later phases or "helpfully"
  add stretch features.
- After every task run: `python manage.py check`, `ruff check .`, and the tests. Fix what breaks before reporting.
- Keep the UI mobile-first, accessible (WCAG AA, 44px targets, visible focus), and consistent with the
  design tokens in §10 (cream `#FAF8F3`, forest green `#1F5C3A`, amber `#E0A030`, Fraunces/Inter).
- Never use `|safe` on user content; charts must have a text summary.

## Phase roadmap (architecture §16) — stop at the current phase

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

## Definition of done (every phase)

`pytest` green, `ruff` clean, `manage.py check` clean (and `check --deploy` for prod-facing work),
`makemigrations --check` clean, every number on screen traceable to the DB or API, UI good at 375 px and 1280 px.
