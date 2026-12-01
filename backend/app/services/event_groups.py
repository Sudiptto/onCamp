"""Turns event rows into the cards the website shows.

If we can't read the match tables (not created yet, no permission), every event just shows on its own.
"""

import logging
from dataclasses import replace
from urllib.parse import quote

from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models import Club, EventCohost, EventMatch
from app.services.event_matching import EventFacts, group_events, merge_views, pair

logger = logging.getLogger(__name__)


def facts_for(event, club) -> EventFacts:
    return EventFacts(
        # scanned events always have a post id, rows without one never match anything
        key=event.post_id or f"{event.__tablename__}:{event.id}",
        club_id=club.id,
        title=event.title,
        start_time=event.start_time,
        end_time=event.end_time,
        location=event.location,
        description=event.description,
        club_name=club.name,
        club_handle=club.instagram_handle,
    )


def host_view(club, safe_link) -> dict:
    return {
        "club_id": str(club.id),
        "club_name": club.name,
        "club_link": f"https://www.instagram.com/{quote(club.instagram_handle, safe='')}/",
        "club_pfp": safe_link(club.profile_pic_url),
    }


def _load_matches(keys):
    approved, answered = set(), set()
    try:
        rows = db.session.query(
            EventMatch.post_id_a, EventMatch.post_id_b, EventMatch.same_event
        ).filter(EventMatch.post_id_a.in_(keys), EventMatch.post_id_b.in_(keys))
        for first, second, same in rows:
            answered.add(pair(first, second))
            if same:
                approved.add(pair(first, second))
    except SQLAlchemyError:
        db.session.rollback()
        logger.warning("Event matches unavailable; showing events ungrouped.", exc_info=True)
        return set(), set()
    return approved, answered


def _load_cohosts(keys, safe_link):
    cohosts: dict[str, list[dict]] = {}
    try:
        rows = (
            db.session.query(EventCohost.post_id, Club)
            .join(Club, Club.id == EventCohost.club_id)
            .filter(EventCohost.post_id.in_(keys), Club.is_active.is_(True))
            .order_by(Club.id)
        )
        for post_id, club in rows:
            cohosts.setdefault(post_id, []).append(host_view(club, safe_link))
    except SQLAlchemyError:
        db.session.rollback()
        logger.warning("Co-host list unavailable.", exc_info=True)
        return {}
    return cohosts


def group_rows(rows) -> list[tuple[dict, list[int]]]:
    """(event, club) rows in, [(card, live event ids)] out, soonest first."""
    # imported here since calendar_events imports this file
    from app.services.calendar_events import _format_event, safe_link

    # copy what we need out of the rows first, a failed lookup below rolls back the session
    items = {}
    for event, club in rows:
        facts = facts_for(event, club)
        if facts.key in items:
            # same post in live and archived, keep both
            facts = replace(facts, key=f"{event.__tablename__}:{event.id}")
        items[facts.key] = (facts, _format_event(event, club))
    if not items:
        return []

    keys = list(items)
    approved, answered = _load_matches(keys)
    cohosts = _load_cohosts(keys, safe_link)

    cards = []
    for group in group_events([facts for facts, _ in items.values()], approved, answered):
        # oldest live event goes on the card
        group.sort(key=lambda f: (items[f.key][1]["id"] is None, items[f.key][1]["id"] or 0, f.key))
        views = [items[f.key][1] for f in group]
        extra = [host for f in group for host in cohosts.get(f.key, [])]
        card = merge_views(views, extra)
        order = (card["start_datetime"], views[0]["id"] or 0, views[0]["event_id"])
        cards.append((order, card, [v["id"] for v in views if v["id"] is not None]))
    cards.sort(key=lambda item: item[0])
    return [(card, ids) for _, card, ids in cards]
