"""Production settings.

Everything security-relevant is on by default. ``python manage.py check --deploy``
must pass with real environment values supplied; no secrets live in this file.
"""

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403

DEBUG = False

SECRET_KEY = env("SECRET_KEY")  # noqa: F405
if SECRET_KEY in {DEV_SECRET_KEY, "change-me"}:  # noqa: F405
    raise ImproperlyConfigured(
        "Set a real SECRET_KEY in the environment for production (the dev default is refused)."
    )

ALLOWED_HOSTS = env.list("ALLOWED_HOSTS")  # noqa: F405
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("ALLOWED_HOSTS must list the public hostnames in production.")

CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS")  # noqa: F405
if not CSRF_TRUSTED_ORIGINS:
    raise ImproperlyConfigured(
        "CSRF_TRUSTED_ORIGINS must list https origins in production."
    )

if DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":  # noqa: F405
    raise ImproperlyConfigured("DATABASE_URL must point at PostgreSQL in production.")

SYNC_TOKEN = env("SYNC_TOKEN")  # noqa: F405
if not SYNC_TOKEN:  # noqa: F405
    raise ImproperlyConfigured("SYNC_TOKEN must be set for the scheduled job endpoints.")

DATABASES["default"]["CONN_MAX_AGE"] = 600  # noqa: F405
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True  # noqa: F405

# WhiteNoise serves collected static files right after the security middleware.
MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")  # noqa: F405

# --------------------------------------------------------------------- HTTPS
SECURE_SSL_REDIRECT = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=60 * 60 * 24 * 365)  # noqa: F405
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
SECURE_REFERRER_POLICY = "same-origin"
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"

# ----------------------------------------------------------------- static files
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}
WHITENOISE_AUTOREFRESH = False
WHITENOISE_USE_FINDERS = False

# --------------------------------------------------------------------- caching
# CACHE_URL is parsed in base.py; redis:// or rediss:// is recommended in prod.
CACHES = {"default": env.cache("CACHE_URL", default="locmemcache://")}  # noqa: F405

# --------------------------------------------------------- content security policy
# The nonce-based policy lives in base.py so it can be tested with dev settings;
# production always enforces it. Alpine's full build still needs 'unsafe-eval'
# for its HTML attributes; see README for the CSP-build trade-off.
CSP_ENABLED = True

# --------------------------------------------------------------------- logging
LOG_LEVEL = env("LOG_LEVEL", default="INFO").upper()  # noqa: F405
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "config.logging.JsonFormatter"}},
    "handlers": {
        "stdout": {
            "class": "logging.StreamHandler",
            "stream": "ext://sys.stdout",
            "formatter": "json",
        },
    },
    "root": {"handlers": ["stdout"], "level": LOG_LEVEL},
    "loggers": {
        "django": {"handlers": ["stdout"], "level": "INFO", "propagate": False},
        "django.request": {"handlers": ["stdout"], "level": "ERROR", "propagate": False},
        "django.security": {"handlers": ["stdout"], "level": "WARNING", "propagate": False},
        "gunicorn.error": {"handlers": ["stdout"], "level": "INFO", "propagate": False},
        "gunicorn.access": {"handlers": ["stdout"], "level": "INFO", "propagate": False},
    },
}

# ---------------------------------------------------------------------- Sentry
# Optional: set SENTRY_DSN and install sentry-sdk to enable. Off by default.
SENTRY_DSN = env("SENTRY_DSN", default="")  # noqa: F405
SENTRY_ENVIRONMENT = env("SENTRY_ENVIRONMENT", default="production")  # noqa: F405
SENTRY_RELEASE = env("SENTRY_RELEASE", default="")  # noqa: F405
SENTRY_TRACES_SAMPLE_RATE = env.float(  # noqa: F405
    "SENTRY_TRACES_SAMPLE_RATE", default=0.0
)
