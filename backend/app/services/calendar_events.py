"""Database-backed calendar queries and response formatting."""

import time
from datetime import datetime, timedelta
from datetime import time as day_time
from urllib.parse import quote, urlsplit

from flask import current_app, has_app_context
from sqlalchemy import and_, or_, select

from app.college_config import get_college_config
from app.extensions import db
from app.models import ArchivedEvent, Club, College, Event, EventCohost
from app.services.event_archive import campus_now
from app.services.event_matching import EventFacts, collect_groups, merge_views

RANGES = {"1w": 7, "2w": 14, "1m": 30, "semester": 120, "all": None}
ARCHIVE_DAYS = 120
RECENT_DAYS = 7

# (range_key, club_id, include_past, include_recent) -> (monotonic time, formatted events)
_EVENTS_CACHE = {}
EVENTS_CACHE_MAX_KEYS = 256


def safe_link(url):
    # Every link we send ends up in an <a href>. Rows saved before links were checked
    # could hold anything, so only pass http(s) URLs through.
    if not url:
        return None
    return url if urlsplit(url.strip()).scheme in ("http", "https") else None


def _format_event(event, club):
    # Post IDs survive moving an event from the live table to the archive.
    event_id = f"post:{event.post_id}" if event.post_id else f"{event.__tablename__}:{event.id}"
    # Saved events point at the upcoming `events` row. Archived rows have their own ids.
    save_id = event.id if event.__tablename__ == "events" else None
    status = event.status or "active"
    return {
        "id": save_id,
        "event_id": event_id,
        "club_id": str(club.id),
        "club_name": club.name,
        "club_link": f"https://www.instagram.com/{quote(club.instagram_handle, safe='')}/",
        "club_pfp": safe_link(club.profile_pic_url),
        "event_name": event.title,
        "event_link": safe_link(event.google_form_url),
        # a cancelled event isn't handing out anything
        "free_food": bool(event.is_free_food) and status != "cancelled",
        "status": status,
        # archived rows only keep the status, the note was about an upcoming event
        "status_note": getattr(event, "status_note", None),
        "date": event.start_time.date().isoformat(),
        "start_time": event.start_time.strftime("%H:%M"),
        "end_time": event.end_time.strftime("%H:%M") if event.end_time else None,
        "start_datetime": event.start_time.isoformat(),
        "location": event.location,
        "post_link": safe_link(event.source_url),
    }


def _host(club):
    return {
        "club_id": str(club.id),
        "club_name": club.name,
        "club_link": f"https://www.instagram.com/{quote(club.instagram_handle, safe='')}/",
        "club_pfp": safe_link(club.profile_pic_url),
    }


def group_rows(rows):
    """(event, club) rows in, [(card, live event ids)] out, soonest first.

    Posts with the same group_key become one card listing every host and post (see event_matching.py).
    """
    # oldest live row first, so it's the one the card is built from
    rows = sorted(rows, key=lambda row: (row[0].__tablename__ != "events", row[0].id))
    by_key, facts = {}, []
    for event, club in rows:
        key = event.post_id if event.post_id and event.post_id not in by_key else f"{event.__tablename__}:{event.id}"
        fact = EventFacts(
            key=key,
            club_id=club.id,
            title=event.title,
            start_time=event.start_time,
            end_time=event.end_time,
            location=event.location,
            group=event.group_key,
        )
        by_key[fact.key] = (event, club)
        facts.append(fact)

    post_ids = [event.post_id for event, _club in rows if event.post_id]
    cohosts = {}
    if post_ids:
        found = (
            db.session.query(EventCohost.post_id, Club)
            .join(Club, Club.id == EventCohost.club_id)
            .filter(EventCohost.post_id.in_(post_ids), Club.is_active.is_(True))
            .order_by(Club.id)
        )
        for post_id, club in found:
            cohosts.setdefault(post_id, []).append(_host(club))

    cards = []
    for group in collect_groups(facts):
        members = [by_key[fact.key] for fact in group]
        views = [_format_event(event, club) for event, club in members]
        extra = [host for event, _club in members for host in cohosts.get(event.post_id, [])]
        card = merge_views(views, extra)
        live_ids = [event.id for event, _club in members if event.__tablename__ == "events"]
        cards.append(((card["start_datetime"], views[0]["id"] or 0, card["event_id"]), card, live_ids))
    cards.sort(key=lambda item: item[0])
    return [(card, ids) for _order, card, ids in cards]


def saved_cards(event_ids):
    """Maps each saved event id that's part of a combined card to (card, every live event id on it)."""
    keys = {
        key for (key,) in db.session.query(Event.group_key).filter(Event.id.in_(event_ids), Event.group_key.isnot(None))
    }
    if not keys:
        return {}
    rows = (
        Event.query.join(Club, Event.club_id == Club.id)
        .filter(Event.group_key.in_(keys), Club.is_active.is_(True))
        .with_entities(Event, Club)
        .all()
    )
    return {event_id: (card, ids) for card, ids in group_rows(rows) for event_id in ids}


def _cache_seconds():
    if not has_app_context():
        return 0
    return current_app.config.get("EVENTS_CACHE_SECONDS", 0)


def get_calendar_events(range_key="all", club_id=None, include_past=False, now=None, include_recent=False):
    """Return dated events in campus time, optionally including recent or archived events.

    Results are reused for EVENTS_CACHE_SECONDS. Every visitor gets the same list (the
    signed-out limit is applied afterwards in routes.py), so caching it leaks nothing between
    users. The cache is per worker process and bounded, so odd club_ids can't grow it forever.
    """
    ttl = _cache_seconds()
    if now is not None or ttl <= 0:
        return _query_calendar_events(range_key, club_id, include_past, now, include_recent)

    key = (range_key, club_id, include_past, include_recent)
    hit = _EVENTS_CACHE.get(key)
    current = time.monotonic()
    if hit is not None and current - hit[0] < ttl:
        return list(hit[1])

    events = _query_calendar_events(range_key, club_id, include_past, now, include_recent)
    if len(_EVENTS_CACHE) >= EVENTS_CACHE_MAX_KEYS:
        _EVENTS_CACHE.clear()
    _EVENTS_CACHE[key] = (current, events)
    return list(events)


def _query_calendar_events(range_key, club_id, include_past, now, include_recent):
    local_now = campus_now(now)
    today = local_now.date()
    start_of_today = datetime.combine(today, day_time.min)
    # Only this deployment's college. Without it a second college's events would show up here,
    # and filtering on college_id lets Postgres use ix_events_college_start.
    college_id = (
        select(College.id)
        .where(College.key == get_college_config()["college_key"])
        .scalar_subquery()
    )

    # A collab post is saved under whichever club we scanned first. If that club is at another college but one of
    # ours is on the post, show it here too.
    cohosted = (
        select(EventCohost.post_id)
        .join(Club, Club.id == EventCohost.club_id)
        .where(Club.college_id == college_id, Club.is_active.is_(True))
        # the outer query joins clubs too, without this the subquery reuses that row
        .correlate(None)
    )

    def query_events(model):
        query = model.query.join(Club, model.club_id == Club.id).filter(
            or_(model.college_id == college_id, model.post_id.in_(cohosted)),
            model.start_time.isnot(None),
            Club.is_active.is_(True),
        )
        if include_past:
            query = query.filter(model.start_time >= start_of_today - timedelta(days=ARCHIVE_DAYS))
        elif include_recent and model is ArchivedEvent:
            query = query.filter(model.start_time >= start_of_today - timedelta(days=RECENT_DAYS))
        else:
            visible = or_(
                model.end_time > local_now,
                and_(model.end_time.is_(None), model.start_time >= start_of_today),
            )
            if include_recent:
                visible = or_(visible, model.start_time >= start_of_today - timedelta(days=RECENT_DAYS))
            query = query.filter(visible)
        if not include_past:
            days = RANGES[range_key]
            if days is not None:
                query = query.filter(model.start_time < start_of_today + timedelta(days=days + 1))
        return query.with_entities(model, Club).all()

    models = [Event, ArchivedEvent] if include_past or include_recent else [Event]
    rows = [row for model in models for row in query_events(model)]

    cards = [card for card, _ids in group_rows(rows)]
    # filter after grouping so clubs also get the events they co-host
    if club_id is not None:
        cards = [c for c in cards if any(h["club_id"] == str(club_id) for h in c.get("hosts", [c]))]
    return cards
