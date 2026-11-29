"""Template context shared across every page."""

from __future__ import annotations

from typing import Any

from django.conf import settings


def csp_nonce(request) -> dict[str, Any]:
    """Expose the request nonce for inline scripts and styles."""
    return {"csp_nonce": getattr(request, "csp_nonce", "")}


def pwa(request) -> dict[str, Any]:
    """Expose the installable-app switch without putting config in templates."""
    return {"pwa_enabled": bool(getattr(settings, "PWA_ENABLED", False))}
