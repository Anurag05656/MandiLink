"""Models for the prices app.

All monetary values are ``DecimalField(max_digits=10, decimal_places=2)`` in ₹ per
quintal (100 kg), as specified in ARCHITECTURE.md §6. Prices arrive from the
Agmarknet mirror (``source='api'``) or from clearly-labelled demo seeding
(``source='demo'``); the UI must label demo rows.
"""

from __future__ import annotations

from django.db import models
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _

PRICE_FIELD_KWARGS = {"max_digits": 10, "decimal_places": 2}


class SourceChoices(models.TextChoices):
    """Where a price row came from. Demo rows must always be labelled in the UI."""

    API = "api", _("Agmarknet mirror API")
    DEMO = "demo", _("Demo data")


class SyncStatus(models.TextChoices):
    """Lifecycle of a sync run, recorded in :class:`SyncLog`."""

    RUNNING = "running", _("Running")
    SUCCESS = "success", _("Success")
    FAILED = "failed", _("Failed")


class Commodity(models.Model):
    """A commodity name shared by all markets (e.g. ``Bajra(Pearl Millet/Cumbu)``)."""

    name = models.CharField(
        max_length=200,
        unique=True,
        verbose_name=_("Name"),
        help_text=_("Name as supplied by the API, preserved for display."),
    )
    slug = models.SlugField(
        max_length=255,
        unique=True,
        blank=True,
        verbose_name=_("Slug"),
        help_text=_("Generated from the name; collisions get a numeric suffix."),
    )
    name_hi = models.CharField(
        max_length=200,
        blank=True,
        default="",
        verbose_name=_("Name (Hindi)"),
    )
    category = models.CharField(
        max_length=100,
        blank=True,
        default="",
        verbose_name=_("Category"),
        help_text=_("Optional grouping set by an admin, never inferred from the API."),
    )

    class Meta:
        ordering = ["name"]
        verbose_name=_("commodity")
        verbose_name_plural = "commodities"

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        """Generate/refresh the slug when the row is new or its name changed."""
        previous_name = None
        if self.pk is not None:
            previous_name = (
                type(self)
                .objects.filter(pk=self.pk)
                .values_list("name", flat=True)
                .first()
            )
        if not self.slug or previous_name != self.name:
            self.slug = self._available_slug(self.name, exclude_pk=self.pk)
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | {"slug"}
        super().save(*args, **kwargs)

    @classmethod
    def _available_slug(cls, name: str, exclude_pk: int | None = None) -> str:
        """Return a unique slug, appending -2, -3, ... on collisions."""
        base = slugify(name)[:255].rstrip("-") or "commodity"
        candidates = cls.objects.all()
        if exclude_pk is not None:
            candidates = candidates.exclude(pk=exclude_pk)

        slug = base
        suffix = 2
        while candidates.filter(slug=slug).exists():
            tail = f"-{suffix}"
            slug = f"{base[: 255 - len(tail)]}{tail}"
            suffix += 1
        return slug


class Market(models.Model):
    """A physical mandi, identified by state + district + name."""

    state = models.CharField(max_length=100, verbose_name=_("State"))
    district = models.CharField(max_length=100, verbose_name=_("District"))
    name = models.CharField(max_length=200, verbose_name=_("Market"))

    class Meta:
        ordering = ["state", "district", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["state", "district", "name"],
                name="prices_market_unique_identity",
            ),
        ]
        indexes = [
            models.Index(fields=["state"], name="prices_market_state_idx"),
            models.Index(fields=["district"], name="prices_market_district_idx"),
        ]
        verbose_name=_("market")
        verbose_name_plural = "markets"

    def __str__(self) -> str:
        return f"{self.name}, {self.district}, {self.state}"


class PriceRecord(models.Model):
    """One day's price row for a commodity/variety/grade at a market."""

    commodity = models.ForeignKey(
        Commodity,
        on_delete=models.CASCADE,
        related_name="price_records",
        verbose_name=_("Commodity"),
    )
    market = models.ForeignKey(
        Market,
        on_delete=models.CASCADE,
        related_name="price_records",
        verbose_name=_("Market"),
    )
    variety = models.CharField(
        max_length=100, blank=True, default="", verbose_name=_("Variety")
    )
    grade = models.CharField(max_length=100, blank=True, default="", verbose_name=_("Grade"))
    arrival_date = models.DateField(verbose_name=_("Arrival date"))
    min_price = models.DecimalField(
        **PRICE_FIELD_KWARGS, null=True, blank=True, verbose_name=_("Min price (₹/qtl)")
    )
    max_price = models.DecimalField(
        **PRICE_FIELD_KWARGS, null=True, blank=True, verbose_name=_("Max price (₹/qtl)")
    )
    modal_price = models.DecimalField(
        **PRICE_FIELD_KWARGS, null=True, blank=True, verbose_name=_("Modal price (₹/qtl)")
    )
    source = models.CharField(
        max_length=10,
        choices=SourceChoices.choices,
        default=SourceChoices.API,
        verbose_name=_("Source"),
    )
    fetched_at = models.DateTimeField(
        default=timezone.now,
        verbose_name=_("Fetched at"),
        help_text=_("When MandiLink retrieved this row; set explicitly by the sync."),
    )

    class Meta:
        ordering = ["-arrival_date", "market__name", "commodity__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["market", "commodity", "variety", "grade", "arrival_date"],
                name="prices_record_unique_identity",
            ),
        ]
        indexes = [
            models.Index(
                fields=["commodity", "arrival_date", "modal_price"],
                name="prices_rec_commodity_date_idx",
            ),
            models.Index(
                fields=["market", "arrival_date"], name="prices_rec_market_date_idx"
            ),
        ]
        verbose_name=_("price record")
        verbose_name_plural = "price records"

    def __str__(self) -> str:
        return f"{self.commodity} at {self.market} on {self.arrival_date:%d/%m/%Y}"


class MSP(models.Model):
    """Admin-entered Minimum Support Price. Values are never invented by an agent."""

    commodity = models.ForeignKey(
        Commodity,
        on_delete=models.CASCADE,
        related_name="msp_records",
        verbose_name=_("Commodity"),
    )
    season = models.CharField(
        max_length=50, blank=True, default="", verbose_name=_("Season")
    )
    marketing_year = models.CharField(
        max_length=20,
        verbose_name=_("Marketing year"),
        help_text=_("Official year label, e.g. 2026-27."),
    )
    price_per_quintal = models.DecimalField(
        **PRICE_FIELD_KWARGS, verbose_name=_("MSP (₹/qtl)")
    )
    source_url = models.URLField(
        max_length=500, blank=True, default="", verbose_name=_("Official source URL")
    )

    class Meta:
        ordering = ["commodity__name", "-marketing_year", "season"]
        verbose_name=_("minimum support price")
        verbose_name_plural = "minimum support prices"

    def __str__(self) -> str:
        season = f" ({self.season})" if self.season else ""
        return f"{self.commodity} MSP {self.marketing_year}{season}"


class SyncLog(models.Model):
    """Outcome of one price sync, including failures (fails-safe logging)."""

    started_at = models.DateTimeField(default=timezone.now, verbose_name=_("Started at"))
    finished_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("Finished at")
    )
    status = models.CharField(
        max_length=10,
        choices=SyncStatus.choices,
        default=SyncStatus.RUNNING,
        verbose_name=_("Status"),
    )
    rows_fetched = models.PositiveIntegerField(default=0, verbose_name=_("Rows fetched"))
    rows_created = models.PositiveIntegerField(default=0, verbose_name=_("Rows created"))
    rows_updated = models.PositiveIntegerField(default=0, verbose_name=_("Rows updated"))
    rows_skipped = models.PositiveIntegerField(default=0, verbose_name=_("Rows skipped"))
    error = models.TextField(blank=True, default="", verbose_name=_("Error"))

    class Meta:
        ordering = ["-started_at"]
        indexes = [
            models.Index(
                fields=["status", "-finished_at"], name="prices_sync_success_idx"
            )
        ]
        verbose_name=_("sync log")
        verbose_name_plural = "sync logs"

    def __str__(self) -> str:
        return f"Sync #{self.pk or 'new'} — {self.status} at {self.started_at:%d/%m/%Y %H:%M}"
