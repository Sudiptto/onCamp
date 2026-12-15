"""Rules for spotting a cancelled, moved or edited event from a club's posts.

How it works, once per new post:
1. The extraction call also says if the post cancels or moves an event (`change`, see prompt.md).
2. A word list checks the caption too. To cancel, the AI and the words both have to say so. One of them alone only
   puts a "check the post" notice on the event.
3. `pick_targets` finds which of the club's upcoming events the post is about, by title.
4. `plan_change` turns that into a status. A wrong "cancelled" hides a real event and a wrong notice is just a
   notice, so anything unclear gets the notice.

No database or network in here, so it's easy to test.
"""

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from app.services.event_dedupe import normalize_title, titles_match
from app.services.event_matching import compare_places

ACTIVE = "active"
NEEDS_CONFIRMATION = "needs_confirmation"
CHANGED = "changed"
CANCELLED = "cancelled"

# what the extraction call can say a post does to an event
AI_CHANGES = ("cancelled", "rescheduled", "location_changed")
# scans in a row the event's post has to be missing from the club's page before we say anything
MISSED_LIMIT = 2

NOTES = {
    CANCELLED: "The club posted that this event is cancelled.",
    CHANGED: "The club posted a change. Check their post to be sure.",
    NEEDS_CONFIRMATION: "The club may have changed or cancelled this. Check their post.",
}


def change_mode() -> str:
    """off = do nothing, shadow = log what we would do, live = change events. Shadow until the numbers look right."""
    mode = os.getenv("EVENT_CHANGE_MODE", "shadow").strip().lower()
    return mode if mode in {"off", "shadow", "live"} else "shadow"


# words

_CANCEL = re.compile(
    r"\b(?:cancel+ed|cancell?ation|called off|no longer (?:happening|taking place|going ahead)"
    r"|will not (?:be )?(?:happen|take place))\b",
    re.IGNORECASE,
)
_MOVED = re.compile(
    r"\b(?:postponed|rescheduled|moved to|moving to|relocated|location (?:has )?changed"
    r"|new (?:location|venue|room|time|date)|changed to)\b",
    re.IGNORECASE,
)
# "not cancelled" says the opposite, so it's taken out before looking for the words
_NOT = re.compile(
    r"\b(?:not|never|isn'?t|wasn'?t|hasn'?t been|has not been|won'?t be|will not be|is not|was not)\s+"
    r"(?:been\s+|be\s+)?(?:cancel+ed|postponed|rescheduled|moved)\b",
    re.IGNORECASE,
)


def change_words(caption: str | None) -> str | None:
    """"cancelled" or "moved" if the caption says so in words, None if it doesn't."""
    # Instagram captions use curly apostrophes, so "isn't" has to be straightened first
    text = _NOT.sub(" ", (caption or "").replace("\u2019", "'"))
    if _CANCEL.search(text):
        return "cancelled"
    if _MOVED.search(text):
        return "moved"
    return None


def caption_fingerprint(caption: str | None) -> str:
    # hashtags and spacing get edited all the time and don't change the event, so they don't count
    text = re.sub(r"#\w+", " ", (caption or "").lower())
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


# which event

# the time we add to a title when a club has two sessions with the same name in one day
_TIME_SUFFIX = re.compile(r" \(\d{1,2}(?::\d\d)? [AP]M\)$")


def pick_targets(events: list[Any], title: str | None, caption: str, day: date | None = None) -> list[Any]:
    """The events this post could be about, matched by name.

    Either the title the AI pulled out matches, or the event's own title shows up in the caption. `day` narrows it
    for cancellations, which name the original date. A reschedule names the new one, so it doesn't get a day.
    """
    text = f" {normalize_title(caption)} "
    found = []
    for event in events:
        name = _TIME_SUFFIX.sub("", event.title or "")
        short = normalize_title(name)
        if not short:
            continue
        if (title and titles_match(name, title)) or (len(short) >= 4 and f" {short} " in text):
            found.append(event)
    if day is not None:
        found = [event for event in found if event.start_time is not None and event.start_time.date() == day]
    return found


# what to do about it


@dataclass
class ChangePlan:
    status: str
    targets: list[Any]
    start_time: datetime | None = None
    end_time: datetime | None = None
    location: str | None = None
    note: str | None = None


def _usable_start(event: Any, start: datetime | None) -> datetime | None:
    # a date-only read means midnight, which can't overrule a time we already know
    if start and event.start_time and start.time() == time.min and start.date() == event.start_time.date():
        return None
    return start


def plan_change(
    club_id: int,
    ai_change: str,
    words: str | None,
    targets: list[Any],
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    location: str | None = None,
) -> ChangePlan | None:
    """None means nothing to do. Otherwise the status the targets should get."""
    ai_change = ai_change if ai_change in AI_CHANGES else "none"
    if not targets or (ai_change == "none" and words is None):
        return None
    if len(targets) == 1:
        start_time = _usable_start(targets[0], start_time)

    # A grouped or co-hosted event is one card for several clubs, so one club's post isn't enough to cancel it.
    shared = any(event.club_id != club_id or event.group_key for event in targets)
    if len(targets) == 1 and not shared:
        if ai_change == "cancelled" and words == "cancelled":
            return ChangePlan(CANCELLED, targets)
        moved = (ai_change == "rescheduled" and start_time) or (ai_change == "location_changed" and location)
        if words == "moved" and moved:
            return ChangePlan(CHANGED, targets, start_time, end_time, location)
    return ChangePlan(NEEDS_CONFIRMATION, targets)


def edit_changes(event: Any, details: dict[str, Any]) -> dict[str, Any]:
    """What an edited caption says differently from what we stored.

    Blanks never count, a caption that drops the room isn't a move. The room could have come from the flyer.
    """
    found = {}
    start = details.get("start_time")
    if start and event.start_time and start != event.start_time:
        # a date-only caption reads as midnight, so it can't overrule a time we already know
        date_only_same_day = start.time() == time.min and start.date() == event.start_time.date()
        if not date_only_same_day:
            found["start_time"] = start
    location = details.get("location")
    if location and event.location and compare_places(event.location, location) == "conflict":
        found["location"] = location
    return found


# writing it down


def _stamp(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _move(event: Any, plan: ChangePlan) -> None:
    # keep what it said before, so a wrong update can be put back by hand
    event.previous_values = json.dumps({
        "start_time": _stamp(event.start_time),
        "end_time": _stamp(event.end_time),
        "location": event.location,
    })
    if plan.start_time:
        length = event.end_time - event.start_time if event.end_time and event.start_time else None
        event.start_time = plan.start_time
        event.end_time = plan.end_time or (plan.start_time + length if length else None)
    if plan.location:
        event.location = plan.location[:255]


def apply_plan(plan: ChangePlan, post_url: str = "") -> int:
    """Writes the plan onto each event it covers. Returns how many events it touched."""
    touched = 0
    for event in plan.targets:
        # a cancelled event only comes back through an explicit reschedule, not through a vaguer post
        reschedule = plan.status == CHANGED and plan.start_time is not None
        if event.status == CANCELLED and plan.status != CANCELLED and not reschedule:
            continue
        if plan.status == CHANGED:
            _move(event, plan)
        note = plan.note or NOTES[plan.status]
        event.status = plan.status
        event.status_note = f"{note} {post_url}".strip()
        touched += 1
    return touched


def clear_flag(event: Any) -> bool:
    """A reminder from the club means it's still on, so a notice that was only a question goes away."""
    if event.status != NEEDS_CONFIRMATION:
        return False
    event.status = ACTIVE
    event.status_note = None
    return True


def reinstate(event: Any, ai_change: str | None, caption: str | None) -> bool:
    """A new announcement after a cancellation. It only turns the cancellation into a question, because a
    wrongly un-cancelled event is as misleading as a wrongly cancelled one."""
    if event.status != CANCELLED or (ai_change or "none") != "none" or change_words(caption) is not None:
        return False
    event.status = NEEDS_CONFIRMATION
    event.status_note = "The club posted again after cancelling this event. Check their post."
    return True


MISSING_NOTE = "The club's post for this event isn't on their page anymore."


def clear_missing_flag(event: Any) -> bool:
    """The post is back on the club's page, so a notice that only said it was missing goes away."""
    if event.status != NEEDS_CONFIRMATION or not (event.status_note or "").startswith(MISSING_NOTE):
        return False
    event.status = ACTIVE
    event.status_note = None
    return True


def missing_plan(event: Any) -> ChangePlan:
    return ChangePlan(
        NEEDS_CONFIRMATION, [event], note="The club's post for this event isn't on their page anymore. Check with them."
    )
