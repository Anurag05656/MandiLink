"""Phase 2 verification: design system foundation, components and error pages."""

import re
from pathlib import Path

import pytest
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from django.test import RequestFactory, override_settings

from apps.core.views import custom_404, custom_500

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.django_db
def test_home_uses_base_layout_with_local_assets_and_csrf_header(client):
    response = client.get("/")
    html = response.content.decode()

    assert response.status_code == 200
    assert '<html lang="en">' in html
    for label in ("Prices", "Compare", "Marketplace", "About"):
        assert f">{label}</a>" in html
    assert "Data: Agmarknet via api.dharun.dev" in html
    assert "Last updated:" in html
    assert "Skip to content" in html
    assert re.search(r"hx-headers='\{\"X-CSRFToken\": \"[^\"]+\"\}'", html)
    assert "/static/vendor/js/htmx.min.js" in html
    assert "/static/vendor/js/alpine.min.js" in html
    assert "/static/js/toasts.js" in html
    assert "https://unpkg.com" not in html
    assert "fonts.googleapis.com/css2" in html and "display=swap" in html
    assert (ROOT / "static/vendor/js/htmx.min.js").is_file()
    assert (ROOT / "static/vendor/js/alpine.min.js").is_file()
    assert (ROOT / "static/js/toasts.js").is_file()


def test_tailwind_tokens_are_pinned_and_built():
    source = (ROOT / "tailwind.src.css").read_text(encoding="utf-8")
    built = (ROOT / "static/css/tailwind.css").read_text(encoding="utf-8")

    for token in (
        "--color-cream: #FAF8F3",
        "--color-primary: #1F5C3A",
        "--color-accent: #E0A030",
        "--color-up: #2E7D4F",
        "--color-down: #C0392B",
        "--color-line: #E8E4DA",
        "--font-serif: \"Fraunces\"",
        "Noto Sans Devanagari",
    ):
        assert token in source
    for cls in (".bg-cream", ".text-primary", ".font-serif", ".rounded-2xl", ".min-h-11"):
        assert cls in built
    assert "prefers-reduced-motion" in source
    assert ":focus-visible" in source


@override_settings(DEBUG=True)
def test_design_page_showcases_every_component(client):
    response = client.get("/design/")
    html = response.content.decode()

    assert response.status_code == 200
    for expected in (
        "Design system",
        "#FAF8F3",
        "#1F5C3A",
        "Fraunces",
        "Primary action",
        "Secondary action",
        "Ghost action",
        "Demo data",
        "Onion",
        "No prices yet",
        "Loading",
    ):
        assert expected in html


@override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
def test_design_page_is_dev_only(client):
    response = client.get("/design/")
    assert response.status_code == 404
    assert "This page isn't here" in response.content.decode()


@pytest.mark.parametrize(
    ("kind", "label"),
    [
        ("fresh", "Fresh"),
        ("aging", "Aging"),
        ("stale", "Stale"),
        ("verified", "Verified"),
        ("demo", "Demo data"),
    ],
)
def test_badge_component(kind, label):
    html = render_to_string("components/badge.html", {"kind": kind})
    assert label in html


def test_price_card_has_change_chip_and_price_card_structure():
    up = render_to_string(
        "components/price_card.html",
        {"commodity": "Onion", "market": "Nashik", "modal": "2800", "trend": "up", "change": "+2%"},
    )
    down = render_to_string(
        "components/price_card.html",
        {"commodity": "Wheat", "modal": "2400", "trend": "down", "change": "-1%"},
    )
    assert "▲" in up and "+2%" in up and "₹2800" in up
    assert "▼" in down and "-1%" in down
    assert "rounded-2xl" in up and "border-line" in up


def test_stat_tile_and_section_heading_accept_parameters():
    tile = render_to_string(
        "components/stat_tile.html",
        {"label": "Modal", "value": "₹100", "subtext": "per qtl", "trend": "down", "change": "-3%"},
    )
    heading = render_to_string(
        "components/section_heading.html",
        {"eyebrow": "Market", "title": "Today", "description": "Summary", "action_url": "/prices/"},
    )
    assert "Modal" in tile and "₹100" in tile and "▼" in tile
    assert "Market" in heading and "Today" in heading and "/prices/" in heading


def test_empty_state_and_skeleton_components():
    empty = render_to_string(
        "components/empty_state.html",
        {"title": "No rows", "message": "Try again", "action_url": "/prices/"},
    )
    skeleton = render_to_string("components/skeleton.html", {"lines": 4})
    table = render_to_string("components/skeleton.html", {"variant": "table"})

    assert "No rows" in empty and "/prices/" in empty
    assert skeleton.count("animate-pulse") == 6  # header + value + 4 lines
    assert table.count("animate-pulse") == 4


def test_button_variants_and_toast_container():
    variants = [
        render_to_string("components/button.html", {"label": "Go", "variant": variant})
        for variant in ("primary", "secondary", "ghost")
    ]
    link = render_to_string(
        "components/button.html", {"label": "Open", "href": "/prices/"}
    )
    toasts = render_to_string("components/toast_container.html", {"toasts": ["Saved"]})

    assert all("min-h-11" in html for html in variants)
    assert "bg-primary" in variants[0]
    assert "border-line" in variants[1]
    assert "hover:bg-primary-soft" in variants[2]
    assert '<a href="/prices/"' in link
    assert "aria-live=\"polite\"" in toasts and "data-toast" in toasts and "Saved" in toasts
    assert "data-dismiss-toast" in toasts


def test_toasts_auto_dismiss_after_three_seconds():
    toasts = render_to_string("components/toast_container.html", {"toasts": ["Saved"]})
    script = (ROOT / "static/js/toasts.js").read_text(encoding="utf-8")

    assert "data-toast" in toasts and "x-show" not in toasts
    assert "DELAY_MS = 3000" in script
    assert "data-toast" in script and "data-dismiss-toast" in script
    assert "mouseenter" in script and "focusin" in script



def test_custom_error_pages_render_in_style():
    factory = RequestFactory()
    error_404 = custom_404(factory.get("/missing/"), ValidationError("missing"))
    error_500 = custom_500(factory.get("/broken/"))

    assert error_404.status_code == 404
    assert "This page isn't here" in error_404.content.decode()
    assert error_500.status_code == 500
    assert "Something went wrong" in error_500.content.decode()
    assert "Data: Agmarknet via api.dharun.dev" in error_500.content.decode()
