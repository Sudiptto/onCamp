"""Grouping with a real database: matching job, API, saves and the scan.

AI is faked here. The rules without a database are in test_event_matching.py.
"""

from datetime import datetime, timezone

import pytest

from app import create_app
from app.api.stats import _build_stats
from app.extensions import db
from app.models import Club, College, Event, EventCohost, EventMatch, SavedEvent
from app.services.calendar_events import get_calendar_events
from app.services.event_archive import archive_past_events
from jobs.post_extraction import ai
from jobs.post_extraction.ai import ExtractionError, judge_pair_with_deepseek
from jobs.post_extraction.club_posts import process_club_posts
from jobs.post_extraction.matcher import match_events, match_events_safely, save_answer
from link_events import create_tables
from seed_colleges import seed_colleges
from sync_clubs import sync_clubs
from tests.helpers import csrf_headers, sign_in

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
NIGHT = datetime(2026, 12, 4, 18, 0)


@pytest.fixture
def app():
    app = create_app({
        "SQLALCHEMY_DATABASE_URI": "sqlite://", "TESTING": True, "SECRET_KEY": "test-secret-key",
        "RATELIMIT_ENABLED": False, "EVENTS_CACHE_SECONDS": 0,
        "GOOGLE_CLIENT_ID": "test-client-id.apps.googleusercontent.com",
    })
    with app.app_context():
        seed_colleges()
        yield app


def yes(first, second):
    return True, "same gathering"


def never(first, second):
    raise AssertionError("the AI should not be asked")


def add_club(number):
    handle = f"club{number}"
    sync_clubs([{"username": handle, "user_id": str(number), "full_name": f"Club {number}"}], "hunter")
    return Club.query.filter_by(instagram_handle=handle).one()


def add_event(club, post_id, title="Cultural Night", start=NIGHT, location="HW 416", **fields):
    event = Event(
        club_id=club.id, college_id=club.college_id, post_id=post_id, title=title,
        start_time=start, location=location, **fields,
    )
    db.session.add(event)
    db.session.commit()
    return event


def cards(**kwargs):
    return get_calendar_events(now=NOW, **kwargs)


def five_clubs():
    clubs = [add_club(n) for n in range(1, 6)]
    for number, club in enumerate(clubs, 1):
        add_event(club, str(number))
    return clubs


def test_five_clubs_show_as_one_card_and_all_five_rows_are_kept(app):
    clubs = five_clubs()
    assert len(cards()) == 5  # nothing combined before the AI answers

    counts = match_events(yes, now=NOW)

    assert counts == {"asked": 10, "same": 10, "failed": 0, "waiting": 0}
    [card] = cards()
    assert [host["club_name"] for host in card["hosts"]] == [f"Club {n}" for n in range(1, 6)]
    assert len(card["posts"]) == 5
    assert Event.query.count() == 5
    for club in clubs:  # any co-host filter finds it
        assert [c["event_id"] for c in cards(club_id=club.id)] == ["post:1"]


def test_each_pair_is_only_asked_once(app):
    five_clubs()
    match_events(yes, now=NOW)
    assert match_events(never, now=NOW)["asked"] == 0


def test_three_listings_where_one_has_no_time(app):
    add_event(add_club(1), "1")
    add_event(add_club(2), "2")
    add_event(add_club(3), "3", start=NIGHT.replace(hour=0))

    match_events(yes, now=NOW)

    [card] = cards()
    assert card["start_time"] == "18:00" and len(card["hosts"]) == 3


def test_ai_outage_keeps_every_event_and_is_retried_later(app):
    five_clubs()

    def down(first, second):
        raise ExtractionError("timeout")

    counts = match_events(down, now=NOW)

    assert counts["asked"] == 3 and counts["failed"] == 3  # stops early instead of spamming it
    assert EventMatch.query.count() == 0 and len(cards()) == 5
    assert match_events(yes, now=NOW)["same"] == 10


def test_one_failed_pair_never_causes_a_merge_of_that_pair(app):
    five_clubs()

    def flaky(first, second):
        if {first["clubs"][0], second["clubs"][0]} == {"Club 1", "Club 5"}:
            raise ExtractionError("timeout")
        return True, "same"

    match_events(flaky, now=NOW)

    assert sorted(len(card.get("hosts", [1])) for card in cards()) == [1, 4]


def test_call_limit_is_respected_and_finished_on_the_next_run(app):
    five_clubs()
    first = match_events(yes, now=NOW, max_calls=4)
    assert first["asked"] == 4 and first["waiting"] > 0
    match_events(yes, now=NOW)
    assert len(cards()) == 1


def test_changed_details_are_judged_again(app):
    add_event(add_club(1), "1")
    second = add_event(add_club(2), "2", location=None)
    match_events(lambda a, b: (False, "not enough to tell"), now=NOW)
    assert len(cards()) == 2

    second.location = "Hunter West 416"
    db.session.commit()

    assert match_events(yes, now=NOW)["asked"] == 1
    assert len(cards()) == 1


def test_a_room_change_splits_a_group_without_asking_the_ai(app):
    add_event(add_club(1), "1")
    second = add_event(add_club(2), "2")
    match_events(yes, now=NOW)

    second.location = "HN 1001"
    db.session.commit()

    assert len(cards()) == 2


def test_a_manual_split_is_never_overridden(app):
    add_event(add_club(1), "1")
    second = add_event(add_club(2), "2")
    match_events(yes, now=NOW)
    save_answer("2", "1", False, "split by hand", None, manual=True)

    second.description = "new details"
    db.session.commit()

    assert match_events(never, now=NOW)["asked"] == 0
    assert len(cards()) == 2


def test_grouping_survives_archiving(app):
    add_event(add_club(1), "1")
    add_event(add_club(2), "2")
    match_events(yes, now=NOW)
    later = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    assert archive_past_events(later) == 2

    [card] = get_calendar_events(now=later, include_recent=True)
    assert len(card["hosts"]) == 2


def test_missing_tables_never_hide_events_or_break_the_job(app):
    five_clubs()
    EventMatch.__table__.drop(db.engine)
    EventCohost.__table__.drop(db.engine)

    assert len(cards()) == 5
    assert match_events_safely(judge=never, now=NOW)["asked"] == 0

    create_tables()
    create_tables()  # ok to run twice
    assert match_events(yes, now=NOW)["asked"] == 10


@pytest.mark.parametrize("answer", ['{"same_event": "yes"}', '{"reason": "x"}', "[]", "not json"])
def test_unusable_ai_answers_are_failures_not_matches(monkeypatch, answer):
    monkeypatch.setattr(ai, "_ask_deepseek", lambda prompt_path, payload: answer)
    with pytest.raises(ExtractionError):
        judge_pair_with_deepseek({}, {})


def test_stats_count_a_combined_event_once(app):
    five_clubs()
    for event in Event.query:
        event.start_time = datetime(2030, 3, 4, 18, 0)
    db.session.commit()
    match_events(yes, now=NOW)

    assert _build_stats()["upcoming_events"] == 1


def test_saves_follow_the_combined_card(app, monkeypatch):
    client = app.test_client()
    first = add_event(add_club(1), "1", start=datetime(2030, 3, 4, 18, 0))
    second = add_event(add_club(2), "2", start=datetime(2030, 3, 4, 18, 0))
    sign_in(client, monkeypatch)
    for event_id in (second.id, first.id):  # saved both before they got combined
        client.post("/api/saved-events", json={"event_id": event_id}, headers=csrf_headers(client))
    match_events(yes, now=NOW)

    body = client.get("/api/saved-events").get_json()
    assert body["count"] == 1
    assert body["saved_events"][0]["calendar"]["event_id"] == "post:1"

    client.delete(f"/api/saved-events/{first.id}", headers=csrf_headers(client))
    assert SavedEvent.query.count() == 0


def test_a_save_on_the_second_post_shows_as_the_card_and_can_be_removed(app, monkeypatch):
    client = app.test_client()
    first = add_event(add_club(1), "1", start=datetime(2030, 3, 4, 18, 0))
    second = add_event(add_club(2), "2", start=datetime(2030, 3, 4, 18, 0))
    sign_in(client, monkeypatch)
    client.post("/api/saved-events", json={"event_id": second.id}, headers=csrf_headers(client))
    match_events(yes, now=NOW)

    [saved] = client.get("/api/saved-events").get_json()["saved_events"]
    assert saved["calendar"]["id"] == first.id

    client.delete(f"/api/saved-events/{first.id}", headers=csrf_headers(client))
    assert SavedEvent.query.count() == 0


# post scan

def scan(club, posts, judge=lambda new_post, candidates: None):
    """posts are (post id, title, start, location)"""
    details = {post_id: (title, start, location) for post_id, title, start, location in posts}
    raw = {"items": [
        {"pk": post_id, "code": f"C{post_id}", "taken_at": 1000 + index, "caption": {"text": post_id}}
        for index, (post_id, *_rest) in enumerate(posts)
    ]}

    def extractor(caption, posted_at, club_name, college_name):
        title, start, location = details[caption]
        return {
            "is_event": True, "title": title, "description": None, "start_time": start,
            "end_time": None, "location": location, "has_free_food": False,
        }

    return process_club_posts(club, raw, 12, extractor=extractor, now=NOW, duplicate_judge=judge)


def test_a_collab_post_adds_the_second_club_as_a_cohost(app):
    first, second = add_club(1), add_club(2)
    post = [("99", "Quran Evening", NIGHT, "L61")]
    scan(first, post)
    scan(second, post)
    scan(second, post)  # running it again changes nothing

    assert Event.query.count() == 1 and EventCohost.query.count() == 1
    [card] = cards(club_id=second.id)
    assert [host["club_name"] for host in card["hosts"]] == ["Club 1", "Club 2"]


def test_a_collab_saved_under_another_college_still_shows_here(app):
    other = College(key="other_test", name="Other College", seed_account="other_usg")
    db.session.add(other)
    db.session.flush()
    visitor = Club(college_id=other.id, name="Visiting MSA", instagram_handle="visiting_msa")
    db.session.add(visitor)
    db.session.commit()
    hunter = add_club(1)
    post = [("99", "Quran Evening", NIGHT, "L61")]
    scan(visitor, post)
    assert cards() == []

    scan(hunter, post)

    [card] = cards()
    assert [host["club_name"] for host in card["hosts"]] == ["Visiting MSA", "Club 1"]


def test_two_sessions_with_one_name_are_both_kept(app):
    club = add_club(1)
    morning, afternoon = NIGHT.replace(hour=11), NIGHT.replace(hour=16)
    result = scan(club, [
        ("1", "Tabling", morning, None),
        ("2", "Tabling", afternoon, None),
        ("3", "Tabling", afternoon, "3rd floor"),  # reminder for the second one
    ])

    assert result["error"] is None and result["duplicate_events"] == 1
    events = Event.query.order_by(Event.start_time).all()
    assert [(e.title, e.location) for e in events] == [("Tabling", None), ("Tabling (4:00 PM)", "3rd floor")]


@pytest.mark.parametrize("start, location", [
    (NIGHT.replace(hour=11), "HW 416"),  # different time
    (NIGHT, "HN 1001"),  # different room
])
def test_ai_cannot_drop_a_post_whose_facts_differ(app, start, location):
    result = scan(
        add_club(1),
        [("1", "Rehearsal", NIGHT, "HW 416"), ("2", "Dance Show", start, location)],
        judge=lambda new_post, candidates: candidates[0].id,
    )
    assert result["duplicate_events"] == 0 and Event.query.count() == 2


def test_fencing_pair_already_saved_is_combined_without_deleting(app):
    club = add_club(1)
    start = datetime(2026, 12, 4, 19, 0)
    add_event(club, "1", "Fencing Hawks at Homecoming", start, "B4 Gym")
    add_event(club, "2", "Fencing Club Meeting", start, "B4 Gym")

    match_events(yes, now=NOW)

    [card] = cards()
    assert card["event_name"] == "Fencing Hawks at Homecoming"
    assert [post["event_name"] for post in card["posts"]] == [
        "Fencing Hawks at Homecoming", "Fencing Club Meeting",
    ]
    assert Event.query.count() == 2
