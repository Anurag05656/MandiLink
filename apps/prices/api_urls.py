"""JSON API URLs mounted at ``/api/prices/``."""

from django.urls import path

from . import views

app_name = "prices"

urlpatterns = [
    path("trend/", views.price_trend, name="trend"),
]
