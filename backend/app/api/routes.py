import math
from datetime import timedelta

from flask import current_app, jsonify, request

from app.api import api_bp
from app.api.auth_helpers import current_user, login_required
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


def _anon_preview(events):
    """Pick the teaser a logged out visitor sees. Hidden events never leave the server."""
    config = current_app.config
    today = campus_now().date()
    cutoff = (today + timedelta(days=config.get("ANON_EVENT_DAYS", 7))).isoformat()
    today = today.isoformat()

    # Past events stay visible: they show the app is active and give nothing away.
    # A cancelled event is no teaser, so it's neither shown nor counted as locked.
    upcoming = sorted(
        (e for e in events if e["date"] >= today and e.get("status") != "cancelled"),
        key=lambda e: (e["date"], e["start_time"]),
    )
    # Regular events and free food each have their own limit, so the food cap can't hand its
    # unused slots to regular events: about a quarter of regular events show, at most 2 with food.
    regular_total = sum(not e["free_food"] for e in upcoming)
    limits = {
        False: max(config.get("ANON_MIN_VISIBLE", 3), math.ceil(regular_total * config.get("ANON_VISIBLE_SHARE", 0.25))),
        True: config.get("ANON_FREE_FOOD_LIMIT", 2),
    }
    busy_today = sum(e["date"] == today for e in upcoming) >= config.get("ANON_BUSY_DAY", 3)

    shown, used = set(), {False: 0, True: 0}
    for event in upcoming:
        if event["date"] > cutoff or (busy_today and event["date"] > today):
            break
        kind = bool(event["free_food"])
        if used[kind] < limits[kind]:
            used[kind] += 1
            shown.add(event["event_id"])

    visible = [e for e in events if e["date"] < today or e["event_id"] in shown]
    locked = [e for e in upcoming if e["event_id"] not in shown]
    locked_dates = {}
    for event in locked:
        locked_dates[event["date"]] = locked_dates.get(event["date"], 0) + 1
    return visible, {
        "locked_count": len(locked),
        "locked_free_food": sum(e["free_food"] for e in locked),
        "locked_dates": locked_dates,
        # Just enough to draw blurred placeholder cards. Names, clubs and places stay on the server.
        "locked_events": [
            {"date": e["date"], "start_time": e["start_time"], "free_food": e["free_food"]} for e in locked
        ],
    }


def _events_response(events, range_key):
    # All the events routes go through here so the sign-in limit is in one spot. We send counts
    # of what was hidden (per day too) so the page can ask them to sign in, not the events.
    locked = {"locked_count": 0, "locked_free_food": 0, "locked_dates": {}, "locked_events": []}
    if current_user() is None:
        events, locked = _anon_preview(events)

    response = jsonify({
        "range": range_key,
        "count": len(events),
        "events": events,
        "limited": locked["locked_count"] > 0,
        **locked,
    })
    # The same URL has different responses for signed-in and anonymous visitors.
    response.headers["Vary"] = "Cookie"
    response.headers["Cache-Control"] = "private, no-store"
    return response


@api_bp.route("/events", methods=["GET"])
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
def filter_events():
    range_key = request.args.get("range", "2w")
    if range_key not in RANGES:
        return jsonify({"error": f"range must be one of {list(RANGES)}"}), 400

    include_recent = request.args.get("include_recent", "0")
    if include_recent not in ("0", "1"):
        return jsonify({"error": "include_recent must be 0 or 1"}), 400

    try:
        club_id = _club_id()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    events = get_calendar_events(range_key, club_id, include_recent=include_recent == "1")
    return _events_response(events, range_key)


@api_bp.route("/events/archive", methods=["GET"])
@login_required
def get_archived_events():
    try:
        club_id = _club_id()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    events = get_calendar_events("all", club_id, include_past=True)
    return _events_response(events, "archive")
