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

## Render / Railway / Fly.io

Create two scheduled jobs with the same commands and cron expressions:

- `15 1,13 * * *` → `python manage.py sync_prices`
- `30 2 * * *` → `python manage.py expire_listings`

Each run starts a fresh process with the same environment as the web service.
There is no need to run these inside the web container.

## Verification

```sh
python manage.py sync_prices --limit 10 --dry-run
python manage.py healthcheck
```

`healthcheck` reports the age of the last successful sync. A missing or stale
sync is reported as `missing`/`stale` but does not make the web process
unhealthy; the site intentionally keeps serving the last stored prices.
