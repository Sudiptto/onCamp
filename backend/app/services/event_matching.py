"""Rules for spotting the same event posted by more than one club.

How it works (the "funnel"), once per new post:
1. The database hands back that college's events on the same day (indexed, cheap).
2. `partners` drops anything that can't be the same event: another day, a start time more than 30 minutes off,
   a different room, "Part 1" vs "Part 2". It keeps events that look related: a similar name, the same room, or a
   post that mentions the other club.
3. Whatever is left goes to the AI in one call. Most posts have nothing left, so they cost nothing.

A match only sets a shared `group_key`. Nothing is edited or deleted, and if we're not sure the event shows on its
own. Showing an event twice is better than losing one. No database or network in here, so it's easy to test.
"""

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from difflib import SequenceMatcher
from functools import cache

from app.college_config import get_college_config
from app.services.event_dedupe import normalize_title, titles_match

# co-hosts don't always list the same time ("doors 6:00" vs "show 6:30")
TIME_TOLERANCE = timedelta(minutes=30)
# most events the AI looks at for one post, so a busy day can't blow up the prompt
MAX_CANDIDATES = 8


@dataclass(frozen=True)
class EventFacts:
    key: str  # Instagram post id
    club_id: int
    title: str
    start_time: datetime
    end_time: datetime | None = None
    location: str | None = None
    description: str | None = None
    club_name: str = ""
    club_handle: str = ""
    group: str | None = None  # group_key, None if it's on its own

    @property
    def group_key(self) -> str:
        return self.group or self.key


# time

def has_clock_time(event: EventFacts) -> bool:
    # date-only posts are saved as midnight with no real end time
    if event.start_time.time() != time.min:
        return True
    return event.end_time is not None and event.end_time.time() != time.min


def times_conflict(first: EventFacts, second: EventFacts) -> bool:
    if not (has_clock_time(first) and has_clock_time(second)):
        return False
    return abs(first.start_time - second.start_time) > TIME_TOLERANCE


# places

_NO_PLACE = {
    "", "campus", "on campus", "link in bio", "see flyer", "see post", "check bio", "dm for location",
    "dm for room", "n a", "unknown",
}
_PLACE_FILLER = {
    "room", "rm", "the", "at", "in", "of", "on", "building", "bldg", "floor", "fl", "college", "campus", "st",
    "street", "ave", "avenue", "tba", "tbd", "location", "to", "be", "announced", "determined",
}


@cache
def _campus():
    """Building aliases and campus names for this deployment's college (college_config.py)."""
    config = get_college_config()
    names = {normalize_title(name) for name in config.get("campus_names", [])}
    buildings = [
        (r"\b(?:" + "|".join(re.escape(a) for a in sorted(aliases, key=len, reverse=True)) + r")\b", name)
        for name, aliases in config.get("buildings", {}).items()
    ]
    short_codes = [a for aliases in config.get("buildings", {}).values() for a in aliases if len(a) <= 3]
    name_words = {word for name in names for word in name.split()}
    return {
        "no_place": _NO_PLACE | names,
        "filler": _PLACE_FILLER | name_words,
        "generic": _GENERIC_WORDS | name_words,
        "buildings": buildings,
        # "hw416" -> "hw 416"
        "split_code": re.compile(r"\b(" + "|".join(map(re.escape, short_codes)) + r")(\d)") if short_codes else None,
    }


@dataclass(frozen=True)
class Place:
    buildings: frozenset
    floors: frozenset
    rooms: frozenset
    words: frozenset

    @property
    def known(self) -> bool:
        return bool(self.buildings or self.floors or self.rooms or self.words)


def parse_place(location: str | None) -> Place:
    campus = _campus()
    text = normalize_title(location)
    if text in campus["no_place"]:
        text = ""
    if campus["split_code"]:
        text = campus["split_code"].sub(r"\1 \2", text)
    text = re.sub(r"\b([a-z]) (\d+)\b", r"\1\2", text)  # "L.61" -> "l61"

    floor_pattern = r"\b(\d+)(?:st|nd|rd|th)? (?:floor|fl)\b|\b(?:floor|fl) (\d+)\b"
    floors = {a or b for a, b in re.findall(floor_pattern, text)}
    text = re.sub(floor_pattern, " ", text)

    buildings = set()
    for pattern, name in campus["buildings"]:
        text, found = re.subn(pattern, " ", text)
        if found:
            buildings.add(name)

    tokens = [token for token in text.split() if not re.fullmatch(r"\d+(?:st|nd|rd|th)", token)]
    rooms = {token for token in tokens if re.search(r"\d", token)}
    words = {token for token in tokens if token not in rooms and token not in campus["filler"]}
    return Place(frozenset(buildings), frozenset(floors), frozenset(rooms), frozenset(words))


def compare_places(first: str | None, second: str | None) -> str:
    """"same", "conflict", "unclear" (could be) or "unknown" (one side doesn't say)."""
    a, b = parse_place(first), parse_place(second)
    if not a.known or not b.known:
        return "unknown"
    for left, right in ((a.buildings, b.buildings), (a.floors, b.floors), (a.rooms, b.rooms)):
        if left and right and not left & right:
            return "conflict"
    if a.rooms & b.rooms:
        return "same"
    if a.words and b.words:
        if a.words <= b.words or b.words <= a.words:
            return "same"
        if not a.words & b.words and not a.rooms and not b.rooms:
            return "conflict"  # "Roosevelt House" and "Kaye Playhouse"
    return "unclear"


# titles and mentions

# so common in titles that sharing one means nothing
_GENERIC_WORDS = {
    "a", "an", "and", "annual", "at", "club", "college", "event", "for", "general", "in", "meeting", "night", "of",
    "on", "party", "sale", "social", "the", "to", "with",
}


def title_numbers(title: str) -> set[str]:
    # "Part 1" and "Part 2" are different, a year or "3rd Annual" isn't
    text = normalize_title(title)
    text = re.sub(r"\b\d+(?:st|nd|rd|th) annual\b", " ", text)
    text = re.sub(r"\b20\d\d\b", " ", text)
    return set(re.findall(r"\d+", text))


_YEAR_OR_ORDINAL = r"20\d\d|\d+(?:st|nd|rd|th)"


def titles_similar(first: str, second: str) -> bool:
    if titles_match(first, second):
        return True
    generic = _campus()["generic"]
    # Only compare the words that matter, so "Chess Club Meeting" and "Anime Club Meeting" don't match just for being
    # club meetings. Years and "3rd" are skipped too, numbers get checked separately.
    left, right = (
        [w for w in normalize_title(text).split() if w not in generic and not re.fullmatch(_YEAR_OR_ORDINAL, w)]
        for text in (first, second)
    )
    if not left or not right:
        return False
    if SequenceMatcher(None, " ".join(left), " ".join(right)).ratio() >= 0.75:
        return True
    # needs more than half the shorter name, "Open Mic" and "Open House" only share one of two
    return len(set(left) & set(right)) / min(len(set(left)), len(set(right))) > 0.5


def _mentions(source: EventFacts, other: EventFacts) -> bool:
    if source.club_id == other.club_id:
        return False
    raw = f"{source.title} {source.description or ''}".lower()
    handle = other.club_handle.lower()
    if handle and re.search(rf"(?<![a-z0-9_.])@?{re.escape(handle)}(?![a-z0-9_])", raw):
        return True
    name = normalize_title(other.club_name)
    return len(name) >= 8 and f" {name} " in f" {normalize_title(raw)} "


def names_each_other(first: EventFacts, second: EventFacts) -> bool:
    return _mentions(first, second) or _mentions(second, first)


# decisions

def conflict(first: EventFacts, second: EventFacts) -> str | None:
    """Reasons these are two events no matter what the AI says."""
    if first.start_time.date() != second.start_time.date():
        return "different day"
    if times_conflict(first, second):
        return "different start time"
    if compare_places(first.location, second.location) == "conflict":
        return "different place"
    if title_numbers(first.title) != title_numbers(second.title):
        return "different number in the title"
    return None


def blocker(first: EventFacts, second: EventFacts) -> str | None:
    """Why these can't be grouped, or None if an AI "yes" can count."""
    reason = conflict(first, second)
    if reason:
        return reason
    if not (has_clock_time(first) and has_clock_time(second)):
        # no time to compare, so need a similar name plus the same room or a mention of the other club
        located = compare_places(first.location, second.location) == "same"
        if not (titles_similar(first.title, second.title) and (located or names_each_other(first, second))):
            return "not enough to match without a time"
    return None


def _signals(first: EventFacts, second: EventFacts) -> int:
    return (
        titles_similar(first.title, second.title)
        + (compare_places(first.location, second.location) == "same")
        + names_each_other(first, second)
    )


def worth_asking(first: EventFacts, second: EventFacts) -> bool:
    """Cheap check before we pay for an AI call. Same start time alone isn't enough."""
    return blocker(first, second) is None and _signals(first, second) > 0


def partners(new: EventFacts, others: list[EventFacts], limit: int = MAX_CANDIDATES) -> list[EventFacts]:
    """The funnel. Which of other clubs' same-day events the AI should compare `new` against.

    One event per group, and only groups `new` fits with every member of, so A~B and B~C can't pull in a C that's
    clearly not A. A post with no time that fits groups at two different times (a 2pm and a 7pm show) gets nothing,
    we don't guess.
    """
    groups: dict[str, list[EventFacts]] = {}
    for event in sorted(others, key=lambda e: (e.start_time, e.key)):
        groups.setdefault(event.group_key, []).append(event)

    picks, group_times = [], set()
    for members in groups.values():
        if any(blocker(new, member) for member in members):
            continue
        best = max(members, key=lambda member: _signals(new, member))
        if _signals(new, best):
            picks.append(best)
            group_times |= {m.start_time for m in members if has_clock_time(m)}
    if not has_clock_time(new) and len(group_times) > 1:
        return []
    picks.sort(key=lambda event: (-_signals(new, event), event.start_time, event.key))
    return picks[:limit]


def collect_groups(events: list[EventFacts]) -> list[list[EventFacts]]:
    """Events with the same group_key, in the order given (first one is the main one).

    A member that no longer fits the main one (say its room was changed after matching) goes back to its own card.
    """
    groups: dict[str, list[EventFacts]] = {}
    for event in events:
        groups.setdefault(event.group_key, []).append(event)
    result = []
    for anchor, *rest in groups.values():
        result.append([anchor, *(e for e in rest if not conflict(anchor, e))])
        result.extend([e] for e in rest if conflict(anchor, e))
    return result


# what the website shows

def card_status(views: list[dict]) -> tuple[str, str | None]:
    """One status for a combined card (the names are in event_changes.py).

    Cancelled only if every post says so. One club cancelling a shared event is a question, not an answer.
    """
    statuses = [view.get("status") or "active" for view in views]
    if all(status == "cancelled" for status in statuses):
        wanted = "cancelled"
    elif any(status in ("cancelled", "needs_confirmation") for status in statuses):
        wanted = "needs_confirmation"
    elif "changed" in statuses:
        wanted = "changed"
    else:
        return "active", None
    # cancelled and needs_confirmation both read from the first post that has a note
    note = next((view.get("status_note") for view in views if view.get("status") and view.get("status_note")), None)
    return wanted, note


def merge_views(views: list[dict], extra_hosts: list[dict] | None = None) -> dict:
    """Makes one card out of a group. `views` are API event dicts, main one first.

    The first one's details win, blanks get filled from the rest, and every post and host is listed. A single post
    with a single host comes back unchanged, only combined cards get `hosts` and `posts`.
    """
    card = dict(views[0])
    if len(views) == 1 and not extra_hosts:
        return card

    if card["start_time"] == "00:00" and not card["end_time"]:
        timed = next((v for v in views if v["start_time"] != "00:00" or v["end_time"]), None)
        if timed:
            for name in ("start_time", "end_time", "start_datetime"):
                card[name] = timed[name]
    if not card["end_time"]:
        card["end_time"] = next(
            (v["end_time"] for v in views if v["end_time"] and v["end_time"] > card["start_time"]), None
        )
    if not parse_place(card["location"]).known:
        card["location"] = next((v["location"] for v in views if parse_place(v["location"]).known), card["location"])
    for name in ("event_link", "post_link"):
        card[name] = next((v[name] for v in views if v[name]), None)
    card["free_food"] = any(v["free_food"] for v in views)
    card["status"], card["status_note"] = card_status(views)

    hosts = {}
    for source in [*views, *(extra_hosts or [])]:
        hosts.setdefault(source["club_id"], {
            name: source[name] for name in ("club_id", "club_name", "club_link", "club_pfp")
        })
    card["hosts"] = list(hosts.values())
    card["posts"] = [
        {name: v[name] for name in ("club_id", "club_name", "event_name", "post_link", "event_link")}
        for v in views
    ]
    return card
