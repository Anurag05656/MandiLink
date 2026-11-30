"""Phase 2.1 verification: build, static assets, accessibility, errors and contrast."""

import re
from pathlib import Path

import pytest
from django.template.loader import render_to_string
from django.test import override_settings

from apps.core.views import custom_500

ROOT = Path(__file__).resolve().parents[2]


def _contrast(foreground: str, background: str) -> float:
    def luminance(hex_color: str) -> float:
        value = hex_color.lstrip("#")
        channels = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]
        linear = [
            c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
            for c in channels
        ]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    lighter, darker = sorted(
        (luminance(foreground), luminance(background)), reverse=True
    )
    return (lighter + 0.05) / (darker + 0.05)


# --------------------------------------------------------------- check 1
@override_settings(DEBUG=True)
def test_design_page_returns_200_in_debug(client):
    assert client.get("/design/").status_code == 200


@override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
def test_design_page_returns_404_outside_debug(client):
    response = client.get("/design/")
    assert response.status_code == 404
    assert "This page isn't here" in response.content.decode()


# --------------------------------------------------------------- check 2
def test_compiled_css_contains_all_palette_colours():
    css = (ROOT / "static/css/tailwind.css").read_text(encoding="utf-8").lower()
    # Tailwind minifies #FFFFFF to #fff; all other tokens stay 6-digit.
    expected = {
        "cream": "#faf8f3",
        "surface": "#fff",
        "ink": "#1b1f1a",
        "muted": "#6b7266",
        "primary": "#1f5c3a",
        "primary-soft": "#e6f0e9",
        "accent": "#e0a030",
        "up": "#2e7d4f",
        "down": "#c0392b",
        "border": "#e8e4da",
    }
    missing = [f"{name} ({value})" for name, value in expected.items() if value not in css]
    assert not missing, f"Missing compiled palette colours: {missing}"
    assert ":focus-visible" in css
    assert "prefers-reduced-motion" in css


def test_placeholder_style_is_global_and_aa_safe():
    source = (ROOT / "tailwind.src.css").read_text(encoding="utf-8")
    assert "input::placeholder," in source
    assert "textarea::placeholder {" in source
    assert "color: var(--color-muted);" in source
    assert "opacity: 1;" in source

    css = (ROOT / "static/css/tailwind.css").read_text(encoding="utf-8")
    assert "input::placeholder,textarea::placeholder" in css
    assert "color:var(--color-muted)" in css
    assert "opacity:1" in css

    # Placeholders inherit the muted token and meet AA on both input surfaces.
    assert _contrast("#6B7266", "#FAF8F3") >= 4.5
    assert _contrast("#6B7266", "#FFFFFF") >= 4.5


def test_no_per_field_placeholder_utilities_remain():
    files = [*(ROOT / "templates").rglob("*.html"), *(ROOT / "apps").rglob("*.py")]
    offenders = [
        str(path.relative_to(ROOT))
        for path in files
        if "placeholder:text-muted" in path.read_text(encoding="utf-8")
    ]
    assert not offenders, f"Per-field placeholder utilities remain in: {offenders}"


# --------------------------------------------------------------- check 3
@pytest.mark.django_db
@pytest.mark.parametrize("url", ["/", "/design/"])
def test_scripts_are_local_only(client, url):
    html = client.get(url).content.decode()
    scripts = re.findall(r"<script[^>]+src=[\"']([^\"']+)", html)

    assert scripts == [
        "/static/vendor/js/htmx.min.js",
        "/static/vendor/js/alpine.min.js",
        "/static/js/toasts.js",
    ]
    for forbidden in ("cdn.jsdelivr", "unpkg.com", "cdnjs", "code.jquery", "jsdelivr"):
        assert forbidden not in html


# --------------------------------------------------------------- check 4
@pytest.mark.django_db
@pytest.mark.parametrize("url", ["/", "/design/"])
@override_settings(DEBUG=True)
def test_base_accessibility_structure(client, url):
    html = client.get(url).content.decode()

    assert re.search(r'<html lang="[a-z]{2}">', html)
    assert html.count("<h1") == 1, "exactly one h1 per page"
    assert 'aria-label="Main navigation"' in html
    assert 'href="#main"' in html and 'id="main"' in html
    assert '<label for="lang-desktop" class="sr-only">Language</label>' in html
    assert '<label for="lang-mobile" class="sr-only">Language</label>' in html


def test_focus_styles_are_declared():
    source = (ROOT / "tailwind.src.css").read_text(encoding="utf-8")
    assert ":focus-visible" in source
    assert "outline: 3px solid var(--color-accent)" in source


# --------------------------------------------------------------- check 6
@override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
def test_404_uses_base_style(client):
    response = client.get("/does-not-exist/")
    html = response.content.decode()

    assert response.status_code == 404
    assert '<html lang="en">' in html
    assert html.count("<h1") == 1
    assert "This page isn't here" in html
    assert "Data: Agmarknet via api.dharun.dev" in html
    assert "/static/css/tailwind.css" in html


def test_500_uses_base_style():
    from django.test import RequestFactory

    response = custom_500(RequestFactory().get("/broken/"))
    html = response.content.decode()

    assert response.status_code == 500
    assert html.count("<h1") == 1
    assert "Something went wrong" in html
    assert "Data: Agmarknet via api.dharun.dev" in html


# --------------------------------------------------------------- check 7
def test_every_used_text_pair_meets_wcag_aa():
    # Primary at 90% opacity over cream, used for button hover.
    def blend(foreground: str, background: str, alpha: float) -> str:
        channels = []
        for i in (1, 3, 5):
            fg = int(foreground[i : i + 2], 16)
            bg = int(background[i : i + 2], 16)
            channels.append(f"{round(alpha * fg + (1 - alpha) * bg):02X}")
        return "#" + "".join(channels)

    hover = blend("#1F5C3A", "#FAF8F3", 0.9)
    pairs = {
        "body ink on cream": ("#1B1F1A", "#FAF8F3"),
        "ink on card surface": ("#1B1F1A", "#FFFFFF"),
        "muted on cream": ("#6B7266", "#FAF8F3"),
        "muted on surface": ("#6B7266", "#FFFFFF"),
        "nav link ink on primary-soft": ("#1B1F1A", "#E6F0E9"),
        "link primary on cream": ("#1F5C3A", "#FAF8F3"),
        "chip primary on primary-soft": ("#1F5C3A", "#E6F0E9"),
        "button white on primary": ("#FFFFFF", "#1F5C3A"),
        f"button white on hover {hover}": ("#FFFFFF", hover),
        "demo/aging accent-ink on accent-soft": ("#7A4E00", "#FFF4DC"),
        "down chip on red-50": ("#C0392B", "#FEF2F2"),
        "up colour on cream": ("#2E7D4F", "#FAF8F3"),
    }
    results = {name: _contrast(fg, bg) for name, (fg, bg) in pairs.items()}
    failing = {name: round(value, 2) for name, value in results.items() if value < 4.5}
    assert not failing, f"WCAG AA failures: {failing}"


def test_component_rendering_has_no_unescaped_html_injection():
    html = render_to_string(
        "components/price_card.html",
        {"commodity": "<script>alert(1)</script>", "modal": "—"},
    )
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
