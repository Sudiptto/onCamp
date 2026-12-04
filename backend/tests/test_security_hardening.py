"""Checks for the fixes from the security audit."""

import importlib

import pytest
from flask.sessions import SecureCookieSessionInterface

from app import create_app
from app.extensions import db
from app.models import Club, College, Event
from app.services.calendar_events import safe_link
from jobs.post_extraction.posts import post_url


def _sign(app, data, key):
    class KeyHolder:
        secret_key = key
        config = app.config

    return SecureCookieSessionInterface().get_signing_serializer(KeyHolder()).dumps(data)


def _reload_config(monkeypatch, **env):
    for name in ("APP_ENV", "SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    import app.config as config_module

    return importlib.reload(config_module)


def test_no_secret_key_means_a_random_key_not_a_public_one(monkeypatch):
    config_module = _reload_config(monkeypatch)
    try:
        key = config_module.BaseConfig.SECRET_KEY
        assert key != "dev-secret-key"
        assert len(key) >= config_module.MIN_SECRET_KEY_LENGTH
    finally:
        importlib.reload(config_module)


def test_cookie_signed_with_the_old_default_key_is_rejected(monkeypatch):
    # Before the fix, anyone could sign {"user_id": 1} with "dev-secret-key" and be user 1.
    config_module = _reload_config(monkeypatch)
    try:
        app = create_app({
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "RATELIMIT_ENABLED": False,
            "SECRET_KEY": config_module.BaseConfig.SECRET_KEY,
        })
        client = app.test_client()
        client.set_cookie("session", _sign(app, {"user_id": 1}, "dev-secret-key"))
        assert client.get("/api/auth/me").get_json()["user"] is None
    finally:
        importlib.reload(config_module)


@pytest.mark.parametrize("value", ["prod", "Production", "staging", "productoin"])
def test_unknown_app_env_refuses_to_start(monkeypatch, value):
    monkeypatch.setenv("APP_ENV", value)
    from app.config import get_config

    with pytest.raises(RuntimeError, match="Unknown APP_ENV"):
        get_config()


def test_production_rejects_a_short_secret_key(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "short")
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    with pytest.raises(RuntimeError, match="at least 32 characters"):
        create_app({"SECRET_KEY": "short", "RATELIMIT_ENABLED": False})


def test_security_headers_on_api_and_pages(client):
    for path in ("/api/health", "/api/not-a-route"):
        headers = client.get(path).headers
        csp = headers["Content-Security-Policy"]
        assert "default-src 'self'" in csp
        assert "frame-ancestors 'none'" in csp
        assert "https://accounts.google.com/gsi/client" in csp
        script_src = csp.split("script-src")[1].split(";")[0].split()
        # Host, not one file: the beacon loads from a versioned path under it.
        assert "https://static.cloudflareinsights.com" in script_src
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["X-Frame-Options"] == "DENY"
        assert headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_hsts_only_when_served_over_https(app, client):
    assert "Strict-Transport-Security" not in client.get("/api/health").headers
    assert "max-age=31536000" in client.get(
        "/api/health", base_url="https://localhost"
    ).headers["Strict-Transport-Security"]
    app.config["SESSION_COOKIE_SECURE"] = True
    assert "Strict-Transport-Security" in client.get("/api/health").headers


def test_health_no_longer_reveals_environment(client):
    assert "environment" not in client.get("/api/health").get_json()


def test_oversized_body_is_rejected_before_parsing(client):
    token = client.get("/api/auth/csrf").get_json()["csrf_token"]
    response = client.post(
        "/api/auth/google",
        data=b"x" * (65 * 1024),
        headers={"Content-Type": "application/json", "X-CSRF-Token": token},
    )
    assert response.status_code == 413


def test_csrf_failures_are_logged_without_secrets(client, caplog):
    caplog.set_level("WARNING", logger="oncamp.security")
    client.post("/api/auth/logout", headers={"X-CSRF-Token": "guess-123"})
    assert "security_event=csrf_rejected" in caplog.text
    assert "guess-123" not in caplog.text


@pytest.mark.parametrize("code, permalink, expected", [
    ("Cabc_-1", "", "https://www.instagram.com/p/Cabc_-1/"),
    ("", "https://www.instagram.com/p/xyz/", "https://www.instagram.com/p/xyz/"),
    ("", "javascript:alert(document.domain)", ""),
    ("", "https://evil.example/p/xyz/", ""),
    ("", "http://www.instagram.com/p/xyz/", ""),
    ("abc/../../x", "", ""),
    ("abc\r\nX-Bad: 1", "", ""),
])
def test_post_links_from_the_api_must_be_https_instagram(code, permalink, expected):
    assert post_url(code, permalink) == expected


@pytest.mark.parametrize("value, expected", [
    ("https://forms.gle/x", "https://forms.gle/x"),
    ("javascript:alert(1)", None),
    (" JAVASCRIPT:alert(1)", None),
    ("data:text/html,x", None),
    (None, None),
])
def test_safe_link_only_passes_http_urls(value, expected):
    assert safe_link(value) == expected


def test_already_stored_bad_link_is_not_served(client, app):
    from datetime import datetime, timedelta

    from app.services.event_archive import campus_now

    college = College(key="hunter", name="Hunter", seed_account="hunterusg")
    db.session.add(college)
    db.session.flush()
    club = Club(name="Test Club", instagram_handle="test", college_id=college.id, is_active=True)
    db.session.add(club)
    db.session.flush()
    start = campus_now() + timedelta(days=1)
    db.session.add(Event(
        club_id=club.id, college_id=college.id, title="Bad Link", start_time=start,
        source_url="javascript:alert(1)", google_form_url="javascript:alert(2)",
    ))
    db.session.commit()

    event = client.get("/api/events").get_json()["events"][0]
    assert event["post_link"] is None
    assert event["event_link"] is None
