"""Root URL configuration for MandiLink."""

from django.contrib import admin
from django.urls import include, path

from apps.accounts import views as account_views
from apps.core import ops_views, views

handler403 = "apps.core.views.custom_403"
handler404 = "apps.core.views.custom_404"
handler500 = "apps.core.views.custom_500"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("internal/sync-prices/", ops_views.sync_prices, name="ops-sync-prices"),
    path(
        "internal/expire-listings/",
        ops_views.expire_listings,
        name="ops-expire-listings",
    ),
    path("i18n/setlang/", account_views.set_language, name="set_language"),
    path("design/", views.design, name="design"),
    path("api/prices/", include("apps.prices.api_urls")),
    path("prices/", include("apps.prices.urls")),
    path("compare/", include("apps.insights.urls")),
    path("market/", include("apps.marketplace.urls")),
    path("alerts/", include("apps.alerts.urls")),
    path("", include("apps.accounts.urls")),
    path("", include("apps.core.urls")),
]

