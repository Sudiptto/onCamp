import os
import time
from datetime import datetime, timedelta, timezone

from flask import current_app, jsonify
from sqlalchemy import String, cast, distinct, func, literal

from app.api import api_bp
from app.api.clubs import hunter_clubs
from app.extensions import db
from app.models import Event, User
from app.services.event_archive import campus_now

# How long to reuse the numbers so page views don't hit the database every time.
CACHE_SECONDS = 600
_cache = {"at": 0.0, "data": None}

# "Signed in recently": use the shortest window that reaches RECENT_TARGET people, so a quiet week doesn't
# make the number look tiny. If even the longest window is under the target, show the longest one. Never
# longer than a month, so "recently" stays true.
RECENT_WINDOWS_DAYS = (7, 14, 30)
RECENT_TARGET = 50

# What we send if the database fails and there is nothing cached yet.
EMPTY = {"users_milestone": None, "users_recently": None, "clubs": 0, "upcoming_events": 0}


def user_milestone(count):
    # Keep the first two digits and zero the rest, so the number is never more than
    # about 9% below the real one (249 -> 240, 1,234 -> 1,200, 12,300 -> 12,000).
    # Under 100 we return None so the page shows nothing instead of a small number.
    if count < 100:
        return None
    step = 10 ** (len(str(count)) - 2)
    return (count // step) * step


def recent_milestone(count):
    # Same idea for "signed in recently", which is smaller, so the floor is 10: 47 -> 40, 120 -> 120.
    if count < 10:
        return None
    if count < 100:
        return count // 10 * 10
    return user_milestone(count)


def _excluded_emails():
    # Team and test accounts we don't want in the public number.
    raw = current_app.config.get("STATS_EXCLUDED_EMAILS")
    if raw is None:
        raw = os.getenv("STATS_EXCLUDED_EMAILS", "")
    return {email.strip().lower() for email in raw.split(",") if email.strip()}


def _unique_people(since=None):
    # One per email address (ignoring case), so a recreated account or a repeated
    # row can't count twice. Rows that never finished a sign-in don't count. With `since`,
    # only people whose latest sign-in is at or after that time.
    query = db.session.query(func.count(func.distinct(func.lower(User.email)))).filter(
        User.last_login_at.isnot(None)
    )
    if since is not None:
        query = query.filter(User.last_login_at >= since)
    excluded = _excluded_emails()
    if excluded:
        query = query.filter(~func.lower(User.email).in_(excluded))
    return query.scalar() or 0


def _recent_people(now=None):
    # Count people whose latest sign-in is inside the shortest window that reaches RECENT_TARGET.
    now = now or datetime.now(timezone.utc)
    count = 0
    for days in RECENT_WINDOWS_DAYS:
        count = _unique_people(since=now - timedelta(days=days))
        if count >= RECENT_TARGET:
            break
    return count


def _build_stats():
    # Event times are saved on the campus clock (New York) with no timezone, so compare
    # against campus time, not the server's. Finished events can sit in the table until the
    # next scan archives them, so filter them out here. Posts grouped as one event (co-hosts)
    # count once, and an event with no group counts as itself.
    one_per_event = func.coalesce(Event.group_key, literal("event:") + cast(Event.id, String))
    upcoming = (
        db.session.query(func.count(distinct(one_per_event)))
        .filter(Event.start_time >= campus_now(), Event.status != "cancelled")
        .scalar()
    )
    return {
        # Only a rounded milestone. Never the real count, never any user info.
        "users_milestone": user_milestone(_unique_people()),
        # Recent sign-ins (shown as "recently"; window grows from 7 up to 30 days until it reaches the target).
        # Sign-ins only, we don't track page views.
        "users_recently": recent_milestone(_recent_people()),
        "clubs": hunter_clubs().count(),
        "upcoming_events": upcoming,
    }


@api_bp.get("/stats")
def get_stats():
    # No query parameters are read, so nobody can change the result with the URL.
    now = time.monotonic()
    if _cache["data"] is None or now - _cache["at"] > CACHE_SECONDS:
        try:
            _cache["data"] = _build_stats()
            _cache["at"] = now
        except Exception:
            db.session.rollback()
            current_app.logger.exception("stats query failed")
            # Keep showing the last good numbers, or nothing if we have none.
            data = _cache["data"] or EMPTY
            response = jsonify(data)
            response.headers["Cache-Control"] = "no-store"
            return response
    response = jsonify(_cache["data"])
    response.headers["Cache-Control"] = "public, max-age=300"
    return response
