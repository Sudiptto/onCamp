"""Edge cases for grouping posts about the same event, no database or AI needed.

Main rule: showing an event twice is ok, losing one isn't. `ingest` saves events one at a time the way the scan does,
with a fake AI (`judge`) that picks from the candidates the funnel let through.
"""

import random
from dataclasses import replace
from datetime import datetime, timedelta
from itertools import combinations, permutations

import pytest

from app.services import event_matching
from app.services.event_matching import (
    MAX_CANDIDATES,
    EventFacts,
    blocker,
    collect_groups,
    compare_places,
    merge_views,
    partners,
    titles_similar,
    worth_asking,
)

NIGHT = datetime(2026, 12, 4, 18, 0)
DATE_ONLY = datetime(2026, 12, 4, 0, 0)


def ev(key, title="Cultural Night", start=NIGHT, location="HW 416", club=None, **fields):
    club = club if club is not None else sum(map(ord, key))
    return EventFacts(key=key, club_id=club, title=title, start_time=start, location=location, **fields)


def first(new, picks):
    return picks[0]


def ingest(events, judge=first):
    """Saves events in order like the scan does. Returns (groups, AI calls)."""
    saved, calls = [], 0
    for new in events:
        picks = partners(new, [e for e in saved if e.club_id != new.club_id])
        choice = None
        if picks:
            calls += 1
            choice = judge(new, picks)
        if choice is not None:
            key = choice.group_key
            saved = [replace(e, group=key) if e.key == choice.key else e for e in saved]
            new = replace(new, group=key)
        saved.append(new)
    return collect_groups(saved), calls


def keys(groups):
    return sorted(sorted(event.key for event in group) for group in groups)


# 5 clubs, one cultural night

FIVE = [
    ev("a", "Cultural Night", NIGHT, "HW 416"),
    ev("b", "Culture Night 2026", NIGHT, "Hunter West Room 416"),
    ev("c", "3rd Annual Cultural Night", NIGHT + timedelta(minutes=15), "West Building 416"),
    ev("d", "Cultural Night", NIGHT, None),  # forgot the room
    ev("e", "Hunter Cultural Night", NIGHT - timedelta(minutes=15), "HW416"),
]


def test_five_clubs_with_the_same_event_become_one_group():
    groups, _calls = ingest(FIVE)
    assert keys(groups) == [["a", "b", "c", "d", "e"]]


def test_five_clubs_group_the_same_way_in_any_order():
    results = {str(keys(ingest(list(order))[0])) for order in permutations(FIVE)}
    assert results == {str([["a", "b", "c", "d", "e"]])}


def test_five_clubs_cost_four_ai_calls_not_ten():
    # the first post has nothing to compare to, every later one is a single call
    assert ingest(FIVE)[1] == 4


def test_one_club_the_ai_rejects_stays_separate_and_visible():
    groups, _calls = ingest(FIVE, judge=lambda new, picks: None if new.key == "e" else picks[0])
    assert keys(groups) == [["a", "b", "c", "d"], ["e"]]


# 3 almost identical events, one has no time

@pytest.mark.parametrize("order", ["abc", "cab", "acb"])
def test_third_listing_without_a_time_joins_when_name_and_room_match(order):
    events = {"a": ev("a"), "b": ev("b"), "c": ev("c", start=DATE_ONLY)}
    groups, _calls = ingest([events[k] for k in order])
    assert keys(groups) == [["a", "b", "c"]]


def test_listing_without_time_or_room_stays_separate():
    groups, _calls = ingest([ev("a"), ev("b"), ev("c", start=DATE_ONLY, location=None)])
    assert keys(groups) == [["a", "b"], ["c"]]


def test_listing_without_time_in_another_room_stays_separate():
    groups, calls = ingest([ev("a"), ev("c", start=DATE_ONLY, location="HN 1001")])
    assert keys(groups) == [["a"], ["c"]] and calls == 0


def test_listing_without_time_or_room_joins_if_it_names_the_cohost():
    a = ev("a", club_name="African Student Union", club_handle="hunter_asu")
    c = ev("c", start=DATE_ONLY, location=None, description="Joint event with @hunter_asu")
    assert keys(ingest([a, c])[0]) == [["a", "c"]]


def test_listing_without_time_that_could_be_either_show_stays_alone_without_an_ai_call():
    matinee = ev("a", start=NIGHT.replace(hour=13))
    evening = ev("b", start=NIGHT)
    vague = ev("c", start=DATE_ONLY)
    assert partners(vague, [matinee, evening]) == []
    groups, calls = ingest([matinee, evening, vague])
    assert keys(groups) == [["a"], ["b"], ["c"]] and calls == 0


def test_listing_without_time_joins_the_only_show_it_fits():
    matinee = ev("a", start=NIGHT.replace(hour=13))
    vague = ev("c", start=DATE_ONLY)
    assert keys(ingest([matinee, vague])[0]) == [["a", "c"]]


def test_known_tradeoff_a_listing_without_time_saved_first_goes_with_the_first_show():
    # Saved one at a time, so the order matters here: the date-only post joins whichever show arrives first. Both
    # shows are still on the calendar, nothing is lost. The old pairwise version kept it alone instead.
    matinee = ev("a", start=NIGHT.replace(hour=13))
    evening = ev("b", start=NIGHT)
    vague = ev("c", start=DATE_ONLY)
    assert keys(ingest([vague, matinee, evening])[0]) == [["a", "c"], ["b"]]


def test_two_listings_without_times_can_group_with_each_other():
    a, b = ev("a", start=DATE_ONLY), ev("b", start=DATE_ONLY)
    assert keys(ingest([a, b])[0]) == [["a", "b"]]


def test_midnight_with_a_real_end_time_is_a_real_time():
    late = ev("a", start=DATE_ONLY, end_time=DATE_ONLY.replace(hour=2))
    assert blocker(late, ev("b")) == "different start time"


# times and dates

@pytest.mark.parametrize("minutes, together", [(0, True), (30, True), (31, False), (180, False)])
def test_start_time_tolerance(minutes, together):
    groups, _calls = ingest([ev("a"), ev("b", start=NIGHT + timedelta(minutes=minutes))])
    assert len(groups) == (1 if together else 2)


def test_small_time_differences_cannot_chain_into_a_big_one():
    a, b, c = (ev(k, start=NIGHT + timedelta(minutes=m)) for k, m in (("a", 0), ("b", 20), ("c", 40)))
    assert keys(ingest([a, b, c])[0]) == [["a", "b"], ["c"]]


def test_weekly_repeat_is_never_merged_even_if_the_ai_says_so():
    a, b = ev("a"), ev("b", start=NIGHT + timedelta(days=7))
    assert blocker(a, b) == "different day"
    assert partners(b, [a]) == []


# places

@pytest.mark.parametrize("first, second", [
    ("HW 416", "Hunter West Room 416"),
    ("HW416", "West Building 416"),
    ("L.61 John Jay", "Room L61, John Jay"),
    ("Faculty Dining Room", "Faculty Dining Room, West 8th Floor"),
    ("B4 Gym", "b4 gym"),
    ("Cooperman Library", "Library"),
])
def test_same_room_written_differently(first, second):
    assert compare_places(first, second) == "same"


@pytest.mark.parametrize("first, second", [
    ("HW 416", "HN 416"),
    ("HW 416", "HW 417"),
    ("B4 Gym", "B3 Gym"),
    ("3rd floor lounge", "8th floor lounge"),
    ("Roosevelt House", "Kaye Playhouse"),
])
def test_different_rooms(first, second):
    assert compare_places(first, second) == "conflict"
    assert partners(ev("b", location=second), [ev("a", location=first)]) == []


@pytest.mark.parametrize("vague", [None, "", "TBA", "Location TBD", "Hunter College", "Link in bio"])
def test_placeholder_locations_count_as_unknown(vague):
    assert compare_places(vague, "HW 416") == "unknown"


def test_building_names_come_from_the_college_config(monkeypatch):
    other = {"buildings": {"science": ["science hall", "sci"]}, "campus_names": ["state u"]}
    monkeypatch.setattr(event_matching, "get_college_config", lambda: other)
    event_matching._campus.cache_clear()
    try:
        assert compare_places("Sci 101", "Science Hall 101") == "same"
        assert compare_places("State U", "Sci 101") == "unknown"
        assert compare_places("HW 416", "HN 416") == "same"  # Hunter's buildings mean nothing here
    finally:
        event_matching._campus.cache_clear()


# titles

def test_different_part_numbers_are_never_merged():
    a, b = ev("a", "Intro to Git Part 1"), ev("b", "Intro to Git Part 2")
    assert partners(b, [a]) == []


def test_years_and_annual_counts_do_not_split_an_event():
    assert blocker(ev("a", "3rd Annual Cultural Night 2026"), ev("b", "Cultural Night")) is None


def test_generic_club_titles_do_not_look_alike():
    assert not titles_similar("Chess Club Meeting", "Anime Club Meeting")
    assert titles_similar("Cultural Night", "Culture Night")
    assert titles_similar("Diwali Night", "Diwali Celebration")
    assert not titles_similar("Open Mic", "Open House")
    assert not titles_similar("Bake Sale", "Book Sale")


def test_two_general_meetings_in_different_rooms_stay_apart():
    a = ev("a", "General Body Meeting", location="HW 416")
    b = ev("b", "General Body Meeting", location="HN 1001")
    assert not worth_asking(a, b)
    assert partners(b, [a]) == []


# the AI only counts when the facts allow it

def test_nothing_is_grouped_without_an_ai_yes():
    # same for the AI being down or saying no
    groups, calls = ingest([ev("a"), ev("b")], judge=lambda new, picks: None)
    assert len(groups) == 2 and calls == 1


def test_a_group_only_takes_events_that_fit_every_member():
    a, b = ev("a"), ev("b", start=NIGHT + timedelta(minutes=30))
    group = [replace(a, group="a"), replace(b, group="a")]
    # 30 minutes after b is fine for b but an hour after a
    assert partners(ev("c", start=NIGHT + timedelta(minutes=60)), group) == []


def test_sharing_only_a_start_time_is_not_worth_an_ai_call():
    a = ev("a", "Chess Tournament", location=None)
    b = ev("b", "Salsa Social", location=None)
    assert not worth_asking(a, b)


def test_same_room_and_time_under_different_names_is_worth_asking():
    assert worth_asking(ev("a", "Henna Night"), ev("b", "Mehndi Ki Raat"))


def test_the_ai_sees_one_event_per_group_the_one_most_like_the_new_post():
    group = [
        ev("a", "Festival of Lights", location="HW 416", group="a"),
        ev("b", "Diwali Night", location="HW 416", group="a"),
    ]
    assert [e.key for e in partners(ev("c", "Diwali Night"), group)] == ["b"]


def test_a_busy_day_sends_at_most_a_few_candidates():
    crowd = [ev(f"p{n}", location="HW 416") for n in range(20)]
    assert len(partners(ev("new"), crowd)) == MAX_CANDIDATES


def test_a_busy_day_of_unrelated_events_costs_no_ai_call():
    crowd = [
        ev(f"p{n}", f"{topic} {n}", location=f"HN {1000 + n}")
        for n, topic in enumerate(["Chess Tournament", "Salsa Social", "Resume Workshop"] * 30)
    ]
    assert partners(ev("new", "Cultural Night", location="HW 416"), crowd) == []


# what shows on the site

def test_a_member_whose_room_changed_later_goes_back_to_its_own_card():
    a, b = ev("a", group="a"), ev("b", group="a", location="HN 1001")
    assert keys(collect_groups([a, b])) == [["a"], ["b"]]


# the two cases we saw on the live site

def test_fencing_countdown_post_is_worth_comparing_to_the_homecoming_event():
    # same club, so the scan sends it to the AI as a possible reminder (see test_event_matching_db.py)
    start = datetime(2026, 12, 4, 19, 0)
    first_post = ev("a", "Fencing Hawks at Homecoming", start, "B4 Gym", club=1)
    reminder = ev("b", "Fencing Club Meeting", start, "B4 Gym", club=1)
    assert worth_asking(first_post, reminder)


def test_collab_listed_by_two_msa_accounts_with_one_detail_missing():
    first_post = ev("a", "Evening of Quran, Reflection, and Reminders", location="Room L.61 John Jay")
    second = ev("b", "Evening of Quran & Reflection", start=DATE_ONLY, location="L61 John Jay")
    assert len(ingest([first_post, second])[0]) == 1


# random mixes, no matter what the AI says no event disappears or shows up twice

def test_random_inputs_never_lose_or_repeat_an_event():
    rng = random.Random(42)
    titles = ["Cultural Night", "Culture Night", "GBM", "Part 1 Workshop", "Part 2 Workshop"]
    places = [None, "TBA", "HW 416", "HN 1001", "Hunter West 416"]
    starts = [DATE_ONLY, NIGHT, NIGHT + timedelta(minutes=25), NIGHT + timedelta(hours=3), NIGHT + timedelta(days=1)]

    def random_ai(new, picks):
        return rng.choice([*picks, None])

    for _ in range(3000):
        events = [
            ev(f"p{i}", rng.choice(titles), rng.choice(starts), rng.choice(places))
            for i in range(rng.randint(1, 8))
        ]
        groups, calls = ingest(events, judge=random_ai)

        assert sorted(e.key for g in groups for e in g) == sorted(e.key for e in events)
        assert calls <= len(events) - 1
        for group in groups:
            for a, b in combinations(group, 2):
                assert blocker(a, b) is None


# what the card shows

def view(club, title, start="18:00", **fields):
    return {
        "id": club, "event_id": f"post:{club}", "club_id": str(club), "club_name": f"Club {club}",
        "club_link": f"https://www.instagram.com/club{club}/", "club_pfp": None, "event_name": title,
        "event_link": None, "free_food": False, "date": "2026-12-04", "start_time": start,
        "end_time": None, "start_datetime": f"2026-12-04T{start}:00", "location": None,
        "post_link": f"https://www.instagram.com/p/{club}/", **fields,
    }


def test_a_single_event_is_returned_unchanged():
    only = view(1, "Solo")
    assert merge_views([only]) == only


def test_card_lists_all_five_hosts_and_posts():
    card = merge_views([view(n, f"Night {n}") for n in range(1, 6)])
    assert [host["club_name"] for host in card["hosts"]] == [f"Club {n}" for n in range(1, 6)]
    assert [post["event_name"] for post in card["posts"]] == [f"Night {n}" for n in range(1, 6)]
    assert card["event_name"] == "Night 1" and card["event_id"] == "post:1"


def test_card_fills_blanks_from_other_posts():
    vague = view(1, "Night", start="00:00", location="TBA")
    detailed = view(2, "Night", location="HW 416", end_time="20:00", free_food=True,
                    event_link="https://forms.gle/x")
    card = merge_views([vague, detailed])
    assert (card["start_time"], card["end_time"], card["location"]) == ("18:00", "20:00", "HW 416")
    assert card["start_datetime"] == "2026-12-04T18:00:00"
    assert card["free_food"] is True and card["event_link"] == "https://forms.gle/x"
    assert vague["start_time"] == "00:00"  # input stays the same


def test_one_club_posting_twice_is_one_host_with_two_posts():
    card = merge_views([view(1, "Homecoming"), view(1, "Meeting", post_link="https://x.test/2")])
    assert len(card["hosts"]) == 1 and len(card["posts"]) == 2


def test_shared_collab_post_adds_a_host_without_adding_a_post():
    friend = {k: view(2, "x")[k] for k in ("club_id", "club_name", "club_link", "club_pfp")}
    card = merge_views([view(1, "Collab")], [friend])
    assert len(card["hosts"]) == 2 and len(card["posts"]) == 1
