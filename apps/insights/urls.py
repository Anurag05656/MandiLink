"""Best Market Finder URLs mounted at ``/compare/``."""

from django.urls import path

from . import views

app_name = "insights"

urlpatterns = [
    path("", views.compare, name="compare"),
    path("_suggest/", views.commodity_suggestions_view, name="suggestions"),
    path("_districts/", views.district_options, name="districts"),
]
