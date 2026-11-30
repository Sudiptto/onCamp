"""Tests for the review fixes on top of sudiptto/securityFix."""

import importlib
import sys
from datetime import datetime, timedelta

import pytest

from app import create_app
from app.extensions import db
from app.models import Club, College, Event
from app.services import calendar_events

LONG_KEY = "k" * 48
NOW = datetime(2026, 10, 27, 8)


def _app(**overrides):
    config = {
        "TESTING": True,
        "SECRET_KEY": "test-key",
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "AUTO_CREATE_TABLES": False,
        "RATELIMIT_ENABLED": False,
        "EVENTS_CACHE_SECONDS": 0,
        **overrides,
    }
    app = create_app(config)
    with app.app_context():
        db.create_all()
    return app


def _add_college(key, handle):
    college = College(key=key, name=key.title(), seed_account=f"{key}usg")
    db.session.add(college)
    db.session.flush()
    club = Club(college_id=college.id, name=f"{key} club", instagram_handle=handle)
    db.session.add(club)
    db.session.flush()
    return college, club


def _add_event(college, club, title, days=1):
    db.session.add(Event(
        college_id=college.id, club_id=club.id, post_id=title, title=title,
        start_time=(NOW + timedelta(days=days)).replace(hour=18),
    ))
    db.session.commit()


@pytest.fixture()
def frozen_clock(monkeypatch):
    monkeypatch.setattr("app.api.routes.campus_now", lambda: NOW)
    monkeypatch.setattr("app.services.calendar_events.campus_now", lambda now=None: NOW)


# --- TRUST_PROXY: required by the web server, not by scheduled jobs ---

def _import_run():
    sys.modules.pop("run", None)
    return importlib.import_module("run")


def test_production_web_server_refuses_to_start_without_trust_proxy(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("TRUST_PROXY", raising=False)
    with pytest.raises(RuntimeError, match="TRUST_PROXY must be set"):
        _import_run()


def test_production_jobs_start_without_trust_proxy(monkeypatch):
    # The Azure Functions sweep and the CLI scripts call create_app() directly.
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("TRUST_PROXY", raising=False)
    app = create_app({
        "SECRET_KEY": LONG_KEY,
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "RATELIMIT_ENABLED": False,
    })
    assert app.config["AUTO_CREATE_TABLES"] is False


# --- Database pool sized for a Burstable Postgres ---

def test_postgres_pool_is_small_enough_for_burstable_postgres():
    app = create_app({
        "SECRET_KEY": "test-key",
        "SQLALCHEMY_DATABASE_URI": "postgresql+psycopg2://user:pass@localhost:5432/oncamp",
        "AUTO_CREATE_TABLES": False,
    })
    options = app.config["SQLALCHEMY_ENGINE_OPTIONS"]
    assert options["pool_size"] == 4
    assert options["max_overflow"] == 2
    assert options["pool_pre_ping"] is True
    with app.app_context():
        # Creating the engine doesn't connect, so this needs no database.
        assert db.engine.pool.size() == 4


def test_sqlite_gets_no_postgres_pool_options():
    app = _app()
    assert "pool_size" not in app.config.get("SQLALCHEMY_ENGINE_OPTIONS", {})


# --- Rate limit stays generous for students sharing campus Wi-Fi ---

def test_event_routes_have_no_stricter_per_route_limit():
    # A 30/min limit on events would lock out a building of students sharing one Wi-Fi IP.
    # Events are cheap now (cached), so they fall under the default limit like everything else.
    # (Checked on the limiter directly: the shared Limiter keeps the first test app's defaults,
    # so counting 429s across apps in one test run isn't reliable.)
    from app.extensions import limiter

    import app.api.routes  # noqa: F401  (registers the routes)

    limited = set(limiter.limit_manager._decorated_limits)
    assert not any("routes" in name for name in limited)
    assert any(name.startswith("app.api.auth.google_login") for name in limited)


def test_default_rate_limit_is_120_per_minute():
    assert _app().config["RATELIMIT_DEFAULT"] == "120 per minute"


# --- Origin secret blocks requests that skip Cloudflare ---

def test_origin_secret_rejects_requests_without_it(frozen_clock):
    client = _app(ORIGIN_AUTH_SECRET="s3cret-value").test_client()
    assert client.get("/api/events").status_code == 403
    assert client.get("/api/events", headers={"X-Origin-Auth": "wrong"}).status_code == 403
    assert client.get("/api/events", headers={"X-Origin-Auth": "s3cret-value"}).status_code == 200


def test_origin_secret_still_allows_azure_health_probes():
    client = _app(ORIGIN_AUTH_SECRET="s3cret-value").test_client()
    assert client.get("/api/health").status_code == 200


def test_no_origin_secret_means_no_check(frozen_clock):
    client = _app().test_client()
    assert client.get("/api/events").status_code == 200


# --- Events are reused briefly, and only this college's events are shown ---

def test_event_results_are_reused_within_the_cache_window(frozen_clock):
    app = _app(EVENTS_CACHE_SECONDS=60)
    client = app.test_client()
    with app.app_context():
        college, club = _add_college("hunter", "hunter_club")
        _add_event(college, club, "first")
        assert client.get("/api/events").get_json()["count"] == 1

        _add_event(college, club, "second")
        assert client.get("/api/events").get_json()["count"] == 1  # reused

        calendar_events._EVENTS_CACHE.clear()
        assert client.get("/api/events").get_json()["count"] == 2


def test_cached_events_still_apply_the_signed_out_limit(frozen_clock):
    app = _app(EVENTS_CACHE_SECONDS=60, ANON_EVENT_DAYS=7)
    client = app.test_client()
    with app.app_context():
        college, club = _add_college("hunter", "hunter_club")
        _add_event(college, club, "soon", days=1)
        _add_event(college, club, "later", days=20)
        for _ in range(2):
            body = client.get("/api/events").get_json()
            assert [event["event_name"] for event in body["events"]] == ["soon"]
            assert body["locked_count"] == 1


def test_event_cache_is_bounded(frozen_clock, monkeypatch):
    monkeypatch.setattr(calendar_events, "EVENTS_CACHE_MAX_KEYS", 3)
    app = _app(EVENTS_CACHE_SECONDS=60)
    client = app.test_client()
    for club_id in range(1, 10):
        client.get(f"/api/events/filter?range=all&club_id={club_id}")
    assert len(calendar_events._EVENTS_CACHE) <= 3


def test_events_from_another_college_are_not_shown(frozen_clock, monkeypatch):
    monkeypatch.setenv("COLLEGE_KEY", "hunter")
    app = _app()
    client = app.test_client()
    with app.app_context():
        hunter, hunter_club = _add_college("hunter", "hunter_club")
        baruch, baruch_club = _add_college("baruch", "baruch_club")
        _add_event(hunter, hunter_club, "hunter-event")
        _add_event(baruch, baruch_club, "baruch-event")
        names = [event["event_name"] for event in client.get("/api/events").get_json()["events"]]
    assert names == ["hunter-event"]
