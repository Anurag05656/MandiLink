"""Management command: python manage.py import_msp path/to/file.csv."""
from django.core.management.base import BaseCommand, CommandError
from django.utils.translation import gettext_lazy as _

from apps.prices.services.msp import import_msp_csv


class Command(BaseCommand):
    help = (
        "Import admin-supplied MSP values from CSV. "
        "Columns: commodity,season,marketing_year,price_per_quintal,source_url."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "path",
            help=_("Path to the CSV file containing official MSP rows."),
        )

    def handle(self, *args, **options):
        try:
            stats = import_msp_csv(options["path"])
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            f"MSP import: {stats['created']} created, {stats['updated']} updated, "
            f"{stats['skipped']} unchanged, {stats['rejected']} rejected"
        )
        for error in stats["errors"]:
            self.stderr.write(error)
        if stats["errors"]:
            self.stdout.write(f"Completed with {len(stats['errors'])} row error(s).")
