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
    CHANGED: "This event has changed. Check the club's post.",  # change_note says what
    NEEDS_CONFIRMATION: "The club may have changed or cancelled this. Check their post.",
}
SHARED_CANCEL_NOTE = "One of the host clubs posted that this event is cancelled. Check their post."
NO_FOOD_NOTE = "Free food: no longer offered."
BACK_ON_NOTE = "The club cancelled this event, then posted that it's back on."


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
    r"|new (?:location|venue|room|time|date)|changed to|pushed (?:back|to)|delayed"
    r"|(?:location|venue|room|time|date) change)\b",
    re.IGNORECASE,
)
_BACK_ON = re.compile(
    r"\b(?:back on(?! campus)|still (?:on|happening)|(?:happening|going ahead) as planned|not cancel+ed)\b", re.IGNORECASE
)
_FOOD = r"(?:free )?(?:food|pizza|snacks?|refreshments?|lunch|dinner|breakfast|boba|drinks)"
# only food that is gone for sure: "before we run out" and "no food allowed" are not that
_FOOD_GONE = re.compile(
    rf"\b(?:(?:ran|(?:are|we're) (?:all )?) ?out of {_FOOD}|no more {_FOOD}|{_FOOD} (?:is|are) (?:all )?gone"
    rf"|(?:no longer|won't|will not) (?:be )?(?:have|having|any|serving|providing|offering) (?:any )?{_FOOD}"
    rf"|won't be {_FOOD})\b",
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


def says_back_on(caption: str | None) -> bool:
    return bool(_BACK_ON.search((caption or "").replace("\u2019", "'")))


def says_food_gone(caption: str | None) -> bool:
    return bool(_FOOD_GONE.search((caption or "").replace("\u2019", "'")))


def caption_fingerprint(caption: str | None) -> str:
    # hashtags and spacing get edited all the time and don't change the event, so they don't count
    text = re.sub(r"#\w+", " ", (caption or "").lower())
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


# which event

# the time we add to a title when a club has two sessions with the same name in one day
_TIME_SUFFIX = re.compile(r" \(\d{1,2}(?::\d\d)? [AP]M\)$")


def pick_targets(events: list[Any], title: str | None, caption: str, day: date | None = None) -> list[Any]:
    """The events this post could be about, matched by name.

    The title the AI pulled out wins. Without a match there, the event's own title in the caption counts, so "Movie
    Night is cancelled, the General Meeting is still on" is only about Movie Night. `day` narrows it for
    cancellations, which name the original date. A reschedule names the new one, so it doesn't get a day.
    """
    text = f" {normalize_title(caption)} "
    by_title, by_caption = [], []
    for event in events:
        name = _TIME_SUFFIX.sub("", event.title or "")
        short = normalize_title(name)
        if not short:
            continue
        if title and titles_match(name, title):
            by_title.append(event)
        elif len(short) >= 4 and f" {short} " in text:
            by_caption.append(event)
    found = by_title or by_caption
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
    food_gone: bool = False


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
    if not one_card(targets):
        return ChangePlan(NEEDS_CONFIRMATION, targets)
    start_time = _usable_start(targets[0], start_time)

    # Any host can move a shared event, the note shows the old and new details. Cancelling hides it, so that takes
    # every host: each club's post cancels its own row and the rest get a question.
    if ai_change == "cancelled" and words == "cancelled":
        if all(event.club_id != club_id for event in targets):
            return ChangePlan(NEEDS_CONFIRMATION, targets, note=SHARED_CANCEL_NOTE)
        return ChangePlan(CANCELLED, targets, note=SHARED_CANCEL_NOTE if len(targets) > 1 else None)
    moved = (ai_change == "rescheduled" and start_time) or (ai_change == "location_changed" and location)
    if words == "moved" and moved:
        return ChangePlan(CHANGED, targets, start_time, end_time, location)
    return ChangePlan(NEEDS_CONFIRMATION, targets)


def one_card(events: list[Any]) -> bool:
    """True if these rows show up as a single event on the site (one row, or one group of co-hosts)."""
    return len(events) == 1 or (bool(events) and len({event.group_key or id(event) for event in events}) == 1)


def edit_changes(event: Any, details: dict[str, Any]) -> dict[str, Any]:
    """What an edited caption says differently from what we stored.

    Blanks never count, a caption that drops the room isn't a move. The room could have come from the flyer.
    If another post moved this event, its own caption still has the old details, so those don't count either.
    """
    before = _before(event)
    if before.get("by") == event.source_url:
        before = {}
    found = {}
    start = details.get("start_time")
    if start and event.start_time and start != event.start_time:
        # a date-only caption reads as midnight, so it can't overrule a time we already know
        date_only_same_day = start.time() == time.min and start.date() == event.start_time.date()
        old = datetime.fromisoformat(before["start_time"]) if before.get("start_time") else None
        outdated = old and (start == old or (start.time() == time.min and start.date() == old.date()))
        if not date_only_same_day and not outdated:
            found["start_time"] = start
    location = details.get("location")
    if location and event.location and compare_places(event.location, location) == "conflict":
        old_place = before.get("location")
        if not old_place or compare_places(old_place, location) == "conflict":
            found["location"] = location
    return found


# writing it down


def _before(event: Any) -> dict[str, Any]:
    return json.loads(getattr(event, "previous_values", None) or "{}")


def _change(event: Any, plan: ChangePlan, post_url: str) -> bool:
    """Puts the new details on the event. False if it already said all of that."""
    start, end, location = event.start_time, event.end_time, event.location
    if plan.start_time:
        start = plan.start_time
        # "moved to Saturday" with no time reads as midnight, so the time we know stays
        if start.time() == time.min and event.start_time:
            start = datetime.combine(start.date(), event.start_time.time())
        length = event.end_time - event.start_time if event.end_time and event.start_time else None
        end = plan.end_time or (start + length if length else None)
    if plan.location:
        location = plan.location[:255]
    food = bool(event.is_free_food) and not plan.food_gone
    if (start, end, location, food) == (event.start_time, event.end_time, event.location, bool(event.is_free_food)):
        return False

    # What the club first said, kept through later changes so the note compares with that. Also lets a wrong
    # update be put back by hand. "by" is the post that made the latest change.
    before = _before(event) or {
        "start_time": event.start_time.isoformat() if event.start_time else None,
        "end_time": event.end_time.isoformat() if event.end_time else None,
        "location": event.location,
        "food": bool(event.is_free_food),
    }
    event.previous_values = json.dumps({**before, "by": post_url})
    event.start_time, event.end_time, event.location, event.is_free_food = start, end, location, food
    return True


def _day(value: datetime) -> str:
    return f"{value:%a, %b} {value.day}"


def _clock(value: datetime) -> str:
    return f"{value:%I:%M %p}".lstrip("0")


def change_note(event: Any) -> str | None:
    """"Date: Fri, Dec 4 → Sat, Dec 5." and so on, or None if the event says what it said at first."""
    before = _before(event)
    old = datetime.fromisoformat(before["start_time"]) if before.get("start_time") else None
    parts = []
    if old and event.start_time:
        if old.date() != event.start_time.date():
            parts.append(f"Date: {_day(old)} → {_day(event.start_time)}.")
        if old.time() != event.start_time.time():
            was = "" if old.time() == time.min else f"{_clock(old)} → "
            parts.append(f"Time: {was}{_clock(event.start_time)}.")
    if (before.get("location") or None) != (event.location or None) and before:
        was = f"{before['location']} → " if before.get("location") else ""
        parts.append(f"Location: {was}{event.location}.")
    if before.get("food") and not event.is_free_food:
        parts.append(NO_FOOD_NOTE)
    return " ".join(["This event has changed.", *parts]) if parts else None


def apply_plan(plan: ChangePlan, post_url: str = "", club_id: int | None = None) -> int:
    """Writes the plan onto each event it covers. Returns how many ended up with the plan's status."""
    touched = 0
    for event in plan.targets:
        # a cancelled event only comes back through an explicit reschedule, not through a vaguer post
        reschedule = plan.status == CHANGED and plan.start_time is not None
        if event.status == CANCELLED and plan.status != CANCELLED and not reschedule:
            continue
        status, note = plan.status, plan.note or NOTES[plan.status]
        if status == CHANGED:
            if not _change(event, plan, post_url) and event.status == CHANGED:
                continue  # another post about a change we already have
            note = change_note(event)
            if note is None:
                # moved back to where it started, so there's nothing left to tell anyone
                event.status, event.status_note, event.previous_values = ACTIVE, None, None
                touched += 1
                continue
        elif status == CANCELLED and club_id is not None and event.club_id != club_id:
            # another host's row on a shared card, see plan_change
            status = event.status if event.status == CANCELLED else NEEDS_CONFIRMATION
        event.status = status
        event.status_note = f"{note} {post_url}".strip()
        touched += status == plan.status
    return touched


def clear_flag(event: Any) -> bool:
    """A reminder from the club means it's still on, so a notice that was only a question goes away. If the event did
    change before that, the note about the change comes back. A "no food" note also goes once there's food again."""
    food_is_back = event.status == CHANGED and event.is_free_food and NO_FOOD_NOTE in (event.status_note or "")
    if event.status != NEEDS_CONFIRMATION and not food_is_back:
        return False
    note = change_note(event)
    event.status = CHANGED if note else ACTIVE
    event.status_note = f"{note} {_before(event).get('by') or ''}".strip() if note else None
    return True


def reinstate(event: Any, ai_change: str | None, caption: str | None) -> bool:
    """A new announcement after a cancellation. On its own it only turns the cancellation into a question, because a
    wrongly un-cancelled event is as misleading as a wrongly cancelled one. "Back on" in words is handled by
    `bring_back`."""
    if event.status != CANCELLED or (ai_change or "none") != "none" or change_words(caption) is not None:
        return False
    event.status = NEEDS_CONFIRMATION
    event.status_note = "The club posted again after cancelling this event. Check their post."
    return True


def bring_back(events: list[Any], club_id: int, post_url: str) -> None:
    """The club said a cancelled event is back on. Other hosts' own cancellations stay, those are theirs to undo."""
    for event in events:
        if event.status == NEEDS_CONFIRMATION or (event.status == CANCELLED and event.club_id == club_id):
            event.status = CHANGED
            event.status_note = f"{BACK_ON_NOTE} {change_note(event) or ''} {post_url}".replace("  ", " ").strip()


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
