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

## Render (recommended)

`render.yaml` at the repo root defines the web service, Postgres database and
two cron jobs. Create a **Blueprint** from the repository in the Render
dashboard. Render prompts for the values marked `sync: false` (API key, public
hostname, CSRF origin and SMTP details); none of them are stored in Git.

Render cron schedules use **UTC**. The Blueprint converts the IST times above:

| Job | Render schedule (UTC) | IST equivalent | Command |
|---|---|---|---|
| Price sync | `45 7,19 * * *` | 13:15 and 01:15 | `python manage.py sync_prices --limit 5000` |
| Expire listings | `0 21 * * *` | 02:30 | `python manage.py expire_listings` |

The sync is unfiltered, so it fetches all states/commodities from Agmarknet.
`--limit 5000` is the page size only; the client still paginates until the API
returns a short page. Render guarantees a single active run per cron job and
delays a scheduled run if the previous one is still active. Cron jobs have a
minimum charge of $1/month each.

If you prefer to create the jobs manually, use the same commands and schedules
in the Render dashboard and attach the same environment group as the web
service.

## Railway / Fly.io

Create two scheduled jobs with the commands and IST schedules in the table at
the top of this file. Each run starts a fresh process with the same environment
as the web service; there is no need to run them inside the web container.

## Verification

After the Blueprint deploys, open each cron job's **Runs** page in Render and
click **Trigger Run**. Then check the web service:

```sh
# Against the deployed service
curl -fsS https://<your-host>/healthz

# Locally, against the same DATABASE_URL
python manage.py sync_prices --limit 10 --dry-run
python manage.py healthcheck
```

`/healthz` reports the age of the last successful sync. The Blueprint sets
`HEALTH_MAX_SYNC_AGE_HOURS=30`, so a missed daily sync is visible quickly. A
missing or stale sync is reported but does not make the web process unhealthy;
the site intentionally keeps serving the last stored prices.
