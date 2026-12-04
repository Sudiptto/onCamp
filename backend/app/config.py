import os
import secrets
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


# Flask signs the session cookie with SECRET_KEY, so anyone who knows the key can make a
# cookie that says they are any user. With no key set we make a random one for this process
# instead of falling back to a fixed string that is public in this repo. Dev sessions just
# reset when the server restarts.
MIN_SECRET_KEY_LENGTH = 32


class BaseConfig:
    SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_hex(32)
    DEBUG = os.getenv("FLASK_DEBUG", "0") == "1"
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "sqlite:///oncamp_dev.db",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # HTTP-only so JavaScript can't read the session cookie.
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = os.getenv("SESSION_COOKIE_SAMESITE", "Lax")
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

    # Biggest request body we read. Our JSON bodies are a few KB at most (a Google
    # credential is under 4 KB), so anything bigger gets a 413 before it is parsed.
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH", str(64 * 1024)))

    # Client ID from the Google Cloud Console. Tokens made for any other app get rejected.
    GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")

    # What logged out people see: a teaser of the soonest events, never more than
    # ANON_EVENT_DAYS ahead. Signing in shows the rest.
    ANON_EVENT_DAYS = int(os.getenv("ANON_EVENT_DAYS", "7"))
    ANON_VISIBLE_SHARE = float(os.getenv("ANON_VISIBLE_SHARE", "0.25"))  # share of upcoming events shown
    ANON_MIN_VISIBLE = int(os.getenv("ANON_MIN_VISIBLE", "3"))  # always show at least this many
    ANON_FREE_FOOD_LIMIT = int(os.getenv("ANON_FREE_FOOD_LIMIT", "2"))  # free food is the best hook
    ANON_BUSY_DAY = int(os.getenv("ANON_BUSY_DAY", "3"))  # this many today locks tomorrow onward

    # In-memory limits are per worker and reset on restart. This is a backstop, not the
    # DDoS defense (Cloudflare's edge rate limit is). Keep it generous: students on campus
    # Wi-Fi share a few public IPs, so a tight per-IP limit locks out a whole building.
    RATELIMIT_ENABLED = os.getenv("RATELIMIT_ENABLED", "1") == "1"
    RATELIMIT_DEFAULT = os.getenv("RATELIMIT_DEFAULT", "120 per minute")
    RATELIMIT_STORAGE_URI = "memory://"
    CLOUDFLARE_PROXY_CIDRS = os.getenv("CLOUDFLARE_PROXY_CIDRS", "")

    # Shared secret that Cloudflare adds to every request (Transform Rule). When set, requests
    # without it get a 403, so nobody can skip Cloudflare by calling *.azurecontainerapps.io.
    ORIGIN_AUTH_SECRET = os.getenv("ORIGIN_AUTH_SECRET", "")

    # Events change only when the sweep runs (every 10 minutes), so reuse a query result for a
    # few seconds instead of hitting the database on every page view. 0 turns it off.
    EVENTS_CACHE_SECONDS = int(os.getenv("EVENTS_CACHE_SECONDS", "30"))

    # Database connections per worker process (Postgres only). See app/__init__.py.
    DB_POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "4"))
    DB_MAX_OVERFLOW = int(os.getenv("DB_MAX_OVERFLOW", "2"))


class DevelopmentConfig(BaseConfig):
    DEBUG = True


class ProductionConfig(BaseConfig):
    DEBUG = False
    SESSION_COOKIE_SECURE = True
    AUTO_CREATE_TABLES = False


config = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}


def get_config():
    # An unknown APP_ENV ("prod", "Production", a typo) used to fall back to development
    # quietly: debug on, no Secure cookie, and no production checks. Refuse to start instead.
    environment = os.getenv("APP_ENV", "development")
    if environment not in config:
        raise RuntimeError(
            f"Unknown APP_ENV {environment!r}. Use one of: {', '.join(sorted(config))}."
        )
    return config[environment]
