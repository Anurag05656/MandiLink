"""ASGI entry point.

Defaults to production settings; set ``DJANGO_SETTINGS_MODULE`` to override.
"""

import os

from django.core.asgi import get_asgi_application

from config.sentry import init_sentry

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")

application = get_asgi_application()
init_sentry()
