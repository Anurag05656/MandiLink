"""Check database, cache and the age of the last successful price sync."""

from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from apps.core.services import system_health


class Command(BaseCommand):
    help = "Report database, cache and price-sync freshness as structured JSON."

    def add_arguments(self, parser):
        parser.add_argument(
            "--max-sync-age-hours",
            type=float,
            default=None,
            help="Override HEALTH_MAX_SYNC_AGE_HOURS for this run.",
        )

    def handle(self, *args, **options):
        report = system_health(max_sync_age_hours=options["max_sync_age_hours"])
        self.stdout.write(json.dumps(report, sort_keys=True))

        sync = report["sync"]
        if sync["status"] == "stale":
            self.stderr.write(
                f"Warning: last successful sync is {sync['age_hours']} hours old "
                f"(limit {sync['max_age_hours']})."
            )

        if report["status"] != "ok" or sync["status"] == "unavailable":
            raise CommandError("healthcheck failed: database, cache or sync lookup is unavailable")
