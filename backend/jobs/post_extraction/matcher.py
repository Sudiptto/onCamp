"""Asks the AI which upcoming events are the same and saves the answers.

Runs after the post scan. Only writes to event_matches, never touches events, so it's safe to rerun. Each pair is asked
once (again if the details change) and failed calls get retried next run.
"""

import logging
from datetime import datetime, time
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models import Club, Event, EventCohost, EventMatch
from app.services.event_archive import campus_now
from app.services.event_groups import facts_for
from app.services.event_matching import EventFacts, fingerprint, pair, pairs_to_ask
from jobs.post_extraction.ai import ExtractionError, judge_pair_with_deepseek

logger = logging.getLogger(__name__)
MAX_CALLS_PER_RUN = 20
# this many failures in a row and we stop for this run, the AI is probably down
MAX_FAILURES_IN_A_ROW = 3


def upcoming_by_day(now: datetime | None = None) -> list[tuple[list[EventFacts], dict]]:
    """Upcoming events by college and date, soonest first, as (events, {post id: host club names})."""
    today = datetime.combine(campus_now(now).date(), time.min)
    rows = (
        Event.query.join(Club, Event.club_id == Club.id)
        .filter(Event.start_time >= today, Event.post_id.isnot(None), Club.is_active.is_(True))
        .order_by(Event.start_time, Event.id)
        .with_entities(Event, Club)
        .all()
    )
    names: dict[str, list[str]] = {event.post_id: [club.name] for event, club in rows}
    cohosts = (
        db.session.query(EventCohost.post_id, Club.name)
        .join(Club, Club.id == EventCohost.club_id)
        .filter(EventCohost.post_id.in_(list(names)))
        .order_by(Club.id)
    )
    for post_id, name in cohosts:
        names[post_id].append(name)

    days: dict[tuple, list[EventFacts]] = {}
    for event, club in rows:
        days.setdefault((event.start_time.date(), event.college_id), []).append(facts_for(event, club))
    return [(days[key], names) for key in sorted(days)]


def load_answers(events: list[EventFacts]) -> tuple[set, set]:
    """Returns (pairs marked same, pairs with a current answer)."""
    by_key = {event.key: event for event in events}
    approved, answered = set(), set()
    rows = EventMatch.query.filter(
        EventMatch.post_id_a.in_(list(by_key)), EventMatch.post_id_b.in_(list(by_key))
    )
    for row in rows:
        key = pair(row.post_id_a, row.post_id_b)
        if row.same_event:
            approved.add(key)
        current = fingerprint(by_key[key[0]], by_key[key[1]])
        if row.is_manual or row.fingerprint == current:
            answered.add(key)
    return approved, answered


def save_answer(first: str, second: str, same: bool, reason: str, mark: str | None, manual: bool = False) -> None:
    a, b = pair(first, second)
    row = db.session.get(EventMatch, (a, b))
    if row is None:
        row = EventMatch(post_id_a=a, post_id_b=b)
        db.session.add(row)
    row.same_event, row.reason, row.fingerprint, row.is_manual = same, reason[:500], mark, manual
    row.decided_at = db.func.now()
    db.session.commit()


def _describe(event: EventFacts, names: dict) -> dict[str, Any]:
    return {
        "clubs": names.get(event.key, [event.club_name]),
        "title": event.title,
        "start_time": event.start_time.isoformat(),
        "end_time": event.end_time.isoformat() if event.end_time else None,
        "location": event.location,
        "description": event.description,
    }


def match_events(judge: Any = None, now: datetime | None = None, max_calls: int = MAX_CALLS_PER_RUN) -> dict[str, int]:
    """Asks about new pairs, soonest events first, up to `max_calls` AI calls."""
    judge = judge or judge_pair_with_deepseek
    counts = {"asked": 0, "same": 0, "failed": 0, "waiting": 0}
    failures_in_a_row = 0
    for events, names in upcoming_by_day(now):
        failed_here: set = set()
        while True:
            approved, answered = load_answers(events)
            todo = [
                (first, second) for first, second in pairs_to_ask(events, approved, answered)
                if pair(first.key, second.key) not in failed_here
            ]
            if not todo:
                break
            if counts["asked"] >= max_calls or failures_in_a_row >= MAX_FAILURES_IN_A_ROW:
                counts["waiting"] += len(todo)
                break
            # one at a time since a "yes" can add new pairs to ask
            first, second = todo[0]
            counts["asked"] += 1
            try:
                same, reason = judge(_describe(first, names), _describe(second, names))
            except ExtractionError as exc:
                # nothing saved, so they stay separate and get asked again later
                counts["failed"] += 1
                failures_in_a_row += 1
                failed_here.add(pair(first.key, second.key))
                logger.warning("Event match failed for %s and %s: %s", first.key, second.key, exc)
                continue
            failures_in_a_row = 0
            counts["same"] += bool(same)
            save_answer(first.key, second.key, same is True, reason, fingerprint(first, second))
            logger.info(
                "Event match %s: %r and %r (%s)",
                "yes" if same else "no", first.title, second.title, reason,
            )
    return counts


def match_events_safely(**kwargs: Any) -> dict[str, int]:
    """match_events for the scheduled jobs, errors here shouldn't fail a scan."""
    try:
        return match_events(**kwargs)
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception(
            "Event matching skipped. If the tables are missing, run "
            "`python link_events.py --create-tables`."
        )
    except Exception:
        db.session.rollback()
        logger.exception("Event matching skipped.")
    return {"asked": 0, "same": 0, "failed": 0, "waiting": 0}
