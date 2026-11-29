"""Expire stale marketplace listings.

Run from cron or a platform scheduler, e.g. once a day.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.utils.translation import gettext_lazy as _

from apps.marketplace.services import expire_old_listings


class Command(BaseCommand):
    help=_("Mark open or reserved listings older than N days as expired.")

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=30,
            help=_("Age in days after which a listing expires (default: 30)."),
        )

    def handle(self, *args, **options):
        days = options["days"]
        if days < 1:
            raise CommandError("--days must be a positive whole number.")
        count = expire_old_listings(days=days)
        self.stdout.write(
            self.style.SUCCESS(f"Expired {count} listing(s) older than {days} days.")
        )
