"""Public Price Explorer URLs mounted at ``/prices/``."""

from django.urls import path

from . import views

app_name = "explorer"

urlpatterns = [
    path("", views.explore, name="explore"),
    path("_districts/", views.district_options, name="districts"),
    path("_suggest/", views.suggestions, name="suggestions"),
    path(
        "<slug:commodity_slug>/export.csv",
        views.price_history_csv,
        name="export",
    ),
    path("<slug:commodity_slug>/", views.commodity_detail, name="detail"),
]
