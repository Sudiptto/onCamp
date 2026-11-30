import logging
import os
from ipaddress import ip_network

from flask import Flask, jsonify, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

from .api import api_bp
from .config import MIN_SECRET_KEY_LENGTH, get_config
from .extensions import cors, db, limiter
from .security import init_security, log_security_event
from . import models  # noqa: F401  (importing registers the tables with SQLAlchemy)

DEFAULT_CORS_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"


def create_app(config_overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(get_config())
    app.config["FRONTEND_DIST_DIR"] = os.path.abspath(
        os.path.join(app.root_path, "..", "frontend_dist")
    )
    app.config.update(config_overrides or {})

    cloudflare_cidrs = app.config.get("CLOUDFLARE_PROXY_CIDRS", "")
    if cloudflare_cidrs and os.getenv("TRUST_PROXY") != "1":
        raise RuntimeError("CLOUDFLARE_PROXY_CIDRS requires TRUST_PROXY=1 behind Azure ingress.")
    try:
        app.config["CLOUDFLARE_PROXY_NETWORKS"] = tuple(
            ip_network(cidr.strip()) for cidr in cloudflare_cidrs.split(",") if cidr.strip()
        )
    except ValueError as exc:
        raise RuntimeError("CLOUDFLARE_PROXY_CIDRS must contain valid CIDRs.") from exc
    if cloudflare_cidrs and not app.config["CLOUDFLARE_PROXY_NETWORKS"]:
        raise RuntimeError("CLOUDFLARE_PROXY_CIDRS must contain valid CIDRs.")

    if os.getenv("TRUST_PROXY") == "1":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    if (
        os.getenv("APP_ENV") == "production"
        and not os.getenv("SECRET_KEY")
        and not (config_overrides or {}).get("SECRET_KEY")
    ):
        raise RuntimeError("SECRET_KEY must be set in production.")

    if os.getenv("APP_ENV") == "production" and len(app.config["SECRET_KEY"]) < MIN_SECRET_KEY_LENGTH:
        raise RuntimeError(
            f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters in production."
        )

    if (
        os.getenv("APP_ENV") == "production"
        and not os.getenv("DATABASE_URL")
        and not (config_overrides or {}).get("SQLALCHEMY_DATABASE_URI")
    ):
        raise RuntimeError("DATABASE_URL must be set in production.")

    if os.getenv("APP_ENV") == "production":
        # TRUST_PROXY is critical: without it, everyone shares the same IP behind Azure ingress,
        # making rate limiting ineffective (one user blocks everyone) and creating a DoS vector.
        if os.getenv("TRUST_PROXY") != "1":
            raise RuntimeError(
                "TRUST_PROXY must be set to '1' in production. Without it, every visitor "
                "appears as the same IP (Azure ingress), making rate limiting ineffective "
                "and turning it into a self-inflicted DoS attack."
            )
        # Rate limiting must use a shared backend in production, not in-process memory.
        if app.config.get("RATELIMIT_STORAGE_URI", "").startswith("memory://"):
            logging.getLogger(__name__).warning(
                "Rate limits are kept in process memory. They reset on restart and each "
                "worker and replica counts separately."
            )

    db.init_app(app)
    limiter.init_app(app)
    init_security(app)

    origins = [
        origin.strip()
        for origin in os.getenv("CORS_ORIGINS", DEFAULT_CORS_ORIGINS).split(",")
        if origin.strip()
    ]
    cors.init_app(app, resources={r"/api/*": {"origins": origins}}, supports_credentials=True)

    app.register_blueprint(api_bp)

    @app.get("/")
    def frontend_index():
        return send_from_directory(app.config["FRONTEND_DIST_DIR"], "index.html")

    @app.get("/assets/<path:filename>")
    def frontend_assets(filename):
        return send_from_directory(
            os.path.join(app.config["FRONTEND_DIST_DIR"], "assets"), filename
        )

    @app.errorhandler(429)
    def too_many_requests(_error):
        log_security_event("rate_limited")
        return jsonify({"error": "Too many requests, please slow down."}), 429

    @app.errorhandler(413)
    def request_too_large(_error):
        log_security_event("request_too_large")
        return jsonify({"error": "That request is too large."}), 413

    if app.config.get("AUTO_CREATE_TABLES", True):
        with app.app_context():
            db.create_all()

    return app
