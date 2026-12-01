"""Edge cases for grouping posts about the same event, no database or AI needed.

Main rule: showing an event twice is ok, losing one isn't. `approved` is the pairs the AI said "same" to.
"""

import random
from datetime import datetime, timedelta
from itertools import combinations, permutations

import pytest

from app.services.event_matching import (
    EventFacts,
    blocker,
    compare_places,
    fingerprint,
    group_events,
    merge_views,
    pair,
    pairs_to_ask,
    titles_similar,
    worth_asking,
)

NIGHT = datetime(2026, 12, 4, 18, 0)
DATE_ONLY = datetime(2026, 12, 4, 0, 0)


def ev(key, title="Cultural Night", start=NIGHT, location="HW 416", club=None, **fields):
    club = club if club is not None else sum(map(ord, key))
    return EventFacts(key=key, club_id=club, title=title, start_time=start, location=location, **fields)


def all_yes(*events):
    return {pair(a.key, b.key) for a, b in combinations(events, 2)}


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
    assert keys(group_events(FIVE, all_yes(*FIVE))) == [["a", "b", "c", "d", "e"]]


def test_five_clubs_group_the_same_way_in_any_order():
    approved = all_yes(*FIVE)
    results = {str(keys(group_events(list(order), approved))) for order in permutations(FIVE)}
    assert len(results) == 1


def test_five_clubs_all_get_asked_about():
    # 5 events is 10 pairs, all of them are needed for one group
    assert len(pairs_to_ask(FIVE, set(), set())) == 10


def test_one_club_the_ai_rejects_stays_separate_and_visible():
    approved = all_yes(*FIVE[:4])
    assert keys(group_events(FIVE, approved)) == [["a", "b", "c", "d"], ["e"]]


# 3 almost identical events, one has no time

def test_third_listing_without_a_time_joins_when_name_and_room_match():
    a, b = ev("a"), ev("b")
    c = ev("c", start=DATE_ONLY)
    assert keys(group_events([c, a, b], all_yes(a, b, c))) == [["a", "b", "c"]]


def test_listing_without_time_or_room_stays_separate():
    a, b = ev("a"), ev("b")
    c = ev("c", start=DATE_ONLY, location=None)
    assert keys(group_events([a, b, c], all_yes(a, b, c))) == [["a", "b"], ["c"]]


def test_listing_without_time_in_another_room_stays_separate():
    a, c = ev("a"), ev("c", start=DATE_ONLY, location="HN 1001")
    assert keys(group_events([a, c], all_yes(a, c))) == [["a"], ["c"]]


def test_listing_without_time_or_room_joins_if_it_names_the_cohost():
    a = ev("a", club_name="African Student Union", club_handle="hunter_asu")
    c = ev("c", start=DATE_ONLY, location=None, description="Joint event with @hunter_asu")
    assert keys(group_events([a, c], all_yes(a, c))) == [["a", "c"]]


def test_listing_without_time_that_could_be_either_show_stays_alone():
    matinee = ev("a", start=NIGHT.replace(hour=13))
    evening = ev("b", start=NIGHT)
    vague = ev("c", start=DATE_ONLY)
    approved = {pair("a", "c"), pair("b", "c")}
    assert keys(group_events([matinee, evening, vague], approved)) == [["a"], ["b"], ["c"]]


def test_listing_without_time_waits_until_every_possible_home_is_judged():
    matinee = ev("a", start=NIGHT.replace(hour=13))
    evening = ev("b", start=NIGHT)
    vague = ev("c", start=DATE_ONLY)
    events = [matinee, evening, vague]
    only_one = {pair("a", "c")}

    assert keys(group_events(events, only_one, answered=only_one)) == [["a"], ["b"], ["c"]]
    # once the AI says the evening one is different it's safe to join the matinee
    both_answered = {pair("a", "c"), pair("b", "c")}
    assert keys(group_events(events, only_one, answered=both_answered)) == [["a", "c"], ["b"]]


def test_two_listings_without_times_can_group_with_each_other():
    a, b = ev("a", start=DATE_ONLY), ev("b", start=DATE_ONLY)
    assert keys(group_events([a, b], all_yes(a, b))) == [["a", "b"]]


def test_midnight_with_a_real_end_time_is_a_real_time():
    late = ev("a", start=DATE_ONLY, end_time=DATE_ONLY.replace(hour=2))
    assert blocker(late, ev("b")) == "different start time"


# times and dates

@pytest.mark.parametrize("minutes, together", [(0, True), (30, True), (31, False), (180, False)])
def test_start_time_tolerance(minutes, together):
    a, b = ev("a"), ev("b", start=NIGHT + timedelta(minutes=minutes))
    assert len(group_events([a, b], all_yes(a, b))) == (1 if together else 2)


def test_small_time_differences_cannot_chain_into_a_big_one():
    a, b, c = (ev(k, start=NIGHT + timedelta(minutes=m)) for k, m in (("a", 0), ("b", 20), ("c", 40)))
    assert keys(group_events([a, b, c], all_yes(a, b, c))) == [["a", "b"], ["c"]]


def test_weekly_repeat_is_never_merged_even_if_the_ai_says_so():
    a, b = ev("a"), ev("b", start=NIGHT + timedelta(days=7))
    assert blocker(a, b) == "different day"
    assert len(group_events([a, b], all_yes(a, b))) == 2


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
    assert len(group_events([ev("a", location=first), ev("b", location=second)], {("a", "b")})) == 2


@pytest.mark.parametrize("vague", [None, "", "TBA", "Location TBD", "Hunter College", "Link in bio"])
def test_placeholder_locations_count_as_unknown(vague):
    assert compare_places(vague, "HW 416") == "unknown"


# titles

def test_different_part_numbers_are_never_merged():
    a, b = ev("a", "Intro to Git Part 1"), ev("b", "Intro to Git Part 2")
    assert len(group_events([a, b], all_yes(a, b))) == 2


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
    assert len(group_events([a, b], all_yes(a, b))) == 2


# AI only counts when the facts allow it

def test_nothing_is_grouped_without_an_ai_yes():
    # same for a new pair, AI being down, or a "no"
    assert len(group_events([ev("a"), ev("b")], set())) == 2


def test_a_yes_chain_does_not_merge_two_events_the_ai_called_different():
    a, b, c = ev("a"), ev("b"), ev("c")
    approved = {pair("a", "b"), pair("b", "c")}
    assert keys(group_events([a, b, c], approved)) == [["a", "b"], ["c"]]


def test_sharing_only_a_start_time_is_not_worth_an_ai_call():
    a = ev("a", "Chess Tournament", location=None)
    b = ev("b", "Salsa Social", location=None)
    assert not worth_asking(a, b)


def test_same_room_and_time_under_different_names_is_worth_asking():
    assert worth_asking(ev("a", "Henna Night"), ev("b", "Mehndi Ki Raat"))


def test_events_matched_to_the_same_partner_are_asked_about_each_other():
    a = ev("a", "Diwali Night", location="HW 416")
    b = ev("b", "Diwali Night", location=None)
    c = ev("c", "Festival of Lights", location="HW 416")
    approved = {pair("a", "b"), pair("a", "c")}
    todo = pairs_to_ask([a, b, c], approved, answered=approved)
    assert [pair(x.key, y.key) for x, y in todo] == [("b", "c")]


def test_answered_pairs_are_not_asked_again():
    a, b = ev("a"), ev("b")
    assert pairs_to_ask([a, b], set(), answered={("a", "b")}) == []


def test_a_new_detail_changes_the_fingerprint_and_order_does_not():
    a, b = ev("a", location=None), ev("b")
    assert fingerprint(a, b) == fingerprint(b, a)
    assert fingerprint(a, b) != fingerprint(ev("a"), b)


# the two cases we saw on the live site

def test_fencing_countdown_post_joins_the_homecoming_event():
    start = datetime(2026, 12, 4, 19, 0)
    first = ev("a", "Fencing Hawks at Homecoming", start, "B4 Gym", club=1)
    reminder = ev("b", "Fencing Club Meeting", start, "B4 Gym", club=1)
    assert worth_asking(first, reminder)
    assert len(group_events([first, reminder], all_yes(first, reminder))) == 1


def test_collab_listed_by_two_msa_accounts_with_one_detail_missing():
    first = ev("a", "Evening of Quran, Reflection, and Reminders", location="Room L.61 John Jay")
    second = ev("b", "Evening of Quran & Reflection", start=DATE_ONLY, location="L61 John Jay")
    assert len(group_events([first, second], all_yes(first, second))) == 1


# random mixes, no matter what the AI says no event disappears or shows up twice

def test_random_inputs_never_lose_or_repeat_an_event():
    rng = random.Random(42)
    titles = ["Cultural Night", "Culture Night", "GBM", "Part 1 Workshop", "Part 2 Workshop"]
    places = [None, "TBA", "HW 416", "HN 1001", "Hunter West 416"]
    starts = [DATE_ONLY, NIGHT, NIGHT + timedelta(minutes=25), NIGHT + timedelta(hours=3),
              NIGHT + timedelta(days=1)]
    for _ in range(3000):
        events = [
            ev(f"p{i}", rng.choice(titles), rng.choice(starts), rng.choice(places))
            for i in range(rng.randint(1, 8))
        ]
        pairs = [pair(a.key, b.key) for a, b in combinations(events, 2)]
        approved = {p for p in pairs if rng.random() < 0.7}
        answered = approved | {p for p in pairs if rng.random() < 0.5}

        groups = group_events(events, approved, answered)

        assert sorted(e.key for g in groups for e in g) == sorted(e.key for e in events)
        for group in groups:
            for a, b in combinations(group, 2):
                assert pair(a.key, b.key) in approved
                assert blocker(a, b) is None
        shuffled = rng.sample(events, len(events))
        assert keys(group_events(shuffled, approved, answered)) == keys(groups)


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
