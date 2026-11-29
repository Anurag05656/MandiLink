"""Admin registrations for the prices app."""

from django.contrib import admin

from .models import MSP, Commodity, Market, PriceRecord, SyncLog


@admin.register(Commodity)
class CommodityAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "name_hi", "category")
    search_fields = ("name", "name_hi", "slug", "category")
    list_filter = ("category",)


@admin.register(Market)
class MarketAdmin(admin.ModelAdmin):
    list_display = ("name", "district", "state")
    search_fields = ("name", "district", "state")
    list_filter = ("state", "district")


@admin.register(PriceRecord)
class PriceRecordAdmin(admin.ModelAdmin):
    list_display = (
        "arrival_date",
        "commodity",
        "market",
        "variety",
        "grade",
        "min_price",
        "max_price",
        "modal_price",
        "source",
        "fetched_at",
    )
    search_fields = (
        "commodity__name",
        "market__name",
        "market__district",
        "market__state",
        "variety",
        "grade",
    )
    list_filter = ("market__state", "commodity", "arrival_date", "source")
    date_hierarchy = "arrival_date"


@admin.register(MSP)
class MSPAdmin(admin.ModelAdmin):
    list_display = ("commodity", "season", "marketing_year", "price_per_quintal", "source_url")
    search_fields = ("commodity__name", "season", "marketing_year")
    list_filter = ("commodity", "season", "marketing_year")


@admin.register(SyncLog)
class SyncLogAdmin(admin.ModelAdmin):
    """Audit trail: viewable, but never editable or deletable from the admin."""

    list_display = (
        "id",
        "status",
        "started_at",
        "finished_at",
        "rows_fetched",
        "rows_created",
        "rows_updated",
        "rows_skipped",
    )
    search_fields = ("error", "status")
    list_filter = ("status", "started_at")
    date_hierarchy = "started_at"
    readonly_fields = tuple(field.name for field in SyncLog._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
