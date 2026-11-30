# Scheduled jobs

MandiLink stores Agmarknet prices and expires stale marketplace listings on a
schedule. Both commands are idempotent and safe to re-run.

| Command | Recommended schedule | Why |
|---|---|---|
| `python manage.py sync_prices` | 01:15 and 13:15 daily | Agmarknet publishes daily prices; two runs catch late arrivals. |
| `python manage.py expire_listings` | 02:30 daily | Marks old open/reserved listings as expired. |

Prices come from the keyless [api.dharun.dev mirror](api_notes.md), which is
reachable from both GitHub-hosted runners and Render. No price API key or
secret is needed. Keep `DATABASE_URL` and `SECRET_KEY` in the environment,
never in the crontab.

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
the app, and **GitHub-hosted Actions** for scheduling. No self-hosted runner and
no local PC need to stay online.

Neon's Free plan is permanent, needs no credit card, and does not pause for
inactivity. It includes 1 GB storage and 100 CU-hours per project per month —
plenty for this app. Supabase Free is a fallback, but it pauses after one week
of inactivity.

Use Neon's **pooled connection string** as `DATABASE_URL` for both the Render
web service and the GitHub secret.

[`.github/workflows/scheduled-jobs.yml`](../.github/workflows/scheduled-jobs.yml)
uses `runs-on: ubuntu-latest`. Each run checks out the repo, installs the pinned
dependencies, and executes the same management commands against the same Neon
`DATABASE_URL` as the web service.

GitHub Actions schedules are **UTC**:

| Job | GitHub schedule (UTC) | IST equivalent | Command |
|---|---|---|---|
| Price sync | `45 7,19 * * *` | 13:15 and 01:15 | `python manage.py sync_prices --limit 1000` |
| Expire listings | `0 21 * * *` | 02:30 | `python manage.py expire_listings` |

### GitHub secrets

Create these repository secrets in GitHub (**Settings → Secrets and variables
→ Actions → New repository secret**):

| Secret | Value |
|---|---|
| `DATABASE_URL` | Neon **pooled connection string** |
| `SECRET_KEY` | Long random Django key (not `change-me`) |
| `ALLOWED_HOSTS` | Your Render hostname, e.g. `mandilink-ejti.onrender.com` |
| `CSRF_TRUSTED_ORIGINS` | `https://mandilink-ejti.onrender.com` |

Remove obsolete secrets: `DATA_GOV_API_KEY`, `DATA_GOV_RESOURCE_ID`,
`RENDER_URL` and `SYNC_TOKEN`. The workflow does not use any of them; the mirror
is keyless. Also remove any old self-hosted runner from **Settings → Actions →
Runners** once the GitHub-hosted workflow is green.

The workflow sets `PGSSLMODE=require` for Neon and `HEALTH_MAX_SYNC_AGE_HOURS=30`.
GitHub Actions free minutes are sufficient. A full sync makes about 168 small
requests and normally finishes in a few minutes. The workflow can also be run
manually from **Actions → Scheduled jobs → Run workflow**.

## Render Blueprint

[`render.yaml`](../render.yaml) defines only the free **web service**; it does
not provision paid cron jobs or Render Postgres. Supply the Neon pooled string
as `DATABASE_URL` when creating it. Scheduling stays in GitHub Actions.

## Railway / Fly.io

Create two scheduled jobs with the commands and IST schedules in the table at
the top of this file. Each run starts a fresh process with the same environment
as the web service; there is no need to run them inside the web container.

## Verification

Open **Actions → Scheduled jobs → Run workflow**, then check the job log for:

```text
Sync #N: success | fetched=... created=... updated=... skipped=...
```

Then check the web service:

```sh
# Against the deployed service
curl -fsS https://<your-host>/healthz

# Locally, against the same DATABASE_URL
python manage.py sync_prices --limit 10 --dry-run
python manage.py healthcheck
```

`/healthz` reports the age of the last successful sync. A missing or stale sync
is reported but does not make the web process unhealthy; the site intentionally
keeps serving the last stored prices.
