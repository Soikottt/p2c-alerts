"""Turns the DATABASE_URL secret (the same one Streamlit uses) into Django's database settings."""
from urllib.parse import parse_qsl, unquote, urlsplit

ALLOWED_OPTIONS = {"sslmode", "sslrootcert", "sslcert", "sslkey", "channel_binding", "options", "connect_timeout",
                   "application_name", "target_session_attrs", "gssencmode"}


def parse(url):
    url = str(url or "").strip().strip('"').strip("'").strip()
    if not url:
        raise ValueError("DATABASE_URL is empty.")
    scheme = url.split("://", 1)[0].lower()
    if "://" not in url or scheme not in ("postgres", "postgresql", "postgresql+psycopg2"):
        raise ValueError("DATABASE_URL must start with postgresql://")
    parts = urlsplit(url)
    name = unquote(parts.path.lstrip("/"))
    if not name:
        raise ValueError("DATABASE_URL has no database name at the end.")
    options = {k: v for k, v in parse_qsl(parts.query) if k in ALLOWED_OPTIONS}
    options.setdefault("connect_timeout", "15")
    # Neon silently drops idle connections: these make a dead one fail quickly instead of hanging.
    options.update(keepalives=1, keepalives_idle=20, keepalives_interval=5, keepalives_count=3)
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": name,
        "USER": unquote(parts.username or ""),
        "PASSWORD": unquote(parts.password or ""),
        "HOST": unquote(parts.hostname or ""),
        "PORT": str(parts.port or ""),
        "OPTIONS": options,
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "DISABLE_SERVER_SIDE_CURSORS": True,      # needed behind Neon's connection pooler
    }
