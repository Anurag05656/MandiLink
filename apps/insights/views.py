"""Public views for the Best Market Finder.

Each view parses query input, validates it with :class:`CompareForm`, calls a
thin insight service and renders either a full page or an HTMX fragment.
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.db.models import Q
from django.http import HttpRequest
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.prices import selectors
from apps.prices.models import Commodity

from . import services
from .forms import CompareForm

SUBMIT_KEYS = (
    "submitted",
    "quantity_qtl",
    "district",
    "rate_per_qtl_km",
    "transport_cost_per_qtl",
)


def _was_submitted(params) -> bool:
    """A CTA with only a commodity/state should prefill, not show errors."""
    return any((params.get(key) or "").strip() for key in SUBMIT_KEYS)


def _resolve_commodity(slug: str) -> Commodity | None:
    if not slug:
        return None
    return (
        Commodity.objects.filter(Q(slug__iexact=slug[:255]) | Q(name__iexact=slug[:255]))
        .order_by("name")
        .first()
    )


def _initial_values(params) -> dict[str, Any]:
    """Prefill the form from a shareable URL or a commodity-page CTA."""
    slug = (params.get("commodity") or "").strip()
    commodity = _resolve_commodity(slug)
    state = (params.get("state") or "").strip()[:100] or getattr(
        settings, "DEFAULT_STATE", ""
    )
    return {
        "commodity": commodity.slug if commodity else slug[:255],
        "commodity_query": commodity.name
        if commodity
        else (params.get("commodity_query") or slug)[:200],
        "state": state,
        "district": (params.get("district") or "").strip()[:100],
        "quantity_qtl": (params.get("quantity_qtl") or "").strip(),
        "rate_per_qtl_km": (params.get("rate_per_qtl_km") or "").strip(),
        "transport_cost_per_qtl": (params.get("transport_cost_per_qtl") or "").strip(),
    }


def _state_options(selected: str) -> list[str]:
    states = list(selectors.distinct_states())
    if selected and not any(state.casefold() == selected.casefold() for state in states):
        states.append(selected)
    return sorted(states, key=str.casefold)


def _district_options(state: str, selected: str) -> list[str]:
    districts = list(selectors.districts_for(state)) if state else []
    if selected and not any(item.casefold() == selected.casefold() for item in districts):
        districts.append(selected)
    return sorted(districts, key=str.casefold)


def _commodity_name(form: CompareForm) -> str:
    commodity = getattr(form, "commodity_obj", None)
    if commodity is not None:
        return commodity.name
    return str(
        form.data.get("commodity_query")
        or form.initial.get("commodity_query")
        or form.data.get("commodity")
        or form.initial.get("commodity")
        or ""
    ).strip()


def _base_context(form: CompareForm, *, submitted: bool) -> dict[str, Any]:
    state = str(form["state"].value() or "").strip()
    district = str(form["district"].value() or "").strip()
    sync = selectors.latest_sync()
    return {
        "form": form,
        "commodity_name": _commodity_name(form),
        "states": _state_options(state),
        "districts": _district_options(state, district),
        "submitted": submitted,
        "quantity_qtl": None,
        "rate_per_qtl_km": None,
        "transport_cost_per_qtl": None,
        "distance_used": 0,
        "distance_unavailable": 0,
        "own_district": district,
        "results": [],
        "best": None,
        "remaining": [],
        "latest_date": None,
        "last_updated": (sync.finished_at or sync.started_at) if sync else None,
        "has_demo": selectors.include_demo()
        and Commodity.objects.filter(price_records__source="demo").exists(),
    }


@require_GET
def compare(request: HttpRequest):
    """Best Market Finder: full page normally, results fragment for HTMX."""
    submitted = _was_submitted(request.GET)
    if submitted:
        form = CompareForm(request.GET)
    else:
        form = CompareForm(initial=_initial_values(request.GET))

    context = _base_context(form, submitted=submitted)
    if submitted and form.is_valid():
        commodity = form.commodity_obj
        state = form.cleaned_data["state"] or None
        context.update(
            commodity=commodity,
            commodity_name=commodity.name,
            quantity_qtl=form.cleaned_data["quantity_qtl"],
            transport_cost_per_qtl=form.cleaned_data["transport_cost_per_qtl"],
            own_district=form.cleaned_data["district"],
            results=services.best_markets(
                commodity,
                state=state,
                quantity_qtl=form.cleaned_data["quantity_qtl"],
                own_district=form.cleaned_data["district"],
                transport_cost_per_qtl=form.cleaned_data["transport_cost_per_qtl"],
                rate_per_qtl_km=form.cleaned_data["rate_per_qtl_km"],
                limit=10,
            ),
        )
        context["rate_per_qtl_km"] = form.cleaned_data["rate_per_qtl_km"]
        context["distance_used"] = sum(
            1 for row in context["results"] if row["transport_basis"] == "distance"
        )
        context["distance_unavailable"] = sum(
            1 for row in context["results"] if row["transport_basis"] == "flat"
        )
        context["best"] = context["results"][0] if context["results"] else None
        context["remaining"] = context["results"][1:]
        context["latest_date"] = selectors.commodity_snapshot(commodity, state)[
            "latest_date"
        ]

    if request.headers.get("HX-Request"):
        return render(request, "insights/_results.html", context)
    return render(request, "insights/compare.html", context)


@require_GET
def commodity_suggestions_view(request: HttpRequest):
    """HTMX autocomplete fragment; reuses the selector behind /prices/ search."""
    term = (request.GET.get("commodity_query") or request.GET.get("q") or "").strip()
    return render(
        request,
        "insights/_suggestions.html",
        {"suggestions": selectors.commodity_suggestions(term), "term": term},
    )


@require_GET
def district_options(request: HttpRequest):
    """HTMX fragment for the state-dependent 'my district' select."""
    state = (request.GET.get("state") or "").strip()[:100]
    selected = (request.GET.get("district") or "").strip()[:100]
    return render(
        request,
        "insights/_district_options.html",
        {"districts": _district_options(state, selected), "selected": selected},
    )


__all__ = ["commodity_suggestions_view", "compare", "district_options"]
