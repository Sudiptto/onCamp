import os

from app import create_app


def require_trusted_proxy() -> None:
    # Only the web server needs this. Behind Azure ingress without TRUST_PROXY, every visitor
    # shares one IP, so one person hitting the rate limit blocks everyone. Scheduled jobs call
    # create_app() too but serve no HTTP, so the check lives here instead of in create_app().
    if os.getenv("APP_ENV") == "production" and os.getenv("TRUST_PROXY") != "1":
        raise RuntimeError(
            "TRUST_PROXY must be set to '1' for the production web server. Without it, every "
            "visitor appears as Azure ingress's IP and one client can rate-limit everyone."
        )


require_trusted_proxy()
app = create_app()

if __name__ == "__main__":
    debug = app.config["DEBUG"]
    # The debugger lets anyone who can reach the port run code, so debug mode
    # only listens on this machine.
    host = "127.0.0.1" if debug else "0.0.0.0"
    app.run(host=host, port=5000, debug=debug)
