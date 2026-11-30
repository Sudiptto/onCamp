import runpy
from pathlib import Path

import dotenv
import pytest

from app import create_app
from app.extensions import db

LONG_KEY = "k" * 48


def test_root_env_is_loaded_before_database_config(monkeypatch):
    config_path = Path(__file__).resolve().parents[1] / "app" / "config.py"
    loaded_paths = []

    def load_config(path):
        loaded_paths.append(path)
        monkeypatch.setenv("DATABASE_URL", "sqlite:///calendar-test.db")

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(dotenv, "load_dotenv", load_config)
    config = runpy.run_path(str(config_path))
    assert loaded_paths == [config_path.parents[2] / ".env"]
    assert config["BaseConfig"].SQLALCHEMY_DATABASE_URI == "sqlite:///calendar-test.db"


def test_production_requires_a_database_url(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError, match="DATABASE_URL must be set"):
        create_app({"SECRET_KEY": LONG_KEY})


def test_production_does_not_create_tables_on_startup(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("TRUST_PROXY", "1")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(db, "create_all", lambda: pytest.fail("unexpected schema creation"))

    app = create_app({
        "SECRET_KEY": LONG_KEY,
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "RATELIMIT_ENABLED": False,
    })

    assert app.config["AUTO_CREATE_TABLES"] is False


def test_trusted_proxy_uses_only_the_rightmost_forwarded_address(monkeypatch):
    from flask import request

    monkeypatch.setenv("TRUST_PROXY", "1")
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "test-key",
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "AUTO_CREATE_TABLES": False,
        "RATELIMIT_ENABLED": False,
    })

    @app.get("/proxy-test")
    def proxy_test():
        return request.remote_addr

    response = app.test_client().get(
        "/proxy-test",
        headers={"X-Forwarded-For": "203.0.113.1, 198.51.100.2"},
    )
    assert response.get_data(as_text=True) == "198.51.100.2"


def test_cloudflare_ips_only_trusted_from_configured_proxy(monkeypatch):
    monkeypatch.setenv("TRUST_PROXY", "1")
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "test-key",
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "AUTO_CREATE_TABLES": False,
        "RATELIMIT_DEFAULT": "3 per minute",
        "CLOUDFLARE_PROXY_CIDRS": "198.51.100.0/24,2001:db8:1::/48",
    })
    client = app.test_client()

    def hit(peer, visitor):
        return client.get("/api/health", headers={
            "X-Forwarded-For": f"192.0.2.99, {peer}",
            "CF-Connecting-IP": visitor,
        }).status_code

    assert hit("198.51.100.1", "203.0.113.1") == 200
    assert hit("198.51.100.1", "203.0.113.2") == 200
    assert hit("198.51.100.1", "203.0.113.1") == 200
    assert hit("198.51.100.1", "203.0.113.1") == 200
    assert hit("2001:db8:1::1", "203.0.113.1") == 429
    assert hit("192.0.2.10", "203.0.113.3") == 200
    assert hit("192.0.2.10", "203.0.113.4") == 200
    assert hit("192.0.2.10", "203.0.113.5") == 200
    assert hit("192.0.2.10", "203.0.113.4") == 429


def test_cloudflare_invalid_header_falls_back_to_peer(monkeypatch, caplog):
    from app.security import client_ip

    monkeypatch.setenv("TRUST_PROXY", "1")
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "test-key",
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "AUTO_CREATE_TABLES": False,
        "RATELIMIT_ENABLED": False,
        "CLOUDFLARE_PROXY_CIDRS": "198.51.100.0/24",
    })

    @app.get("/client-ip-test")
    def client_ip_test():
        return client_ip()

    response = app.test_client().get("/client-ip-test", headers={
        "X-Forwarded-For": "198.51.100.1",
        "CF-Connecting-IP": "203.0.113.1, 203.0.113.2",
    })
    assert response.get_data(as_text=True) == "198.51.100.1"
    assert "Invalid or missing CF-Connecting-IP" in caplog.text


def test_cloudflare_cidrs_require_trusted_ingress(monkeypatch):
    monkeypatch.delenv("TRUST_PROXY", raising=False)
    with pytest.raises(RuntimeError, match="requires TRUST_PROXY=1"):
        create_app({"CLOUDFLARE_PROXY_CIDRS": "198.51.100.0/24"})


def test_cloudflare_cidrs_must_be_valid(monkeypatch):
    monkeypatch.setenv("TRUST_PROXY", "1")
    with pytest.raises(RuntimeError, match="valid CIDRs"):
        create_app({"CLOUDFLARE_PROXY_CIDRS": "not-a-network"})
