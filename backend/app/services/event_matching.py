"""Rules for which events are actually the same event.

Clubs post one event a few times, and co-hosts each post it too. Nothing here edits or deletes events, we only group
them when reading, so a bad match can be undone. If we're not sure they stay separate. Showing an event twice is better
than losing one.

No database or network in here so it's easy to test. The AI is only asked about pairs these rules allow.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from difflib import SequenceMatcher
from itertools import combinations

from app.services.event_dedupe import normalize_title, titles_match

# co-hosts don't always list the same time ("doors 6:00" vs "show 6:30")
TIME_TOLERANCE = timedelta(minutes=30)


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


def pair(first: str, second: str) -> tuple[str, str]:
    """Sorted so A-B and B-A match."""
    return (first, second) if first < second else (second, first)


def fingerprint(first: EventFacts, second: EventFacts) -> str:
    """Changes when either event's details change, so we know to ask again."""
    rows = [
        [e.key, e.title, str(e.start_time), str(e.end_time), e.location, e.description]
        for e in sorted((first, second), key=lambda e: e.key)
    ]
    return hashlib.sha256(json.dumps(rows).encode("utf-8")).hexdigest()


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
    "", "hunter", "hunter college", "cuny hunter", "campus", "on campus", "link in bio",
    "see flyer", "see post", "check bio", "dm for location", "dm for room", "n a", "unknown",
}
_PLACE_FILLER = {
    "room", "rm", "the", "at", "in", "of", "on", "building", "bldg", "floor", "fl", "hunter",
    "college", "campus", "st", "street", "ave", "avenue", "tba", "tbd", "location", "to",
    "be", "announced", "determined",
}
_BUILDINGS = (
    (r"\b(?:hunter west|west building|hw|west)\b", "west"),
    (r"\b(?:hunter north|north building|hn|north)\b", "north"),
    (r"\b(?:hunter east|east building|he|east)\b", "east"),
    (r"\b(?:thomas hunter|th)\b", "thomas"),
)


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
    text = normalize_title(location)
    if text in _NO_PLACE:
        text = ""
    text = re.sub(r"\b(hw|hn|he|th)(\d)", r"\1 \2", text)  # "hw416" -> "hw 416"
    text = re.sub(r"\b([a-z]) (\d+)\b", r"\1\2", text)  # "L.61" -> "l61"

    floor_pattern = r"\b(\d+)(?:st|nd|rd|th)? (?:floor|fl)\b|\b(?:floor|fl) (\d+)\b"
    floors = {a or b for a, b in re.findall(floor_pattern, text)}
    text = re.sub(floor_pattern, " ", text)

    buildings = set()
    for pattern, name in _BUILDINGS:
        text, found = re.subn(pattern, " ", text)
        if found:
            buildings.add(name)

    tokens = [token for token in text.split() if not re.fullmatch(r"\d+(?:st|nd|rd|th)", token)]
    rooms = {token for token in tokens if re.search(r"\d", token)}
    words = {token for token in tokens if token not in rooms and token not in _PLACE_FILLER}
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
    return "unclear"


# titles and mentions

# so common in titles that sharing one means nothing
_GENERIC_WORDS = {
    "a", "an", "and", "annual", "at", "club", "college", "event", "for", "general", "hunter",
    "in", "meeting", "night", "of", "on", "party", "sale", "social", "the", "to", "with",
}


def title_numbers(title: str) -> set[str]:
    # "Part 1" and "Part 2" are different, a year or "3rd Annual" isn't
    text = normalize_title(title)
    text = re.sub(r"\b\d+(?:st|nd|rd|th) annual\b", " ", text)
    text = re.sub(r"\b20\d\d\b", " ", text)
    return set(re.findall(r"\d+", text))


def titles_similar(first: str, second: str) -> bool:
    if titles_match(first, second):
        return True
    a, b = normalize_title(first), normalize_title(second)
    if not a or not b:
        return False
    if a == b:
        return True
    # Only compare the words that matter, so "Chess Club Meeting" and "Anime Club Meeting" don't match just for being
    # club meetings. Years and "3rd" are skipped too, numbers get checked separately.
    left, right = (
        [w for w in text.split() if w not in _GENERIC_WORDS and not re.fullmatch(r"20\d\d|\d+(?:st|nd|rd|th)", w)]
        for text in (a, b)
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


def worth_asking(first: EventFacts, second: EventFacts) -> bool:
    """Cheap check before we pay for an AI call. Same start time alone isn't enough."""
    if blocker(first, second):
        return False
    return (
        titles_similar(first.title, second.title)
        or compare_places(first.location, second.location) == "same"
        or names_each_other(first, second)
    )


def pairs_to_ask(events: list[EventFacts], approved: set, answered: set) -> list[tuple[EventFacts, EventFacts]]:
    """Pairs to ask the AI about next.

    `approved` and `answered` hold pair() tuples. A group needs a "yes" on every pair, so two events that both matched
    a third one get asked about even if they look unrelated.
    """
    partners: dict[str, set] = {}
    for a, b in approved:
        partners.setdefault(a, set()).add(b)
        partners.setdefault(b, set()).add(a)

    wanted = []
    for first, second in combinations(sorted(events, key=lambda e: (e.start_time, e.key)), 2):
        key = pair(first.key, second.key)
        if key in answered or blocker(first, second):
            continue
        shared_partner = partners.get(first.key, set()) & partners.get(second.key, set())
        if shared_partner or worth_asking(first, second):
            wanted.append((first, second))
    return wanted


def group_events(events: list[EventFacts], approved: set, answered: set | None = None) -> list[list[EventFacts]]:
    """Splits events into groups, every event ends up in exactly one.

    - Every pair in a group needs an AI "yes" and no blocker. Otherwise A=B and B=C would pull in a C that's clearly
      not A.
    - A date-only event that could fit two timed ones (say a 2pm and a 7pm show) stays on its own, we don't guess.
    - Order of the input doesn't matter.
    """
    answered = approved if answered is None else answered

    def fits(event, group):
        return all(
            pair(event.key, member.key) in approved and blocker(event, member) is None
            for member in group
        )

    ordered = sorted(events, key=lambda e: (e.start_time, e.key))
    timed_groups: list[list[EventFacts]] = []
    for event in (e for e in ordered if has_clock_time(e)):
        home = next((group for group in timed_groups if fits(event, group)), None)
        if home is None:
            timed_groups.append([event])
        else:
            home.append(event)

    # check against the timed groups as they were, so one date-only event joining doesn't affect the next
    timed_only = [list(group) for group in timed_groups]
    untimed_groups: list[list[EventFacts]] = []
    alone: list[list[EventFacts]] = []
    for event in (e for e in ordered if not has_clock_time(e)):
        choices = [index for index, group in enumerate(timed_only) if fits(event, group)]
        still_waiting = any(
            index not in choices
            and any(pair(event.key, m.key) not in answered and worth_asking(event, m) for m in group)
            for index, group in enumerate(timed_only)
        )
        if len(choices) > 1 or (choices and still_waiting):
            alone.append([event])
        elif choices and fits(event, timed_groups[choices[0]]):
            timed_groups[choices[0]].append(event)
        elif choices:
            alone.append([event])
        else:
            home = next((group for group in untimed_groups if fits(event, group)), None)
            if home is None:
                untimed_groups.append([event])
            else:
                home.append(event)
    return timed_groups + untimed_groups + alone


# what the website shows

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
        card["location"] = next(
            (v["location"] for v in views if parse_place(v["location"]).known), card["location"]
        )
    for name in ("event_link", "post_link"):
        card[name] = next((v[name] for v in views if v[name]), None)
    card["free_food"] = any(v["free_food"] for v in views)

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
