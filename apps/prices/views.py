"""Thin public views for price pages and the trend JSON API."""

from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_GET

from .models import Commodity
from .selectors import (
    commodities_list,
    commodity_suggestions,
    daily_average_series,
    distinct_states,
    districts_for,
    include_demo,
)
from .services.detail import DetailFilters, build_detail
from .services.explorer import PriceFilters, search_prices
from .services.export import ExportRequest, build_history_csv

CACHE_TTL = 60 * 15
MAX_DAYS = 365


def explore(request: HttpRequest):
    """Price Explorer: full page normally, HTML fragment for HTMX requests."""
    filters = PriceFilters.from_query(request.GET)
    context = search_prices(filters)
    if request.headers.get("HX-Request"):
        return render(request, "prices/_results.html", context)
    context.update(
        states=distinct_states(),
        commodities=commodities_list(),
        districts=districts_for(filters.state) if filters.state else [],
        has_demo=include_demo()
        and any(row["demo"] for row in context["rows"]),
    )
    return render(request, "prices/explore.html", context)


def commodity_detail(request: HttpRequest, commodity_slug: str):
    """Commodity detail: 404 for unknown slugs, DB-backed context otherwise."""
    commodity = get_object_or_404(Commodity, slug__iexact=commodity_slug)
    filters = DetailFilters.from_query(
        request.GET, default_state=getattr(settings, "DEFAULT_STATE", "")
    )
    context = build_detail(
        commodity, filters, api_url=reverse("prices:trend")
    )
    return render(request, "prices/detail.html", context)


@require_GET
def price_history_csv(request: HttpRequest, commodity_slug: str) -> HttpResponse:
    """GET /prices/<slug>/export.csv?state=&days=365 as an attachment."""
    commodity = get_object_or_404(Commodity, slug__iexact=commodity_slug)
    try:
        export_request = ExportRequest.from_query(request.GET)
    except ValueError as exc:
        return HttpResponseBadRequest(str(exc))

    payload = build_history_csv(
        commodity,
        state=export_request.state or None,
        days=export_request.days,
    )
    response = HttpResponse(
        payload.content.encode("utf-8"), content_type="text/csv; charset=utf-8"
    )
    filename = f"{commodity.slug[:80]}-prices-{export_request.days}d.csv"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "no-store"
    if payload.truncated:
        response["X-MandiLink-Export-Truncated"] = "1"
    return response


def district_options(request: HttpRequest):
    """HTMX fragment for the state-dependent district select."""
    state = (request.GET.get("state") or "").strip()[:100]
    selected = (request.GET.get("district") or "").strip()[:100]
    return render(
        request,
        "prices/_district_options.html",
        {"districts": districts_for(state) if state else [], "selected": selected},
    )


def suggestions(request: HttpRequest):
    """HTMX fragment for the home-page commodity autocomplete."""
    term = (request.GET.get("search") or request.GET.get("q") or "").strip()[:100]
    return render(
        request,
        "prices/_suggestions.html",
        {"suggestions": commodity_suggestions(term), "term": term},
    )


def _number(value) -> float | None:
    return None if value is None else float(value)


@require_GET
def price_trend(request: HttpRequest) -> JsonResponse:
    """GET /api/prices/trend/?commodity=<slug>&state=&days=30."""
    commodity = request.GET.get("commodity", "").strip()
    state = request.GET.get("state", "").strip() or None
    days_raw = request.GET.get("days", "30").strip()

    if not commodity or len(commodity) > 255:
        return JsonResponse({"error": "commodity is required (max 255 chars)"}, status=400)
    if state and len(state) > 100:
        return JsonResponse({"error": "state is too long (max 100 chars)"}, status=400)
    if not days_raw.isdigit():
        return JsonResponse({"error": "days must be a positive integer"}, status=400)
    days = int(days_raw)
    if not 1 <= days <= MAX_DAYS:
        return JsonResponse({"error": f"days must be between 1 and {MAX_DAYS}"}, status=400)

    slug = commodity.casefold()
    cache_key = f"prices:trend:{slug}:{(state or '').casefold()}:{days}:{include_demo()}"
    payload = cache.get(cache_key)
    if payload is None:
        # Validate on the cache-miss path only: a cached response must not
        # touch the database (see assertNumQueries in the Phase 3.1 tests).
        if not Commodity.objects.filter(slug__iexact=slug).exists():
            return JsonResponse({"error": "unknown commodity"}, status=404)
        rows = daily_average_series(slug, state=state, days=days)
        payload = {
            "labels": [row["date"].isoformat() for row in rows],
            "avg": [_number(row["avg_modal"]) for row in rows],
            "min": [_number(row["min"]) for row in rows],
            "max": [_number(row["max"]) for row in rows],
        }
        cache.set(cache_key, payload, CACHE_TTL)
    return JsonResponse(payload)
