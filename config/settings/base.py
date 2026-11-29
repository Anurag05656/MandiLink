"""Settings shared by every environment.

Configuration comes from the environment, loaded from ``.env`` via django-environ.
Never hard-code secrets here; see ``.env.example`` for the expected keys.
"""

from pathlib import Path

import dj_database_url
import environ

# mandilink/config/settings/base.py -> project root
BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

# Used only when no SECRET_KEY is configured, so a fresh clone runs out of the box.
# Production settings refuse this value.
DEV_SECRET_KEY = "django-insecure-mandilink-dev-only-change-me"

SECRET_KEY = env("SECRET_KEY", default=DEV_SECRET_KEY)
DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# ---------------------------------------------------------------- applications
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "django_tailwind_cli",
]

LOCAL_APPS = [
    "apps.core",
    "apps.prices",
    "apps.insights",
    "apps.accounts",
    "apps.marketplace",
    "apps.alerts",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# WhiteNoise is added in prod.py, after SecurityMiddleware. In development Django's
# staticfiles app serves assets straight from static/.
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "config.middleware.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.ProfileLanguageMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "builtins": [
                "django.templatetags.i18n",
                "apps.insights.templatetags.insight_tags",
            ],
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.alerts.context_processors.notification_bell",
                "config.context_processors.csp_nonce",
                "config.context_processors.pwa",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# -------------------------------------------------------------------- database
DATABASE_URL = env("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")
DATABASES = {"default": dj_database_url.parse(DATABASE_URL)}

# A relative SQLite path (e.g. sqlite:///db.sqlite3) is resolved against the project
# root rather than the current working directory.
if DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3":
    sqlite_name = Path(DATABASES["default"]["NAME"])
    if not sqlite_name.is_absolute():
        DATABASES["default"]["NAME"] = BASE_DIR / sqlite_name

# ------------------------------------------------------------------ passwords
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ----------------------------------------------------------------------- auth
# Built-in User.username stores the normalised email; see ARCHITECTURE §6.
LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/me/"
LOGOUT_REDIRECT_URL = "/"

# ------------------------------------------------------------------ i18n / tz
LANGUAGE_CODE = "en"
LANGUAGES = [
    ("en", "English"),
    ("hi", "Hindi"),
    ("pa", "Punjabi"),
]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------- static
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Tailwind: the source CSS is ours (design tokens live there), output is
# static/css/tailwind.css. Run `python manage.py tailwind build` after changing styles.
TAILWIND_CLI_DIST_CSS = "css/tailwind.css"
TAILWIND_CLI_SRC_CSS = BASE_DIR / "tailwind.src.css"
TAILWIND_CLI_VERSION = "4.1.3"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --------------------------------------------------------------------- caching
CACHES = {"default": env.cache("CACHE_URL", default="locmemcache://")}

# The health endpoint treats data older than this as stale, not unhealthy.
HEALTH_MAX_SYNC_AGE_HOURS = env.float("HEALTH_MAX_SYNC_AGE_HOURS", default=36)

# Shared secret for the token-protected /internal/* scheduler endpoints. The
# external scheduler only needs this value; it never sees the API or DB secrets.
SYNC_TOKEN = env("SYNC_TOKEN", default="")

# Free OpenStreetMap-backed distance lookup for the Best Market Finder. Results
# are cached, and a failed lookup falls back to the user's flat estimate.
DISTANCE_GEOCODE_URL = env(
    "DISTANCE_GEOCODE_URL", default="https://nominatim.openstreetmap.org/search"
)
DISTANCE_ROUTE_URL = env(
    "DISTANCE_ROUTE_URL",
    default="https://router.project-osrm.org/route/v1/driving",
)
DISTANCE_USER_AGENT = env(
    "DISTANCE_USER_AGENT", default="MandiLink/1.0 (public distance estimates)"
)
DISTANCE_CACHE_TTL = env.int("DISTANCE_CACHE_TTL", default=60 * 60 * 24 * 30)
DISTANCE_TIMEOUT = env.float("DISTANCE_TIMEOUT", default=8.0)
DISTANCE_MAX_KM = env.float("DISTANCE_MAX_KM", default=4000.0)
DISTANCE_MIN_INTERVAL_SECONDS = env.float("DISTANCE_MIN_INTERVAL_SECONDS", default=1.0)

# The installable PWA is on by default outside DEBUG. It caches only public price
# pages; accounts, alerts and marketplace pages are never stored offline.
PWA_ENABLED = env.bool("PWA_ENABLED", default=not DEBUG)

# CSP is opt-in per environment; prod.py enables it by default. The same policy
# can be enabled locally with CSP_ENABLED=True to reproduce production behaviour.
CSP_ENABLED = env.bool("CSP_ENABLED", default=False)  # noqa: F405
CSP_POLICY = (
    "default-src 'self'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "object-src 'none'; "
    "script-src 'self' 'nonce-{nonce}' 'unsafe-eval'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "manifest-src 'self'; "
    "worker-src 'self'; "
    "upgrade-insecure-requests"
)

# ----------------------------------------------------------------------- email
# Discrete SMTP variables take priority so credentials stay readable in .env.
# EMAIL_URL is still supported for other django-environ backends (console, file, memory).
if env("EMAIL_HOST", default=""):
    EMAIL_BACKEND = env(
        "EMAIL_BACKEND", default="django.core.mail.backends.smtp.EmailBackend"
    )
    EMAIL_HOST = env("EMAIL_HOST")
    EMAIL_PORT = env.int("EMAIL_PORT", default=587)
    EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
    EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
    EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
    EMAIL_USE_SSL = env.bool("EMAIL_USE_SSL", default=False)
    EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=10)
    EMAIL_CONFIG = {
        "EMAIL_BACKEND": EMAIL_BACKEND,
        "EMAIL_HOST": EMAIL_HOST,
        "EMAIL_PORT": EMAIL_PORT,
        "EMAIL_HOST_USER": EMAIL_HOST_USER,
        "EMAIL_HOST_PASSWORD": EMAIL_HOST_PASSWORD,
        "EMAIL_USE_TLS": EMAIL_USE_TLS,
        "EMAIL_USE_SSL": EMAIL_USE_SSL,
        "EMAIL_TIMEOUT": EMAIL_TIMEOUT,
    }
else:
    EMAIL_CONFIG = env.email("EMAIL_URL", default="consolemail://")
    vars().update(EMAIL_CONFIG)

DEFAULT_FROM_EMAIL = (
    env("DEFAULT_FROM_EMAIL", default="") or "MandiLink <no-reply@mandilink.local>"
)

# ------------------------------------------------------------- data.gov.in API
# Prices are rupees per quintal (100 kg). The key is server-side only.
DATA_GOV_API_KEY = env("DATA_GOV_API_KEY", default="")
DATA_GOV_RESOURCE_ID = env(
    "DATA_GOV_RESOURCE_ID", default="9ef84268-d588-465a-a308-a864a43d0070"
)
DEFAULT_STATE = env("DEFAULT_STATE", default="")
