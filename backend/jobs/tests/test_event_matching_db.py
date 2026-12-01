"""Grouping with a real database: the scan, the API, saves and archiving.

The AI is faked here. The rules without a database are in test_event_matching.py.
"""

from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from add_event_groups import upgrade
from app import create_app
from app.api.stats import _build_stats
from app.extensions import db
from app.models import Club, College, Event, EventCohost, SavedEvent
from app.services.calendar_events import get_calendar_events
from app.services.event_archive import archive_past_events
from jobs.post_extraction import ai
from jobs.post_extraction.ai import ExtractionError, judge_same_event_with_deepseek
from jobs.post_extraction.club_posts import process_club_posts
from seed_colleges import seed_colleges
from sync_clubs import sync_clubs
from tests.helpers import csrf_headers, sign_in

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
NIGHT = datetime(2026, 12, 4, 18, 0)
LATER = datetime(2030, 3, 4, 18, 0)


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


def yes(new_post, candidates):
    return candidates[0].id


def no(new_post, candidates):
    return None


def never(new_post, candidates):
    raise AssertionError("the AI should not be asked")


def add_club(number):
    handle = f"club{number}"
    sync_clubs([{"username": handle, "user_id": str(number), "full_name": f"Club {number}"}], "hunter")
    return Club.query.filter_by(instagram_handle=handle).one()


def scan(club, posts, judge=no):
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


def post(club, post_id, title="Cultural Night", start=NIGHT, location="HW 416", judge=yes):
    return scan(club, [(post_id, title, start, location)], judge)


def cards(**kwargs):
    return get_calendar_events(now=NOW, **kwargs)


def five_clubs(judge=yes, start=NIGHT):
    clubs = [add_club(n) for n in range(1, 6)]
    results = [post(club, str(number), start=start, judge=judge) for number, club in enumerate(clubs, 1)]
    return clubs, results


# five clubs, one event

def test_five_clubs_show_as_one_card_and_all_five_rows_are_kept(app):
    clubs, results = five_clubs()

    assert sum(r["ai_duplicate_checks"] for r in results) == 4  # 4 calls, not 10 pairs
    assert sum(r["ai_cohosts_found"] for r in results) == 4
    [card] = cards()
    assert [host["club_name"] for host in card["hosts"]] == [f"Club {n}" for n in range(1, 6)]
    assert len(card["posts"]) == 5
    assert Event.query.count() == 5
    assert {e.group_key for e in Event.query} == {"1"}  # named after the first post
    for club in clubs:  # any co-host filter finds it
        assert [c["event_id"] for c in cards(club_id=club.id)] == ["post:1"]


def test_rescanning_asks_nothing(app):
    clubs, _results = five_clubs()
    assert post(clubs[0], "1", judge=never)["ai_duplicate_checks"] == 0


def test_three_listings_where_one_has_no_time(app):
    post(add_club(1), "1")
    post(add_club(2), "2")
    post(add_club(3), "3", start=NIGHT.replace(hour=0))

    [card] = cards()
    assert card["start_time"] == "18:00" and len(card["hosts"]) == 3


def test_ai_outage_keeps_every_event(app):
    def down(new_post, candidates):
        raise ExtractionError("timeout")

    _clubs, results = five_clubs(judge=down)

    assert all(r["error"] is None for r in results)
    assert Event.query.count() == 5 and len(cards()) == 5


def test_one_failed_call_never_groups_that_post(app):
    def flaky(new_post, candidates):
        if new_post["club"] == "Club 5":
            raise ExtractionError("timeout")
        return candidates[0].id

    five_clubs(judge=flaky)

    assert sorted(len(card.get("hosts", [1])) for card in cards()) == [1, 4]


def test_the_ai_sees_the_new_post_and_who_posted_each_candidate(app):
    seen = []

    def spy(new_post, candidates):
        seen.append((new_post["club"], [c.club.name for c in candidates]))
        return None

    post(add_club(1), "1", judge=spy)
    post(add_club(2), "2", judge=spy)

    assert seen == [("Club 2", ["Club 1"])]


def test_a_busy_day_sends_at_most_eight_candidates_in_one_call(app):
    for number in range(1, 13):
        post(add_club(number), str(number), judge=no)
    sizes = []
    post(add_club(13), "13", judge=lambda new_post, candidates: sizes.append(len(candidates)))
    assert sizes == [8]


# the AI is only asked when the cheap rules allow it

def test_unrelated_events_at_the_same_time_cost_no_ai_call(app):
    post(add_club(1), "1", "Chess Tournament", location="HN 1001", judge=never)
    result = post(add_club(2), "2", "Salsa Social", location="HW 416", judge=never)
    assert result["ai_duplicate_checks"] == 0 and len(cards()) == 2


def test_same_name_at_a_different_time_is_never_asked(app):
    post(add_club(1), "1", judge=never)
    post(add_club(2), "2", start=NIGHT.replace(hour=12), judge=never)
    assert len(cards()) == 2


def test_another_colleges_events_are_never_candidates(app):
    other = College(key="other_test", name="Other College", seed_account="other_usg")
    db.session.add(other)
    db.session.flush()
    visitor = Club(college_id=other.id, name="Visiting Club", instagram_handle="visiting")
    db.session.add(visitor)
    db.session.commit()
    post(visitor, "1", judge=never)
    post(add_club(1), "2", judge=never)
    assert Event.query.filter(Event.group_key.isnot(None)).count() == 0


def test_a_cohosts_own_reminder_merges_into_its_post_and_the_card_stays_one(app):
    first, second = add_club(1), add_club(2)
    post(first, "1")
    post(second, "2")
    result = post(second, "3", location=None, judge=never)  # same title, free check catches it

    assert result["duplicate_events"] == 1
    [card] = cards()
    assert len(card["hosts"]) == 2


# fixing and keeping groups

def test_a_room_change_splits_a_group_without_asking_the_ai(app):
    post(add_club(1), "1")
    post(add_club(2), "2")

    Event.query.filter_by(post_id="2").one().location = "HN 1001"
    db.session.commit()

    assert len(cards()) == 2


def test_clearing_the_group_key_undoes_a_bad_match(app):
    post(add_club(1), "1")
    post(add_club(2), "2")

    Event.query.filter_by(post_id="2").one().group_key = None
    db.session.commit()

    assert len(cards()) == 2


def test_grouping_survives_archiving(app):
    post(add_club(1), "1")
    post(add_club(2), "2")
    later = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    assert archive_past_events(later) == 2

    [card] = get_calendar_events(now=later, include_recent=True)
    assert len(card["hosts"]) == 2


def test_upgrade_adds_the_columns_and_table_to_an_old_database_and_is_safe_to_rerun(app):
    for table in ("events", "archived_events"):
        db.session.execute(text(f"DROP INDEX ix_{table}_group_key"))
        db.session.execute(text(f"ALTER TABLE {table} DROP COLUMN group_key"))
    db.session.commit()
    EventCohost.__table__.drop(db.engine)

    assert upgrade() == ["created event_cohosts", "added events.group_key", "added archived_events.group_key"]
    assert upgrade() == []
    five_clubs()
    assert len(cards()) == 1


@pytest.mark.parametrize("answer", ['{"duplicate_of": "yes"}', '{"reason": "x"}', '{"duplicate_of": true}',
                                    '{"duplicate_of": 999}', "[]", "not json"])
def test_unusable_ai_answers_are_never_matches(app, monkeypatch, answer):
    club = add_club(1)
    post(club, "1", judge=never)
    monkeypatch.setattr(ai, "_ask_deepseek", lambda prompt_path, payload: answer)
    try:
        chosen = judge_same_event_with_deepseek({"title": "x", "club": "Club 2"}, Event.query.all())
    except ExtractionError:
        chosen = None
    assert chosen is None


# stats and saves

def test_stats_count_a_combined_event_once(app):
    five_clubs(start=LATER)
    post(add_club(6), "6", "Chess Tournament", start=LATER, location="HN 1001", judge=never)

    assert _build_stats()["upcoming_events"] == 2


def test_saves_follow_the_combined_card(app, monkeypatch):
    client = app.test_client()
    sign_in(client, monkeypatch)
    post(add_club(1), "1", start=LATER)
    first = Event.query.filter_by(post_id="1").one()
    client.post("/api/saved-events", json={"event_id": first.id}, headers=csrf_headers(client))
    post(add_club(2), "2", start=LATER)
    second = Event.query.filter_by(post_id="2").one()
    client.post("/api/saved-events", json={"event_id": second.id}, headers=csrf_headers(client))

    body = client.get("/api/saved-events").get_json()
    assert body["count"] == 1
    assert body["saved_events"][0]["calendar"]["event_id"] == "post:1"

    client.delete(f"/api/saved-events/{first.id}", headers=csrf_headers(client))
    assert SavedEvent.query.count() == 0


def test_a_save_on_the_second_post_shows_as_the_card_and_can_be_removed(app, monkeypatch):
    client = app.test_client()
    sign_in(client, monkeypatch)
    post(add_club(1), "1", start=LATER)
    post(add_club(2), "2", start=LATER)
    first, second = Event.query.order_by(Event.id).all()
    client.post("/api/saved-events", json={"event_id": second.id}, headers=csrf_headers(client))

    [saved] = client.get("/api/saved-events").get_json()["saved_events"]
    assert saved["calendar"]["id"] == first.id

    client.delete(f"/api/saved-events/{first.id}", headers=csrf_headers(client))
    assert SavedEvent.query.count() == 0


# collab posts and the post scan

def test_a_collab_post_adds_the_second_club_as_a_cohost(app):
    first, second = add_club(1), add_club(2)
    collab = [("99", "Quran Evening", NIGHT, "L61")]
    scan(first, collab)
    scan(second, collab)
    scan(second, collab)  # running it again changes nothing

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
    collab = [("99", "Quran Evening", NIGHT, "L61")]
    scan(visitor, collab)
    assert cards() == []

    scan(hunter, collab)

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
        judge=yes,
    )
    assert result["duplicate_events"] == 0 and Event.query.count() == 2


def test_fencing_countdown_post_is_merged_into_the_homecoming_event(app):
    start = datetime(2026, 12, 4, 19, 0)
    result = scan(add_club(1), [
        ("1", "Fencing Hawks at Homecoming", start, "B4 Gym"),
        ("2", "Fencing Club Meeting", start, "B4 Gym"),
    ], judge=yes)

    assert result["duplicate_events"] == 1
    [card] = cards()
    assert card["event_name"] == "Fencing Hawks at Homecoming"
