"""Stretch: installable PWA metadata, icons and root-scoped service worker."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest
from django.conf import settings
from django.test import override_settings
from django.urls import reverse

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@override_settings(PWA_ENABLED=True)
def test_manifest_describes_an_installable_app(client):
    response = client.get(reverse("core:manifest"))
    payload = json.loads(response.content)

    assert response.status_code == 200
    assert response["Content-Type"] == "application/manifest+json"
    assert payload["short_name"] == "MandiLink"
    assert payload["start_url"] == "/?source=pwa"
    assert payload["scope"] == "/"
    assert payload["display"] == "standalone"
    assert payload["theme_color"] == "#1F5C3A"
    assert [icon["sizes"] for icon in payload["icons"]] == ["192x192", "512x512"]
    assert all("icon-" in icon["src"] for icon in payload["icons"])


@override_settings(PWA_ENABLED=True)
def test_service_worker_is_root_scoped_and_refreshable(client):
    response = client.get(reverse("core:service_worker"))
    body = response.content.decode()

    assert response.status_code == 200
    assert response["Content-Type"].startswith("application/javascript")
    assert response["Service-Worker-Allowed"] == "/"
    assert response["Cache-Control"] == "no-cache"
    assert "PRICE_CACHE" in body
    assert "'/offline/'" in body
    assert "isPublicPage" in body
    assert "/accounts/" not in body  # private pages are never cached offline


@override_settings(PWA_ENABLED=True)
def test_icons_are_valid_pngs_at_installable_sizes():
    for size in (192, 512):
        path = Path(settings.BASE_DIR) / "static" / "icons" / f"icon-{size}.png"
        data = path.read_bytes()
        assert data.startswith(PNG_SIGNATURE)
        assert struct.unpack(">II", data[16:24]) == (size, size)


@pytest.mark.django_db
@override_settings(PWA_ENABLED=True)
def test_pages_advertise_the_manifest_and_register_the_worker(client):
    html = client.get(reverse("core:home")).content.decode()

    assert 'rel="manifest"' in html
    assert 'content="#1F5C3A"' in html
    assert "serviceWorker.register('/sw.js'" in html
    assert "PRECACHE" in html
    assert "/prices/" in html


@pytest.mark.django_db
@override_settings(PWA_ENABLED=True, CSP_ENABLED=True)
def test_csp_allows_the_manifest_and_service_worker(client):
    response = client.get(reverse("core:home"))
    policy = response["Content-Security-Policy"]

    assert "manifest-src 'self'" in policy
    assert "worker-src 'self'" in policy


@pytest.mark.django_db
@override_settings(PWA_ENABLED=False)
def test_pwa_can_be_disabled(client):
    html = client.get(reverse("core:home")).content.decode()

    assert 'rel="manifest"' not in html
    assert client.get(reverse("core:manifest")).status_code == 404
    assert client.get(reverse("core:service_worker")).status_code == 404


@override_settings(PWA_ENABLED=True)
def test_offline_page_explains_stale_prices(client):
    response = client.get(reverse("core:offline"))
    html = response.content.decode()

    assert response.status_code == 200
    assert "You are offline" in html
    assert "Cached prices may be out of date" in html
    assert reverse("explorer:explore") in html
