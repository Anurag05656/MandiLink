"""Admin registration: only staff may flip a buyer's verified flag."""

from django.contrib import admin

from .models import Profile


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "role",
        "phone",
        "state",
        "district",
        "language",
        "is_verified",
    )
    list_filter = ("role", "is_verified", "state", "language")
    search_fields = (
        "user__username",
        "user__first_name",
        "user__last_name",
        "phone",
        "business_name",
    )
    readonly_fields = ("user",)
    fieldsets = (
        (None, {"fields": ("user", "role", "phone", "state", "district")}),
        (
            "Role details",
            {"fields": ("village", "business_name", "language", "is_verified")},
        ),
    )


__all__ = ["ProfileAdmin"]
