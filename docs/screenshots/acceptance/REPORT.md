# MandiLink final acceptance report

**Date:** 29 Nov 2026  
**Overall:** PASS for the MVP acceptance in this environment, with two explicit limitations at the time: no literal git clone was possible because the source folder has no `.git`, and the live data.gov.in endpoint timed out, so the successful-sync alert journey used a patched data client. The live sync limitation was later resolved; see the post-acceptance update below.

## Setup from README only

A clean, tracked-equivalent copy was created at `C:\Users\anura\AppData\Local\Temp\opencode\mandilink-fresh` (245 files). The README steps were followed in order: create venv, install pinned requirements, copy `.env.example` to `.env`, migrate, `sync_prices`, `tailwind build`, `runserver`. `/healthz` returned 200.

| Item | Result | Evidence |
|---|---|---|
| Install + venv | PASS | Fresh venv, all requirements installed. |
| `.env` from example | PASS | Local `.env` created; real `DATA_GOV_API_KEY` never printed. |
| `migrate` | PASS | Migrations applied cleanly. |
| `sync_prices` | PASS (fail-safe) / live API NOT CERTIFIED | Live call timed out on 4/4 attempts; `Sync #1: failed`; site kept serving last stored data. |
| `tailwind build` | PASS | CSS built from cached CLI after GitHub download failed. |
| `runserver` + healthz | PASS | `http://127.0.0.1:8000/healthz` = 200. |
| Hindi catalog in fresh clone | PASS (fixed) | Compiled `django.mo` is now committed (removed from `.gitignore`); 3 previously failing Hindi tests pass. |

README was fixed to include `python manage.py sync_prices`, its fail-safe behaviour, and a note that the Hindi compiled catalog is included.

## Journey results

| Journey | Result | Notes |
|---|---|---|
| A — Visitor | PASS | 11/11 checks; search → detail → state → 7D/90D → compare CTA → district/quantity → ranked markets → About → Hindi → English; no console errors. |
| B — Farmer | PASS | Signup, alert, listing with DB reference price hint and Demo badge, offer received, accepted, buyer phone revealed only after acceptance. |
| C — Buyer | PASS | Signup, filtered marketplace, offer sent, acceptance notification, farmer phone revealed only after acceptance. |
| D — Admin | PASS | Admin login, official MSP row added, MSP shown on commodity page, SyncLog visible, buyer verified, Verified badge shown to buyer. |
| E — Alert | PASS (simulated sync) | Alert created near current price; patched successful `sync_prices` created one API row and fired notification with ₹3,950/qtl; simulated row removed afterwards. Live sync not certified. |

Screenshots are in `docs/screenshots/acceptance/`:

- A: `A01-home-1280.png` … `A08-about-hindi-1280.png`
- B: `B01-farmer-dashboard.png` … `B06-buyer-phone-visible.png`
- C: `C01-market-filtered.png` … `C04-farmer-phone-visible.png`
- D: `D01-admin-login.png` … `D06-buyer-verified-badge.png`
- E: `E01-alert-created.png`, `E02-alert-notification.png`
- Responsive: `R-home-375/1280.png`, `R-prices-375/1280.png`, `R-detail-375/1280.png`
- Lighthouse JSON: `lighthouse/home.json`, `lighthouse/prices.json`, `lighthouse/detail.json`

## Quality bar

| Gate | Result | Evidence |
|---|---|---|
| `pytest` | PASS | 327 passed. |
| Coverage on `services/` and `insights/` | PASS | Total 92%; lowest relevant module `apps/marketplace/services.py` 85% (≥80%). |
| `ruff check .` | PASS | All checks passed. |
| `manage.py check` | PASS | No issues. |
| `makemigrations --check --dry-run` | PASS | No changes detected. |
| `check --deploy --settings=config.settings.prod` | PASS | Clean with throwaway SECRET_KEY / ALLOWED_HOSTS / CSRF / DATABASE_URL values. |
| No hard-coded prices | PASS | No literal price assignments in `apps/` or templates; `test_no_hardcoded_msp.py` passes. |
| Demo labels | PASS | Demo badge appears on home, explorer, detail, reference price and demo rows; live-looking prices are traceable to DB/API. |
| 375 px / 1280 px UI | PASS | No horizontal overflow, no visible tap target below 44 px, no page errors on `/`, `/prices/`, commodity detail. |
| Lighthouse (mobile, simulated throttling) | PASS | Home 99/100/100, Prices 98/100/100, Detail 98/100/100 (Performance / Accessibility / Best Practices). |

## Fixes made during acceptance

- `README.md`: added `sync_prices` to setup, fail-safe note, Hindi catalog note.
- `.gitignore`: no longer ignores `locale/*/LC_MESSAGES/*.mo`.
- `static/js/commodity_detail.js`: Alpine `destroy()` hook plus disabled chart animation to stop Chart.js drawing into a detached canvas after an HTMX state swap; regression test added.
- `templates/core/home.html`, `templates/prices/_results.html`: 44 px commodity/table-header links; `{% spaceless %}` keeps `/prices/` under the 150 KB raw page budget.
- `templates/prices/detail.html`: darker `.insight-sub` text for AA contrast on the accent card.

## Known limitations

1. **No literal git clone:** source folder has no `.git`; a clean tracked-equivalent copy was used instead.
2. **Live data.gov.in sync:** all live calls timed out during the original acceptance run. Fail-safe logging was verified, and the alert journey used a patched `DataGovClient`. This was later resolved in the post-acceptance update: the API stalls on the default `python-httpx` User-Agent, and `DataGovClient` now sends an explicit `MandiLink/1.0` header; a real unfiltered sync succeeded afterwards.
3. **Containers:** Docker/Docker Compose is unavailable, so the production-style container run was not exercised. `check --deploy` passed with synthetic environment values.
4. **gunicorn on Windows:** importing gunicorn fails because `fcntl` is unavailable; no local production serve was attempted.
5. **Device testing:** responsive checks used Playwright viewports and Lighthouse mobile emulation, not a physical touch device.
6. **Demo data:** 3 real API rows plus 45 days of labelled demo history were used to exercise trends and alerts; demo rows are visibly badged.
7. **Version control:** the source tree is not a git repository, so all fixes are present as uncommitted file changes.

## Next steps (from ARCHITECTURE.md Stretch, after MVP QA)

1. Punjabi language: add locale catalog, switcher option, and i18n tests.
2. Real distance-based transport cost: replace the flat estimate with a validated distance source and tests.
3. CSV export of price history: streamed, bounded, permission-aware export.
4. PWA: installable manifest, service worker, offline cache of last-seen prices.
5. SMS/WhatsApp alerts: **deliberately skipped** — no genuinely free automated path exists for Indian alerts (see decision below).

**Post-acceptance update:** Stretch item 1 (Punjabi) is complete in this working tree: compiled Hindi and Punjabi catalogs, a 738-message Punjabi locale, switcher and profile persistence, the Gurmukhi font stack, rebuilt Tailwind CSS, and `accounts.0002_alter_profile_language` for the new choice. Stretch item 2 (distance-based transport) is also complete: optional ₹/quintal/km rate, cached/throttled OpenStreetMap geocoding plus OSRM road distances, labelled fallback to the flat estimate when a lookup fails, and no invented distances. Stretch item 3 (CSV export) is complete: a bounded public endpoint with state/day filters, Excel-friendly UTF-8 BOM, source/fetch-time traceability, formula-injection neutralisation, demo rows confined to development, and an explicit truncation header when the 10,000-row cap is hit. Stretch item 4 (PWA) is complete: installable manifest, generated 192/512 PNG icons, a root-scoped versioned service worker that caches public price pages offline, an offline notice, CSP `worker-src`/`manifest-src`, and a `PWA_ENABLED` switch. Validation after item 4: 366 tests passed, `ruff check .`, `manage.py check`, `makemigrations --check --dry-run`, and `check --deploy` (with synthetic environment values) all clean. Item 5 (SMS/WhatsApp) was evaluated and deliberately skipped: Indian SMS gateways (e.g. Fast2SMS, SMSUpDates) offer free API keys or trial credits but charge roughly ₹0.11–₹0.25 per message and require DLT registration/templates for compliant alerts; Meta's WhatsApp pricing (checked 2026-11-29) charges for proactive utility/marketing templates, while its free entry-point and 1,000 service-message tiers only cover user-initiated replies. Adding a paid dependency would violate the "free path only" condition, so no provider code, credentials or UI were added. Existing in-app notifications and email remain unchanged. Sources: https://www.fast2sms.com/api-sms/, https://www.smsupdates.com/, https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing. Final validation after the stretch work remains: 367 tests passed, `ruff check .`, `manage.py check`, `makemigrations --check --dry-run`, and `check --deploy` (with synthetic environment values) all clean. **Live data correction (2026-11-29):** the data.gov.in resource was stalling on the default `python-httpx` User-Agent; `DataGovClient` now sends an explicit `MandiLink/1.0` header. A real unfiltered `sync_prices --limit 5000` then succeeded (`Sync #7`: 7,995 rows fetched/created), demo rows were removed, and the UI now shows live Agmarknet data from 21 reporting states/UTs, 167 commodities and 609 mandis. The resource is a current-day snapshot, so trend/movers need daily syncs to build history; no prices are invented for states that did not report.

**Marketplace note:** the public marketplace had zero farmer listings in this working database, which is correct for a user-generated area — applying any filter therefore showed the empty state. A real listing was created for the existing farmer account (`anuragmishra05656@gmail.com`) using the live 29 Nov 2026 Agmarknet modal price of ₹5,600/qtl for Bengal Gram (Gram)(Whole) at Kondapi Apmc, 5 qtl, Andhra Pradesh / Prakasam. The commodity, state and district filters now populate and return that listing; price and quantity values remain DB-backed rather than hard-coded.

**Placeholder correction:** placeholder text now uses one global `@layer base` rule in `tailwind.src.css` (`input::placeholder, textarea::placeholder` → `var(--color-muted)`, `opacity: 1`). Per-field `placeholder:text-muted` utilities were removed, so the search, compare, listing-form and textarea fields all share the AA-safe `#6B7266` colour on cream and white surfaces instead of Tailwind's 50%-opacity default. Tailwind CSS was rebuilt and two regression tests were added.

**Toast auto-dismiss:** Django messages (including "You are signed in.") now use a dependency-free `static/js/toasts.js` instead of Alpine `x-show`, which did not reliably hide the toast in the live browser. Every toast auto-hides after 3 seconds, pauses while hovered or focused, and still supports manual dismissal. Verified in the browser after a real login; the temporary test account was deleted afterwards.

**Auth input styling:** the sign-in password field and every password-reset/change input now share the exact `INPUT_CLASS` used by email and other text fields (`min-h-12`, `rounded-xl`, `border-line`, `bg-cream`, `px-3`, `text-base`). Django's built-in `PasswordResetForm`, `PasswordChangeForm` and `SetPasswordForm` are wrapped by styled subclasses wired into the views, and `EmailAuthenticationForm` now styles its password widget too. Verified at 48px height with cream background on login, reset request and reset confirmation pages.

**Auth form separator:** the full-width divider above the submit row was removed from the account forms and replaced with a clean 24px gap. Verified on sign-in and reset-password pages (computed `border-top-width: 0px`); the same pattern is now consistent on signup, change-password and profile forms.

**Password-reset delivery:** `EMAIL_HOST` and friends in `.env` now take priority over the `EMAIL_URL` console fallback, and `DEFAULT_FROM_EMAIL` is read from `.env`. Django's built-in reset form normally swallows SMTP failures; `StyledPasswordResetForm.send_mail()` now propagates them so `StyledPasswordResetView` shows a friendly inline error instead of a false "link sent" page. `EMAIL_HOST_USER` and `DEFAULT_FROM_EMAIL` were aligned to the same Gmail account used to create the app password. SMTP login and end-to-end reset delivery were verified in the browser with no server-side send error; the failure path was also verified separately.

**Password guidance:** Django's four validator bullets are replaced by one compact hint — "Use 8+ characters. Avoid common, numeric, or personal details." — rendered as a cream info chip with a small shield icon. The confirmation field no longer repeats the guidance. Verified on the reset-confirmation page in the browser: one line, cream background, 8px radius, no old validator text, no console errors. The hint is intentionally absent on sign-in (users already know their password) and retained on sign-up and password/reset forms; browser verification showed 0 hints on `/accounts/login/` and 1 on `/accounts/signup/`.

**Current-password reuse:** `StyledPasswordChangeForm.clean()` now rejects a new password that matches the account's current password and shows "Choose a new password different from your current password." under the new-password field. Verified in the browser with a temporary account: submission stayed on the form, the red inline error appeared, the password hash was unchanged, and there were no console errors.
