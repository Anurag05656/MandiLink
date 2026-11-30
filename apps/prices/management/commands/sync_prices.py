"""Management command: python manage.py sync_prices [options]."""
from django.core.management.base import BaseCommand, CommandError
from django.utils.translation import gettext as _

from apps.prices.models import SyncStatus
from apps.prices.services.sync import run_sync


class Command(BaseCommand):
    help = _("Fetch daily mandi prices from the Agmarknet mirror and upsert them idempotently.")

    def add_arguments(self, parser):
        parser.add_argument("--state", default=None, help=_("Only sync this state."))
        parser.add_argument(
            "--commodity", default=None, help=_("Only sync this commodity.")
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help=_("Rows per commodity request (1-1000; default: 1000)."),
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help=_("Fetch and count rows without writing price data."),
        )

    def handle(self, *args, **options):
        log = run_sync(
            state=options["state"],
            commodity=options["commodity"],
            limit=options["limit"],
            dry_run=options["dry_run"],
        )
        self.stdout.write(
            f"Sync #{log.pk}: {log.status} | fetched={log.rows_fetched} "
            f"created={log.rows_created} updated={log.rows_updated} "
            f"skipped={log.rows_skipped}"
        )
        if log.error:
            self.stderr.write(f"Sync error: {log.error}")
        # The site keeps serving the previous day on failure, but a scheduler
        # run must go red so the failure is not silent.
        if log.status == SyncStatus.FAILED:
            raise CommandError(
                f"Sync #{log.pk} failed; stored prices were left unchanged."
            )
