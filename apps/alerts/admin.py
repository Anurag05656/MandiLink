"""Admin for price alerts and in-app notifications."""

from django.contrib import admin

from .models import Notification, PriceAlert


@admin.register(PriceAlert)
class PriceAlertAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "commodity",
        "state",
        "market",
        "condition",
        "threshold",
        "is_active",
        "last_triggered_at",
    )
    list_filter = ("is_active", "condition", "state")
    search_fields = ("user__username", "commodity__name", "state", "market__name")
    autocomplete_fields = ("commodity", "market")


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "is_read", "created_at", "message")
    list_filter = ("is_read", "created_at")
    search_fields = ("user__username", "message")
    date_hierarchy = "created_at"


__all__ = ["NotificationAdmin", "PriceAlertAdmin"]
