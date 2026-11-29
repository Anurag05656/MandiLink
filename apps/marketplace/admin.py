"""Admin registrations for marketplace moderation."""

from django.contrib import admin

from .models import Inquiry, Listing


@admin.register(Listing)
class ListingAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "commodity",
        "farmer",
        "quantity_qtl",
        "asking_price",
        "state",
        "district",
        "status",
        "created_at",
    )
    list_filter = ("status", "state", "commodity")
    search_fields = (
        "commodity__name",
        "farmer__username",
        "farmer__first_name",
        "district",
        "notes",
    )
    date_hierarchy = "created_at"


@admin.register(Inquiry)
class InquiryAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "listing",
        "buyer",
        "offered_price",
        "quantity_qtl",
        "status",
        "created_at",
    )
    list_filter = ("status", "created_at")
    search_fields = ("buyer__username", "buyer__first_name", "listing__commodity__name")
    date_hierarchy = "created_at"


__all__ = ["InquiryAdmin", "ListingAdmin"]
