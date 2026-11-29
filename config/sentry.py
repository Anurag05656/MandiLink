"""Optional Sentry initialisation.

Sentry is off unless ``SENTRY_DSN`` is set. ``sentry-sdk`` is intentionally not a
hard dependency: deployments that want it add the package and the DSN.
"""

from __future__ import annotations

import logging

from django.conf import settings

logger = logging.getLogger(__name__)


def init_sentry() -> None:
    """Configure Sentry when a DSN is supplied, otherwise do nothing."""
    dsn = getattr(settings, "SENTRY_DSN", "")
    if not dsn:
        return

    try:
        import sentry_sdk
    except ImportError:
        logger.warning("SENTRY_DSN is set but sentry-sdk is not installed; Sentry is disabled.")
        return

    sentry_sdk.init(
        dsn=dsn,
        environment=getattr(settings, "SENTRY_ENVIRONMENT", "production"),
        release=getattr(settings, "SENTRY_RELEASE", "") or None,
        traces_sample_rate=float(getattr(settings, "SENTRY_TRACES_SAMPLE_RATE", 0.0)),
        send_default_pii=False,
    )
