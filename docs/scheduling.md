# Scheduled jobs

MandiLink stores Agmarknet prices and expires stale marketplace listings on a
schedule. Both commands are idempotent and safe to re-run.

| Command | Recommended schedule | Why |
|---|---|---|
| `python manage.py sync_prices` | 01:15 and 13:15 daily | Agmarknet publishes daily prices; two runs catch late arrivals. |
| `python manage.py expire_listings` | 02:30 daily | Marks old open/reserved listings as expired. |

The platform timezone should be `Asia/Kolkata`. Keep `DATA_GOV_API_KEY`,
`DATABASE_URL` and `SECRET_KEY` in the environment, never in the crontab.

## Cron / VPS

`deploy/crontab` contains both jobs. Install it in the container or on the host:

```sh
mkdir -p /app/logs
crontab /app/deploy/crontab
```

The container image creates `/app/logs` as the non-root `mandilink` user. Use a
supervisor (`cron -f`, systemd, or the platform scheduler) so the daemon stays
alive. If the platform collects scheduler logs, replace the redirections in the
crontab so output goes to stdout instead.

## Free deployment: Render web + Neon Postgres + GitHub Actions

Render's own cron jobs are paid and Render Postgres expires after 30 days. To
stay free permanently, use **Neon** for Postgres, Render's free web service for
the app, and GitHub Actions for scheduling.

Neon's Free plan is permanent, needs no credit card, and does not pause for
inactivity. It includes 1 GB storage and 100 CU-hours per project per month —
plenty for this app. Supabase Free is a fallback, but it pauses after one week
of inactivity. CockroachDB is no longer permanently free for new signups.

Use Neon's **pooled connection string** as the Render web service's
`DATABASE_URL`. The web service entrypoint runs migrations on startup.

GitHub-hosted runners cannot reliably connect to `api.data.gov.in`, and writing
to Neon directly creates a second place to configure `DATABASE_URL`. The free
workflow therefore only makes two authenticated HTTP calls to the Render web
service, which already owns the API key and database:

- `POST /internal/sync-prices/`
- `POST /internal/expire-listings/`

Both endpoints require `X-Sync-Token`. The token is compared with
`hmac.compare_digest`; a missing or wrong token gets `403`. Neither endpoint
accepts user-supplied limits or filters.

[`.github/workflows/scheduled-jobs.yml`](../.github/workflows/scheduled-jobs.yml)
calls these endpoints. GitHub Actions schedules are **UTC**:

| Job | GitHub schedule (UTC) | IST equivalent | Endpoint |
|---|---|---|---|
| Price sync | `45 7,19 * * *` | 13:15 and 01:15 | `POST /internal/sync-prices/` |
| Expire listings | `0 21 * * *` | 02:30 | `POST /internal/expire-listings/` |

Generate one shared token:

```sh
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Add it as the Render environment variable `SYNC_TOKEN`, then create these two
repository secrets in GitHub (**Settings → Secrets and variables → Actions →
New repository secret**):

| Secret | Value |
|---|---|
| `RENDER_URL` | `https://mandilink-ejti.onrender.com` (no trailing slash) |
| `SYNC_TOKEN` | The same token added to Render |

No `DATABASE_URL`, `SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` or
`DATA_GOV_API_KEY` GitHub secret is needed by this workflow. Delete any older
copies if you no longer use them elsewhere.

Each job first calls `/healthz` to wake the sleeping free web service, then
makes the authenticated POST. GitHub Actions free minutes are sufficient for
two short jobs per day. The workflow can also be run manually from **Actions →
Scheduled jobs → Run workflow**.

## Render Blueprint (paid cron jobs)

`render.yaml` at the repo root defines the web service, Postgres database and
two **paid** Render cron jobs. Use it only if you want Render itself to run the
scheduler. Render prompts for the values marked `sync: false` (API key, public
hostname, CSRF origin and SMTP details); none of them are stored in Git.
Cron jobs have a minimum charge of $1/month each.

## Railway / Fly.io

Create two scheduled jobs with the commands and IST schedules in the table at
the top of this file. Each run starts a fresh process with the same environment
as the web service; there is no need to run them inside the web container.

## Verification

For the free setup, open **Actions → Scheduled jobs → Run workflow**, then
check the `sync-prices` job log for:

```json
{"status":"success","job":"sync_prices","fetched":7995,"created":7995,...}
```

The Render service log contains the management command line:

```text
Sync #N: success | fetched=... created=... updated=... skipped=...
```

For the paid Blueprint, use each cron job's **Runs → Trigger Run** page instead.
Then check the web service:

```sh
# Against the deployed service
curl -fsS https://<your-host>/healthz

# Locally, against the same DATABASE_URL
python manage.py sync_prices --limit 5000 --dry-run
python manage.py healthcheck
```

Do not use a small `--limit` for a full audit: `--limit 10` needs about 800 API
pages and will take a long time.

`/healthz` reports the age of the last successful sync. A missing or stale sync
is reported but does not make the web process unhealthy; the site intentionally
keeps serving the last stored prices.
