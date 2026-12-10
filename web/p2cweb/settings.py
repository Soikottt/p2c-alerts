"""Settings for the P2C Alert Center web app.

Secrets come from environment variables (or the .env file in the main project folder).
Nothing secret is written in this file.
"""
import secrets
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from . import dburl

BASE_DIR = Path(__file__).resolve().parent.parent      # .../web
PROJECT_DIR = BASE_DIR.parent                          # the folder with app.py, engine.py, auth.py ...

# The web app re-uses the Streamlit app's own modules (config, db, auth). Added at the END of the search path
# so they can never hide an installed package.
if str(PROJECT_DIR) not in sys.path:
    sys.path.append(str(PROJECT_DIR))

import config  # noqa: E402  (main project: reads the environment and .env)


def env(name, default=""):
    value = config.get_secret(name)
    return default if value in (None, "") else str(value).strip()


def env_bool(name):
    return env(name).lower() in ("1", "true", "yes", "on")


LOCAL = env_bool("DJANGO_LOCAL")          # set by run_local.py: plain http on your own computer
DEBUG = LOCAL and env_bool("DJANGO_DEBUG")    # error details are never shown on a public server

SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if not LOCAL:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY is missing. Add a long random text as an environment variable.")
    SECRET_KEY = secrets.token_urlsafe(50)     # local use only: you log in again after a restart
elif not LOCAL and len(SECRET_KEY) < 32:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY is too short. Use at least 32 random characters.")

_render_host = env("RENDER_EXTERNAL_HOSTNAME")     # Render sets this by itself
ALLOWED_HOSTS = [h.strip() for h in env("DJANGO_ALLOWED_HOSTS").split(",") if h.strip()]
if _render_host:
    ALLOWED_HOSTS.append(_render_host)
if LOCAL:
    ALLOWED_HOSTS += ["127.0.0.1", "localhost"]
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS is missing (your web address, for example myapp.onrender.com).")
CSRF_TRUSTED_ORIGINS = [f"https://{h.lstrip('.')}" for h in ALLOWED_HOSTS if h not in ("*", "127.0.0.1", "localhost")]

# No django.contrib apps that need their own tables: the web app never creates or changes anything in your database.
INSTALLED_APPS = ["django.contrib.messages", "django.contrib.staticfiles", "portal"]
MIGRATION_MODULES = {"portal": None}

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "portal.middleware.PortalUploadLimitMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "portal.middleware.SecurityHeadersMiddleware",
    "portal.middleware.DatabaseErrorMiddleware",
    "portal.middleware.LoginRequiredMiddleware",
]

ROOT_URLCONF = "p2cweb.urls"
WSGI_APPLICATION = "p2cweb.wsgi.application"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.messages.context_processors.messages",
        "portal.context.layout",
        "portal.context.blacklisted",
    ]},
}]

try:
    DATABASES = {"default": dburl.parse(env("DATABASE_URL"))}
except ValueError as e:
    raise ImproperlyConfigured(f"{e} Add it as an environment variable (or in the .env file).") from None

# Login is kept in a signed cookie, so no session table is needed.
SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 7          # log in again after 7 days
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = not LOCAL
# Affiliate manager portal: a manager is signed out this long after signing in, and after this long without a click
def _whole(name, default, low, high):
    try:
        return min(max(int(env(name, default)), low), high)
    except ValueError:
        return int(default)


MANAGER_SESSION_SECONDS = _whole("MANAGER_SESSION_HOURS", "12", 1, 168) * 3600
MANAGER_IDLE_SECONDS = _whole("MANAGER_IDLE_MINUTES", "120", 5, 1440) * 60
# "Saved" messages are kept in a cookie too
MESSAGE_STORAGE = "django.contrib.messages.storage.cookie.CookieStorage"
CSRF_COOKIE_SECURE = not LOCAL
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "portal.views.csrf_failure"
SECURE_PROXY_SSL_HEADER = None if LOCAL else ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = not LOCAL
SECURE_REDIRECT_EXEMPT = [r"^healthz$"]
SECURE_HSTS_SECONDS = 0 if LOCAL else 60 * 60 * 24 * 30
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 20000        # the target watchlist sends a few fields for every target

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_TZ = True
USE_I18N = False

STATIC_URL = "/static/"
STATIC_ROOT = None if LOCAL else BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage" if LOCAL
                    else "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
WHITENOISE_USE_FINDERS = LOCAL
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
        "portal": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
