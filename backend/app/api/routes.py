from datetime import timedelta

from flask import current_app, jsonify, request

from app.api import api_bp
from app.api.auth_helpers import current_user, login_required
from app.extensions import limiter
from app.services import DiscoveryService
from app.services.calendar_events import RANGES, get_calendar_events
from app.services.event_archive import campus_now


@api_bp.route("/health", methods=["GET"])
def health_check():
    return jsonify({
        "status": "ok",
        "service": "onCamp",
        "college": "Hunter",
    })


@api_bp.route("/status", methods=["GET"])
def get_status():
    service = DiscoveryService()
    return jsonify({
        "college": "Hunter",
        "seed_account": service.seed_account,
        "pipeline": service.get_seed_context(),
    })


def _events_response(events, range_key):
    # All the events routes go through here so the sign-in limit is in one spot.
    # Logged out people only get the next ANON_EVENT_DAYS days. We send a count of
    # what was hidden so the page can ask them to sign in, but not the events themselves.
    locked = 0
    user = current_user()
    if user is None:
        days = current_app.config.get("ANON_EVENT_DAYS", 7)
        cutoff = (campus_now().date() + timedelta(days=days)).isoformat()
        visible = [event for event in events if event["date"] <= cutoff]
        locked = len(events) - len(visible)
        events = visible

    response = jsonify({
        "range": range_key,
        "count": len(events),
        "events": events,
        "limited": locked > 0,
        "locked_count": locked,
    })
    
    # Cache strategy for /api/events (expensive queries):
    # - Logged-out: public cache for 5 min (all requests see same data)
    # - Logged-in: private cache for 1 min per user (each user gets their own cached copy)
    # This reduces load dramatically. We don't use Vary: Cookie because that prevents
    # intermediate proxy caching; instead, logged-out gets public cache and logged-in gets private.
    if user is None:
        # Public response: shared across all logged-out users
        response.headers["Cache-Control"] = "public, max-age=300"  # 5 minutes
        response.headers["Vary"] = "Accept-Encoding"
    else:
        # Private response: per-user cache (varies by session)
        response.headers["Cache-Control"] = "private, max-age=60"  # 1 minute
        response.headers["Vary"] = "Cookie, Accept-Encoding"
    
    return response


@api_bp.route("/events", methods=["GET"])
@limiter.limit("30 per minute")  # Expensive DB query: joins, filters, formats all events
def get_all_upcoming_events():
    return _events_response(get_calendar_events(), "all")


def _club_id():
    value = request.args.get("club_id")
    if value is None or value == "":
        return None
    if not value.isascii() or not value.isdecimal() or len(value) > 10:
        raise ValueError("club_id must be a valid positive integer")
    if not 1 <= int(value) <= 2147483647:
        raise ValueError("club_id must be a valid positive integer")
    return int(value)


@api_bp.route("/events/filter", methods=["GET"])
@limiter.limit("30 per minute")  # Expensive DB query
def filter_events():
    range_key = request.args.get("range", "2w")
    if range_key not in RANGES:
        return jsonify({"error": f"range must be one of {list(RANGES)}"}), 400

    try:
        club_id = _club_id()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    events = get_calendar_events(range_key, club_id)
    return _events_response(events, range_key)


@api_bp.route("/events/archive", methods=["GET"])
@login_required
@limiter.limit("30 per minute")  # Expensive DB query
def get_archived_events():
    try:
        club_id = _club_id()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    events = get_calendar_events("all", club_id, include_past=True)
    return _events_response(events, "archive")
