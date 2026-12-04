"""Security headers and security-event logging for every response."""

import logging
import secrets
from ipaddress import ip_address

from flask import Flask, current_app, jsonify, request

security_log = logging.getLogger("oncamp.security")

# What the page is allowed to load. 'self' covers our own JS/CSS bundle. Google sign-in
# needs its script, its button iframe, its stylesheet, and its network calls. Fonts come
# from Google Fonts. Club photos come from Instagram's CDN, whose hostnames vary, so
# images allow any https source. Nothing can frame us, and no plugins or <base> tricks.
CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'self'",
    # Cloudflare Web Analytics injects its beacon into our HTML from a versioned path
    # (/beacon.min.js/v...), so allow the host rather than one exact file. It reports back to
    # our own origin (/cdn-cgi/rum), which connect-src 'self' already allows.
    "script-src 'self' https://accounts.google.com/gsi/client"
    " https://static.cloudflareinsights.com",
    "style-src 'self' https://fonts.googleapis.com https://accounts.google.com/gsi/style",
    "font-src 'self' https://fonts.gstatic.com",
    "img-src 'self' data: https:",
    "connect-src 'self' https://accounts.google.com/gsi/",
    "frame-src https://accounts.google.com/gsi/",
    "frame-ancestors 'none'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
])

STATIC_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    # Don't let the browser guess a different content type than the one we send.
    "X-Content-Type-Options": "nosniff",
    # Older browsers that don't read frame-ancestors still get clickjacking protection.
    "X-Frame-Options": "DENY",
    # Links out to Instagram or Google Forms send our origin, not the full URL.
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

# Browsers remember this for a year and refuse plain http for the site after that.
HSTS = "max-age=31536000; includeSubDomains"


def client_ip() -> str:
    peer = request.remote_addr or "unknown"
    networks = current_app.config.get("CLOUDFLARE_PROXY_NETWORKS", ())
    try:
        peer_ip = ip_address(peer)
    except ValueError:
        return peer

    if any(peer_ip in network for network in networks):
        forwarded_ip = request.headers.get("CF-Connecting-IP", "")
        try:
            if "%" in forwarded_ip:
                raise ValueError("scoped address")
            return str(ip_address(forwarded_ip))
        except ValueError:
            security_log.warning("Invalid or missing CF-Connecting-IP from trusted proxy %s", peer)
    return peer


def log_security_event(event: str, **details) -> None:
    # Only ever log the kind of event, the route, and the IP. Never tokens, cookies or bodies.
    extra = " ".join(f"{key}={value}" for key, value in details.items())
    security_log.warning(
        "security_event=%s path=%s ip=%s %s", event, request.path, client_ip(), extra
    )


# Header that Cloudflare adds (Transform Rule) when ORIGIN_AUTH_SECRET is configured.
ORIGIN_AUTH_HEADER = "X-Origin-Auth"
# Azure health probes reach the container directly, without going through Cloudflare.
ORIGIN_AUTH_EXEMPT_PATHS = {"/api/health"}


def init_security(app: Flask) -> None:
    @app.before_request
    def require_origin_auth():
        # Cloudflare's IP ranges are shared by every Cloudflare customer, so an IP allow-list
        # alone lets anyone route their own Cloudflare zone at us. A secret only our zone
        # sends closes that gap, and also blocks direct hits on *.azurecontainerapps.io.
        secret = app.config.get("ORIGIN_AUTH_SECRET")
        if not secret or request.path in ORIGIN_AUTH_EXEMPT_PATHS:
            return None
        supplied = request.headers.get(ORIGIN_AUTH_HEADER, "")
        if supplied and secrets.compare_digest(supplied.encode(), secret.encode()):
            return None
        log_security_event("origin_auth_failed")
        return jsonify({"error": "Forbidden."}), 403

    @app.after_request
    def add_security_headers(response):
        for name, value in STATIC_HEADERS.items():
            response.headers.setdefault(name, value)
        # Only send HSTS when the site is served over HTTPS: either this request came in on
        # https, or the app is configured with Secure cookies (production always is). Behind
        # Azure ingress request.is_secure is only right with TRUST_PROXY=1, hence the second
        # check. Sending HSTS on plain-http localhost would lock dev out.
        if request.is_secure or app.config.get("SESSION_COOKIE_SECURE"):
            response.headers.setdefault("Strict-Transport-Security", HSTS)
        return response
