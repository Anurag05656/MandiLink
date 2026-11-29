"""Management command: python manage.py seed_demo_history --days 45 [--clear]."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils.translation import gettext_lazy as _

from apps.prices.services.demo import clear_demo_history, seed_demo_history


class Command(BaseCommand):
    help=_("Generate demo price history for existing markets (DEBUG only).")

    def add_arguments(self, parser):
        parser.add_argument(
            "--days", type=int, default=45, help=_("Number of past days (default: 45).")
        )
        parser.add_argument(
            "--clear",
            action="store_true",
            help="Delete only source='demo' rows instead of seeding.",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_demo_history is disabled when DEBUG=False.")

        if options["clear"]:
            removed = clear_demo_history()
            self.stdout.write(f"Deleted {removed} demo price rows.")
            return

        try:
            stats = seed_demo_history(days=options["days"])
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            f"Demo history: {stats['combinations']} combinations, "
            f"{stats['created']} created, {stats['updated']} updated, "
            f"{stats['skipped']} skipped (real rows preserved)."
        )
