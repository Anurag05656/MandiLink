"""Thin views for the core app: landing page, design review and error pages."""
from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET

from apps.core.services import system_health
from apps.prices.selectors import dashboard_data


def home(request: HttpRequest):
    """Public dashboard: every figure comes from the stored price data."""
    return render(request, "core/home.html", dashboard_data())


def about(request: HttpRequest):
    """Plain-language explanation of the problem, data and limits."""
    return render(request, "core/about.html")


def offline(request: HttpRequest):
    """Shown by the service worker when a cached page is unavailable."""
    return render(request, "core/offline.html")


@require_GET
def pwa_manifest(request: HttpRequest) -> JsonResponse:
    """Static app metadata with icon URLs resolved by the active static storage."""
    if not getattr(settings, "PWA_ENABLED", False):
        raise Http404(_("Installable app is disabled."))
    payload = {
        "name": "MandiLink — Know your price before you sell",
        "short_name": "MandiLink",
        "description": "Real mandi prices, simple trends and local buyers.",
        "start_url": reverse("core:home") + "?source=pwa",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait-primary",
        "background_color": "#FAF8F3",
        "theme_color": "#1F5C3A",
        "lang": "en",
        "icons": [
            {
                "src": static("icons/icon-192.png"),
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any maskable",
            },
            {
                "src": static("icons/icon-512.png"),
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any maskable",
            },
        ],
    }
    return JsonResponse(payload, content_type="application/manifest+json")


@require_GET
def service_worker(request: HttpRequest) -> HttpResponse:
    """Serve the root-scoped worker with headers browsers require for updates."""
    if not getattr(settings, "PWA_ENABLED", False):
        raise Http404(_("Installable app is disabled."))
    path = settings.BASE_DIR / "static" / "sw.js"
    response = HttpResponse(
        path.read_text(encoding="utf-8"), content_type="application/javascript"
    )
    response["Cache-Control"] = "no-cache"
    response["Service-Worker-Allowed"] = "/"
    return response


def healthz(request: HttpRequest):
    """Readiness probe: reports DB, cache and price-data freshness."""
    report = system_health()
    status = 200 if report["database"]["ok"] else 503
    return JsonResponse(report, status=status)


def design(request: HttpRequest):
    """Component showcase. Only reachable in development."""
    if not settings.DEBUG:
        raise Http404(_("Design review is only available in development."))
    return render(request, "core/design.html")


def sitemap(request: HttpRequest) -> HttpResponse:
    """Small XML sitemap for public, indexable pages."""
    paths = [
        reverse("core:home"),
        reverse("explorer:explore"),
        reverse("insights:compare"),
        reverse("marketplace:listings"),
        reverse("core:about"),
    ]
    urls = "".join(
        f"<url><loc>{request.build_absolute_uri(path)}</loc></url>" for path in paths
    )
    xml = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
    return HttpResponse(xml, content_type="application/xml")


def robots(request: HttpRequest) -> HttpResponse:
    """Allow public pages, keep private account and API paths out of indexes."""
    lines = [
        "User-agent: *",
        "Allow: /",
        "Disallow: /accounts/",
        "Disallow: /alerts/",
        "Disallow: /api/",
        "Disallow: /i18n/",
        f"Sitemap: {request.build_absolute_uri(reverse('core:sitemap'))}",
    ]
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain")


def custom_403(request: HttpRequest, exception: Exception) -> HttpResponse:
    return render(request, "403.html", status=403)


def custom_404(request: HttpRequest, exception: Exception) -> HttpResponse:
    return render(request, "404.html", status=404)


def custom_500(request: HttpRequest) -> HttpResponse:
    return render(request, "500.html", status=500)

