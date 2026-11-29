"""WSGI entry point.

Defaults to production settings so a bare ``gunicorn config.wsgi`` is safe;
set ``DJANGO_SETTINGS_MODULE`` to override.
"""

import os

from django.core.wsgi import get_wsgi_application

from config.sentry import init_sentry

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")

application = get_wsgi_application()
init_sentry()
