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

    # How many days ahead logged out people can see. Signing in shows the rest.
    ANON_EVENT_DAYS = int(os.getenv("ANON_EVENT_DAYS", "7"))

    # Rate limiting: per-IP limits on all API routes. For production, use a shared backend
    # (redis://) so limits persist across restarts and replicas enforce them together.
    # Using memory:// means each restart resets counts, and each replica counts separately—
    # trivial for attackers to bypass by rotating IPs or waiting for restarts.
    # Default limit is conservative to prevent accidental DoS (e.g., buggy polling scripts).
    RATELIMIT_ENABLED = os.getenv("RATELIMIT_ENABLED", "1") == "1"
    RATELIMIT_DEFAULT = os.getenv("RATELIMIT_DEFAULT", "60 per minute")  # Down from 120
    RATELIMIT_STORAGE_URI = os.getenv("RATELIMIT_STORAGE_URI", "memory://")
    
    # Per-endpoint overrides: /api/events is expensive (joins, filters, formats all upcoming events)
    # so it gets a tighter limit. Burst limits prevent rapid-fire requests.
    RATELIMIT_OVERRIDES = {
        "get_all_upcoming_events": "30 per minute",  # Expensive DB query
        "filter_events": "30 per minute",
        "get_archived_events": "30 per minute",
    }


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
