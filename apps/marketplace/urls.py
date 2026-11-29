"""Marketplace routes mounted at ``/market/``."""

from django.urls import path

from . import views

app_name = "marketplace"

urlpatterns = [
    path("", views.listings, name="listings"),
    path("_list/", views.listings, name="list_fragment"),
    path("_districts/", views.district_options, name="districts"),
    path("_suggestions/", views.commodity_suggestion_options, name="commodity_suggestions"),
    path("_reference-price/", views.reference_price_hint, name="reference_price"),
    path("new/", views.listing_new, name="listing_new"),
    path("<int:listing_id>/", views.listing_detail, name="listing_detail"),
    path("<int:listing_id>/edit/", views.listing_edit, name="listing_edit"),
    path("<int:listing_id>/sold/", views.listing_mark_sold, name="listing_sold"),
    path("<int:listing_id>/close/", views.listing_close, name="listing_close"),
    path("<int:listing_id>/offer/", views.inquiry_create, name="inquiry_create"),
    path("inquiries/<int:inquiry_id>/respond/", views.inquiry_respond, name="inquiry_respond"),
    path("inquiries/<int:inquiry_id>/withdraw/", views.inquiry_withdraw, name="inquiry_withdraw"),
]

__all__ = ["urlpatterns"]
