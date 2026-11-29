"""Models for user price alerts and in-app notifications."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.prices.models import Commodity, Market


class AlertCondition(models.TextChoices):
    """Direction that makes an alert fire."""

    ABOVE = "above", _("Price rises above")
    BELOW = "below", _("Price falls below")


class PriceAlert(models.Model):
    """A user's watch rule for one commodity, optionally scoped to a place."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="price_alerts",
        verbose_name=_("User"),
    )
    commodity = models.ForeignKey(
        Commodity,
        on_delete=models.CASCADE,
        related_name="price_alerts",
        verbose_name=_("Commodity"),
    )
    state = models.CharField(
        max_length=100, blank=True, default="", verbose_name=_("State (optional)")
    )
    market = models.ForeignKey(
        Market,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="price_alerts",
        verbose_name=_("Market (optional)"),
    )
    condition = models.CharField(
        max_length=10,
        choices=AlertCondition.choices,
        verbose_name=_("Condition"),
    )
    threshold = models.DecimalField(
        max_digits=10, decimal_places=2, verbose_name=_("Threshold (₹/qtl)")
    )
    is_active = models.BooleanField(default=True, verbose_name=_("Active"))
    last_triggered_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("Last triggered at")
    )

    class Meta:
        ordering = ["-is_active", "commodity__name", "pk"]
        indexes = [
            models.Index(
                fields=["user", "is_active"], name="alrt_price_user_active_idx"
            )
        ]
        verbose_name=_("price alert")
        verbose_name_plural = "price alerts"

    def __str__(self) -> str:
        scope = self.market.name if self.market else (self.state or "All India")
        return (
            f"{self.user.username}: {self.commodity.name} {self.condition} "
            f"₹{self.threshold} in {scope}"
        )


class Notification(models.Model):
    """An in-app message to one user, linking to the relevant page."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
        verbose_name=_("User"),
    )
    message = models.TextField(max_length=500, verbose_name=_("Message"))
    url = models.CharField(
        max_length=500, blank=True, default="", verbose_name=_("Link")
    )
    is_read = models.BooleanField(default=False, verbose_name=_("Read"))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [
            models.Index(
                fields=["user", "is_read", "-created_at"],
                name="alrt_notification_user_idx",
            )
        ]
        verbose_name=_("notification")
        verbose_name_plural = "notifications"

    def __str__(self) -> str:
        return f"{self.user.username}: {self.message[:60]}"


__all__ = ["AlertCondition", "Notification", "PriceAlert"]
