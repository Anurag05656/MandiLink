"""Alert and notification routes mounted at ``/alerts/``."""

from django.urls import path

from . import views

app_name = "alerts"

urlpatterns = [
    path("", views.manage, name="manage"),
    path("_bell/", views.bell, name="bell"),
    path("_markets/", views.market_options, name="market_options"),
    path("notifications/", views.notifications, name="notifications"),
    path("notifications/read-all/", views.mark_all_read, name="notifications_read_all"),
    path("<int:alert_id>/toggle/", views.toggle_alert, name="alert_toggle"),
    path("<int:alert_id>/delete/", views.delete_alert, name="alert_delete"),
]

__all__ = ["urlpatterns"]
