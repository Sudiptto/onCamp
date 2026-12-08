"""Turns a club's recent Instagram posts into upcoming events.

How the schedule fits together (this is the hard part of the cron job):

1. activity_check decides which clubs are "active" (posted in the last 90 days).
2. Active clubs get their posts scanned every ACTIVE_CHECK_INTERVAL_DAYS (3) days.
   find_clubs_due_for_post_scan() picks them using ClubPostCheckpoint.checked_at.
3. Posts are NOT stored. Every post is sent to the AI at most once, and only the ones
   that announce a future event become rows in `events`. To avoid re-scanning the same
   post, each club has a checkpoint holding the newest post id and date we processed;
   select_new_posts() drops anything at or before it.
4. Events whose date has already passed when the job runs are never added, and
   archive_past_events() moves finished events to `archived_events`.
5. A reminder post for an event we already have (same club, same day, same or close title)
   is skipped, and anything it adds (like the room) is copied onto the original. If the
   title check finds nothing, DeepSeek decides (duplicate_prompt.md). If it fails, the post
   is kept as a new event.
   A clearly different start time or room also keeps it, whatever the AI says.
6. If the caption leaves out the date, time, place, or doesn't look like an event at all,
   and the post has an image, a cheap vision model reads the flyer (flyer.py) and fills the
   gaps. QR codes on the flyer are decoded locally. If vision fails the caption result is
   used, so a flaky vision provider never stalls a club's scan.
7. Other clubs posting the same event (co-hosts) are checked in that same AI call, after cheap rules in
   event_matching.py narrow the day's events down to a few. A match saves the new event with a shared group_key, so
   the site shows one card. A collab post has one post id on both accounts, so we just record the second club as a
   co-host.
"""

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app.extensions import db
from app.models import ArchivedEvent, Club, ClubActivity, ClubPostCheckpoint, College, Event, EventCohost
from app.services.event_archive import campus_now, event_has_passed
from app.services.event_dedupe import fill_missing_fields, titles_match
from app.services.event_matching import EventFacts, conflict, partners, times_conflict
from jobs.activity_check.buckets import ACTIVE_CHECK_INTERVAL_DAYS
from jobs.post_extraction.ai import (
    ExtractionError,
    extract_with_deepseek,
    find_google_form_url,
    judge_same_event_with_deepseek,
)
from jobs.post_extraction.flyer import flyer_mismatches, merge_flyer_details, needs_flyer_read, read_post_flyer
from jobs.post_extraction.posts import extract_recent_posts

logger = logging.getLogger(__name__)


def _naive_utc(value: datetime | str) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def find_clubs_due_for_post_scan(
    college_key: str, now: datetime | None = None, limit: int | None = None
) -> list[Club]:
    """Active clubs whose posts have never been scanned, or were last scanned 2+ days ago."""
    now = _naive_utc(now or datetime.now(timezone.utc))
    college = College.query.filter_by(key=college_key).first()
    if college is None:
        raise ValueError(f"No College row for key={college_key!r}.")

    query = (
        Club.query
        .join(ClubActivity, ClubActivity.club_id == Club.id)
        .outerjoin(ClubPostCheckpoint, ClubPostCheckpoint.club_id == Club.id)
        .filter(Club.college_id == college.id)
        .filter(ClubActivity.status == "active")
        .filter(Club.instagram_user_id.isnot(None))
        .filter(
            ClubPostCheckpoint.id.is_(None)
            | (ClubPostCheckpoint.checked_at <= now - timedelta(days=ACTIVE_CHECK_INTERVAL_DAYS))
        )
        .order_by(Club.id)
    )
    return query.limit(limit).all() if limit else query.all()


def select_new_posts(
    posts: list[dict[str, Any]],
    checkpoint_at: datetime | None,
    seen_ids: set[str],
    checkpoint_id: str | None = None,
) -> list[dict[str, Any]]:
    """Return only posts we have not processed yet, oldest first.

    A post is skipped if it already produced an event, or if it is not newer than the
    checkpoint (the newest post processed on a previous run).
    """
    new_posts = []
    for post in posts:
        if post["post_id"] in seen_ids:
            continue
        if checkpoint_at is not None:
            post_at = _naive_utc(post["taken_at"])
            if post_at < checkpoint_at:
                continue
            if post_at == checkpoint_at and (
                checkpoint_id is None or post["post_id"] <= checkpoint_id
            ):
                continue
        new_posts.append(post)
    return sorted(new_posts, key=lambda post: (post["taken_at"], post["post_id"]))


def _save_checkpoint(
    checkpoint: ClubPostCheckpoint | None,
    club_id: int,
    checked_at: datetime,
    post_id: str | None = None,
    post_at: datetime | None = None,
) -> ClubPostCheckpoint:
    if checkpoint is None:
        checkpoint = ClubPostCheckpoint(club_id=club_id)
        db.session.add(checkpoint)
    if post_id is not None:
        checkpoint.last_post_id = post_id
        checkpoint.last_post_at = post_at
    checkpoint.checked_at = checked_at
    return checkpoint


# the time we add to a title when a club has two sessions with the same name in one day
_SESSION_SUFFIX = re.compile(r" \(\d{1,2}(?::\d\d)? [AP]M\)$")


def _facts(source: Any, club: Club) -> EventFacts:
    # works for the extracted dict (a new post) or an Event row
    get = source.get if isinstance(source, dict) else lambda name: getattr(source, name)
    return EventFacts(
        key=get("post_id") or "new",
        club_id=club.id,
        title=_SESSION_SUFFIX.sub("", get("title")),
        start_time=get("start_time"),
        end_time=get("end_time"),
        location=get("location"),
        description=get("description"),
        club_name=club.name,
        club_handle=club.instagram_handle,
        group=get("group_key"),
    )


def _find_match(club: Club, details: dict[str, Any], caption: str, judge: Any, counts: dict[str, int]):
    """Returns (original, partner), at most one of them set.

    original: this club already listed the event, so the post is a reminder.
    partner: another club listed it, so the new event joins that one's group.
    """
    day = (
        Event.on_day(details["start_time"])
        .join(Club, Event.club_id == Club.id)
        .filter(Event.college_id == club.college_id, Club.is_active.is_(True))
        .all()
    )
    new = _facts(details, club)
    mine = [event for event in day if event.club_id == club.id]

    # Title check first since it's free. "Tabling" at 11 and "Tabling" at 4 are two sessions, not a reminder.
    same_name = [event for event in mine if titles_match(_SESSION_SUFFIX.sub("", event.title), new.title)]
    for event in same_name:
        if not times_conflict(_facts(event, club), new):
            return event, None
    if same_name:
        mine = []

    # The funnel: only other clubs' events that could be this one reach the AI, see event_matching.py.
    others = {event.post_id: event for event in day if event.club_id != club.id and event.post_id}
    theirs = [others[f.key] for f in partners(new, [_facts(event, event.club) for event in others.values()])]

    candidates = mine + theirs
    if not candidates:
        return None, None
    counts["ai_checks"] += 1
    try:
        chosen_id = judge({**details, "club": club.name, "caption": caption}, candidates)
    except ExtractionError as exc:
        # If the AI is down, treat the post as new. A leftover duplicate beats a lost event.
        logger.warning("Same event check skipped for %r: %s", details["title"], exc)
        return None, None
    chosen = next((event for event in candidates if event.id == chosen_id), None)
    if chosen is None:
        return None, None
    if chosen.club_id != club.id:
        # already passed every rule in partners(), so the AI's yes is enough
        counts["ai_cohosts"] += 1
        return None, chosen
    reason = conflict(_facts(chosen, club), new)
    # a reworded reminder might drop "Part 2", so only time and place can overrule the AI here
    if reason in ("different start time", "different place"):
        logger.warning("Kept %r as its own event despite the AI match: %s", details["title"], reason)
        return None, None
    counts["ai_duplicates"] += 1
    return chosen, None


def _join_group(event: Event, partner: Event) -> None:
    # the group is named after the first post in it, which survives archiving
    partner.group_key = partner.group_key or partner.post_id
    event.group_key = partner.group_key


def _session_title(club: Club, title: str, start_time: datetime) -> str:
    # the database only allows one title per club per day, so add the time to the second one
    taken = {event.title.lower() for event in Event.same_day_events(club.id, start_time)}
    if title.lower() not in taken:
        return title
    clock = start_time.strftime("%I:%M %p").lstrip("0")
    suffix = f" ({clock})"
    return title[: 255 - len(suffix)] + suffix


def _record_cohosts(club: Club, post_ids: list[str]) -> None:
    """If a post is already saved under another club it's a collab, so add this club as a co-host."""
    shared = {
        post_id
        for model in (Event, ArchivedEvent)
        for (post_id,) in db.session.query(model.post_id).filter(model.post_id.in_(post_ids), model.club_id != club.id)
    }
    for post_id in sorted(shared):
        if db.session.get(EventCohost, (post_id, club.id)) is None:
            db.session.add(EventCohost(post_id=post_id, club_id=club.id))
    db.session.commit()


def _add_missing_time(original: Event, start_time: datetime) -> None:
    # The first post only gave a date (stored as midnight); a later post or flyer has the time.
    if (
        original.start_time is not None
        and original.start_time.time() == datetime.min.time()
        and start_time.time() != datetime.min.time()
        and start_time.date() == original.start_time.date()
    ):
        original.start_time = start_time


def _with_flyer(post, details, club, college, posted_at, read_flyer, counts):
    # Only spend a vision call when the caption left a gap and there's an image to look at.
    if not needs_flyer_read(details, post):
        return details
    try:
        flyer = read_flyer(post, details, club.name, college.name, posted_at)
    except ExtractionError as exc:
        counts["flyer_errors"] += 1
        logger.warning("Flyer read skipped for post %s: %s", post["post_id"], exc)
        return details
    if flyer is None:
        return details
    counts["flyer_reads"] += 1
    if flyer.get("is_flyer"):
        counts["flyers_used"] += 1
    conflicts = flyer_mismatches(details, flyer)
    if conflicts:
        counts["flyer_mismatches"] += 1
        logger.warning("Possible caption/flyer mismatch for post %s: %s", post["post_id"], ", ".join(conflicts))
    return merge_flyer_details(details, flyer)


def process_club_posts(
    club: Club,
    raw_medias: Any,
    count: int,
    extractor: Any = extract_with_deepseek,
    now: datetime | None = None,
    duplicate_judge: Any = None,
    flyer_reader: Any = None,
) -> dict[str, Any]:
    """Run AI extraction on a club's newest `count` unchecked posts and save upcoming events.

    Posts are handled oldest first and the checkpoint moves forward after each one, so if
    the AI fails mid-run the failed post (and anything newer) is retried next time.
    `now` is the moment the cron job launched; events before it are not added.
    """
    now = _naive_utc(now or datetime.now(timezone.utc))
    local_now = campus_now(now)
    college = db.session.get(College, club.college_id)
    recent = extract_recent_posts(raw_medias, count)
    recent_ids = [post["post_id"] for post in recent]
    _record_cohosts(club, recent_ids)

    checkpoint = ClubPostCheckpoint.query.filter_by(club_id=club.id).first()
    seen_ids = {
        post_id
        for model in (Event, ArchivedEvent)
        for (post_id,) in db.session.query(model.post_id).filter(model.post_id.in_(recent_ids))
    }
    new_posts = select_new_posts(
        recent,
        checkpoint.last_post_at if checkpoint else None,
        seen_ids,
        checkpoint.last_post_id if checkpoint else None,
    )

    events: list[Event] = []
    not_events = past_events = undated_events = duplicate_events = 0
    # looked up here, not in the signature, so tests can swap it out
    judge = duplicate_judge or judge_same_event_with_deepseek
    read_flyer = flyer_reader or read_post_flyer
    ai_counts = {"ai_checks": 0, "ai_duplicates": 0, "ai_cohosts": 0}
    flyer_counts = {"flyer_reads": 0, "flyers_used": 0, "flyer_errors": 0, "flyer_mismatches": 0}
    error = None
    for post in new_posts:
        posted_at = _naive_utc(post["taken_at"])
        try:
            details = extractor(post["caption"], posted_at, club.name, college.name)
        except ExtractionError as exc:
            error = f"{post['post_id']}: {exc}"
            break
        details = _with_flyer(post, details, club, college, posted_at, read_flyer, flyer_counts)
        form_url = details.get("google_form_url") or find_google_form_url(post["caption"])

        if not (details["is_event"] and details["title"]):
            not_events += 1
        elif details["start_time"] is None:
            undated_events += 1  # without a date we can't tell if it's upcoming
        elif event_has_passed(details["start_time"], details["end_time"], local_now):
            past_events += 1
        else:
            original, partner = _find_match(club, details, post["caption"], judge, ai_counts)
            if original is not None:
                # Reminder for an event we already have. Skip it but keep any new info, like the room.
                _add_missing_time(original, details["start_time"])
                fill_missing_fields(
                    original,
                    location=details["location"],
                    end_time=details["end_time"],
                    google_form_url=form_url,
                    description=details["description"],
                    is_free_food=details["has_free_food"],
                )
                duplicate_events += 1
            else:
                event = Event(
                    club_id=club.id,
                    college_id=club.college_id,
                    post_id=post["post_id"],
                    title=_session_title(club, details["title"], details["start_time"]),
                    description=details["description"],
                    start_time=details["start_time"],
                    end_time=details["end_time"],
                    location=details["location"],
                    is_free_food=details["has_free_food"],
                    google_form_url=form_url,
                    source_url=post["post_url"],
                )
                if partner is not None:
                    _join_group(event, partner)
                db.session.add(event)
                events.append(event)

        checkpoint = _save_checkpoint(checkpoint, club.id, now, post["post_id"], posted_at)
        db.session.commit()

    if error is None:
        # Record the scan even when nothing was new so the club isn't "due" again right away.
        _save_checkpoint(checkpoint, club.id, now)
        db.session.commit()

    return {
        "fetched": len(recent),
        "already_checked": len(recent) - len(new_posts),
        "processed": len(events) + not_events + past_events + undated_events + duplicate_events,
        "events": events,
        "not_events": not_events,
        "past_events": past_events,
        "undated_events": undated_events,
        "duplicate_events": duplicate_events,
        "ai_duplicate_checks": ai_counts["ai_checks"],
        "ai_duplicates_found": ai_counts["ai_duplicates"],
        "ai_cohosts_found": ai_counts["ai_cohosts"],
        **flyer_counts,
        "error": error,
    }
