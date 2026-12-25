"""Cancelled, moved and edited events with a real database: the scan, the API, stats and archiving.

The AI is faked here, `reads` says what it would pull out of each caption. The rules without a database are in
test_event_changes.py.
"""

import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from add_event_status import upgrade
from app import create_app
from app.api.stats import _build_stats
from app.extensions import db
from app.models import ArchivedEvent, Club, Event, EventCohost
from app.services.calendar_events import get_calendar_events
from app.services.event_archive import archive_past_events
from jobs.post_extraction.ai import ExtractionError
from jobs.post_extraction.club_posts import process_club_posts
from seed_colleges import seed_colleges
from sync_clubs import sync_clubs

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
NIGHT = datetime(2026, 12, 4, 18, 0)
MOVED = datetime(2026, 12, 5, 19, 0)
LATER = datetime(2030, 3, 4, 18, 0)
T0 = int(datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc).timestamp())
ANNOUNCE = "Cultural Night at HW 416"


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("EVENT_CHANGE_MODE", "live")
    app = create_app({
        "SQLALCHEMY_DATABASE_URI": "sqlite://", "TESTING": True, "SECRET_KEY": "test-secret-key",
        "RATELIMIT_ENABLED": False, "EVENTS_CACHE_SECONDS": 0,
        "GOOGLE_CLIENT_ID": "test-client-id.apps.googleusercontent.com",
    })
    with app.app_context():
        seed_colleges()
        yield app


def add_club(number):
    handle = f"club{number}"
    sync_clubs([{"username": handle, "user_id": str(number), "full_name": f"Club {number}"}], "hunter")
    return Club.query.filter_by(instagram_handle=handle).one()


def feed(*posts):
    """posts are (post id, caption, minutes after T0), newest first like the real page"""
    return {"items": [
        {"pk": post_id, "code": f"C{post_id}", "taken_at": T0 + minutes * 60, "caption": {"text": caption}}
        for post_id, caption, minutes in posts
    ]}


def reads(by_caption):
    """The fake AI. Captions it doesn't know are not events."""
    def extractor(caption, posted_at, club_name, college_name):
        return {
            "is_event": False, "title": None, "description": None, "start_time": None, "end_time": None,
            "location": None, "has_free_food": False, "change": "none", **by_caption.get(caption, {}),
        }
    return extractor


def scan(club, posts, by_caption=None, extractor=None):
    return process_club_posts(club, feed(*posts), 12, extractor=extractor or reads(by_caption or {}), now=NOW)


def announce(club, start=NIGHT, post_id="1", food=False):
    fields = {"is_event": True, "title": "Cultural Night", "start_time": start, "location": "HW 416", "has_free_food": food}
    return scan(club, [(post_id, ANNOUNCE, 0)], {ANNOUNCE: fields})


def post_about(club, caption, post_id="2", **fields):
    # a later post from the club, `fields` is what the AI reads out of it
    return scan(club, [(post_id, caption, 60)], {caption: {"title": "Cultural Night", **fields}})


def never(*args):
    raise AssertionError("the AI should not be asked")


# cancellations

def test_a_cancellation_post_marks_the_event_and_does_not_add_one(app):
    club = add_club(1)
    announce(club)

    result = post_about(club, "Cultural Night is cancelled, sorry!", start_time=NIGHT, change="cancelled")

    event = Event.query.one()
    assert event.status == "cancelled" and "cancelled" in event.status_note
    assert (result["events_cancelled"], result["change_posts"], result["not_events"]) == (1, 1, 0)
    assert result["error"] is None


def test_the_ai_alone_only_asks_users_to_check(app):
    club = add_club(1)
    announce(club)

    result = post_about(club, "Cultural Night: we won't be meeting this Friday", start_time=NIGHT, change="cancelled")

    assert Event.query.one().status == "needs_confirmation"
    assert (result["events_cancelled"], result["events_flagged"]) == (0, 1)


def test_the_words_alone_flag_the_event_but_the_post_is_still_read_normally(app):
    club = add_club(1)
    announce(club)

    result = post_about(club, "Cultural Night was cancelled last year, see you Friday!")

    assert Event.query.one().status == "needs_confirmation"
    assert (result["change_posts"], result["not_events"]) == (0, 1)


def test_not_cancelled_changes_nothing(app):
    club = add_club(1)
    announce(club)

    post_about(club, "Cultural Night is NOT cancelled, see you there", start_time=NIGHT)

    assert Event.query.one().status == "active"


def test_a_cancellation_in_the_same_scan_as_the_post_it_cancels(app):
    club = add_club(1)
    cancel = "Cultural Night is cancelled"
    details = {
        ANNOUNCE: {"is_event": True, "title": "Cultural Night", "start_time": NIGHT, "location": "HW 416"},
        cancel: {"title": "Cultural Night", "start_time": NIGHT, "change": "cancelled"},
    }

    result = scan(club, [("2", cancel, 60), ("1", ANNOUNCE, 0)], details)

    assert Event.query.one().status == "cancelled"
    assert result["events_cancelled"] == 1


def test_a_cancelled_event_stays_visible_but_has_no_free_food(app):
    club = add_club(1)
    announce(club, food=True)
    post_about(club, "Cultural Night is cancelled", start_time=NIGHT, change="cancelled")

    [card] = get_calendar_events(now=NOW)
    assert card["status"] == "cancelled" and card["free_food"] is False


def test_cancelled_events_are_not_counted_in_the_stats(app):
    club = add_club(1)
    announce(club, start=LATER)
    assert _build_stats()["upcoming_events"] == 1

    post_about(club, "Cultural Night is cancelled", start_time=LATER, change="cancelled")

    assert _build_stats()["upcoming_events"] == 0


def test_a_cancelled_event_is_archived_as_cancelled(app):
    club = add_club(1)
    announce(club)
    post_about(club, "Cultural Night is cancelled", start_time=NIGHT, change="cancelled")

    assert archive_past_events(datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)) == 1
    assert ArchivedEvent.query.one().status == "cancelled"


def test_shadow_mode_only_logs(app, monkeypatch):
    monkeypatch.setenv("EVENT_CHANGE_MODE", "shadow")
    club = add_club(1)
    announce(club)

    result = post_about(club, "Cultural Night is cancelled", start_time=NIGHT, change="cancelled")

    assert Event.query.one().status == "active"
    assert (result["events_cancelled"], result["change_posts"]) == (0, 0)


def test_off_mode_does_nothing(app, monkeypatch):
    monkeypatch.setenv("EVENT_CHANGE_MODE", "off")
    club = add_club(1)
    announce(club)

    post_about(club, "Cultural Night is cancelled", start_time=NIGHT, change="cancelled")

    assert Event.query.one().status == "active"


# shared events

def test_a_co_host_cannot_cancel_it_alone(app):
    first, second = add_club(1), add_club(2)
    announce(first)
    db.session.add(EventCohost(post_id="1", club_id=second.id))
    db.session.commit()

    result = post_about(second, "Cultural Night is cancelled", post_id="9", start_time=NIGHT, change="cancelled")

    assert Event.query.one().status == "needs_confirmation"
    assert result["events_flagged"] == 1


def test_a_change_to_one_post_in_a_group_flags_the_whole_group(app):
    first, second = add_club(1), add_club(2)
    announce(first, post_id="1")
    announce(second, post_id="2")
    for event in Event.query:
        event.group_key = "1"
    db.session.commit()

    post_about(second, "Cultural Night is cancelled", post_id="9", start_time=NIGHT, change="cancelled")

    # the club that posted it cancels its own row, the site shows one card that asks people to check
    assert {event.club_id: event.status for event in Event.query} == {
        first.id: "needs_confirmation", second.id: "cancelled",
    }
    assert [card["status"] for card in get_calendar_events(now=NOW)] == ["needs_confirmation"]


# moves

def test_a_reschedule_updates_the_event_instead_of_adding_a_second(app):
    club = add_club(1)
    announce(club)

    post_about(club, "Cultural Night has been rescheduled to Dec 5 at 7pm", is_event=True, start_time=MOVED, change="rescheduled")

    event = Event.query.one()
    assert (event.start_time, event.status) == (MOVED, "changed")
    assert json.loads(event.previous_values)["start_time"] == NIGHT.isoformat()


def test_a_room_change_updates_the_location(app):
    club = add_club(1)
    announce(club)

    post_about(club, "Cultural Night moved to HN 118", is_event=True, location="HN 118", change="location_changed")

    event = Event.query.one()
    assert (event.location, event.start_time, event.status) == ("HN 118", NIGHT, "changed")


def test_a_reschedule_into_the_past_is_only_flagged(app):
    club = add_club(1)
    announce(club)

    post_about(club, "Cultural Night has been rescheduled", is_event=True, start_time=datetime(2026, 11, 1, 18, 0),
               change="rescheduled")

    event = Event.query.one()
    assert (event.start_time, event.status) == (NIGHT, "needs_confirmation")


def test_a_reminder_clears_a_question_but_leaves_other_statuses(app):
    club = add_club(1)
    announce(club)
    post_about(club, "Cultural Night: we won't be meeting", post_id="2", start_time=NIGHT, change="cancelled")
    assert Event.query.one().status == "needs_confirmation"

    reminder = "Cultural Night tonight at HW 416!"
    result = post_about(club, reminder, post_id="3", is_event=True, start_time=NIGHT, location="HW 416")

    assert Event.query.one().status == "active"
    assert result["duplicate_events"] == 1


# edited captions

def test_an_unchanged_caption_never_calls_the_ai(app):
    club = add_club(1)
    announce(club)

    result = scan(club, [("1", ANNOUNCE, 0)], extractor=never)

    assert result["caption_rechecks"] == 0


def test_an_edited_caption_that_changes_nothing_is_read_once_and_left_alone(app):
    club = add_club(1)
    announce(club)
    edited = ANNOUNCE + ", doors open at 5"
    fields = {edited: {"is_event": True, "title": "Cultural Night", "start_time": NIGHT, "location": "HW 416"}}

    result = scan(club, [("1", edited, 0)], fields)

    event = Event.query.one()
    assert (result["caption_rechecks"], event.status) == (1, "active")
    # the new caption is the baseline now, so the same one again costs nothing
    assert scan(club, [("1", edited, 0)], extractor=never)["caption_rechecks"] == 0


def test_an_edit_that_moves_the_date_updates_the_event(app):
    club = add_club(1)
    announce(club)
    edited = "Cultural Night, now Dec 5 at 7pm, HW 416"
    fields = {edited: {"is_event": True, "title": "Cultural Night", "start_time": MOVED, "location": "HW 416"}}

    scan(club, [("1", edited, 0)], fields)

    event = Event.query.one()
    assert (event.start_time, event.status) == (MOVED, "changed")


def test_a_failed_reread_is_tried_again_next_scan(app):
    club = add_club(1)
    announce(club)
    edited = ANNOUNCE + ", doors open at 5"

    def down(*args):
        raise ExtractionError("timeout")

    before = Event.query.one().caption_hash
    result = scan(club, [("1", edited, 0)], extractor=down)

    assert result["caption_rechecks"] == 0 and Event.query.one().caption_hash == before
    fields = {edited: {"is_event": True, "title": "Cultural Night", "start_time": NIGHT, "location": "HW 416"}}
    assert scan(club, [("1", edited, 0)], fields)["caption_rechecks"] == 1


# posts that vanish

def test_a_post_missing_twice_gets_a_notice_and_one_miss_does_not(app):
    club = add_club(1)
    announce(club)
    page = [("2", "hello", 60), ("0", "an older post", -60)]  # covers the event post's time, but doesn't have it

    scan(club, page)
    assert (Event.query.one().missed_checks, Event.query.one().status) == (1, "active")

    scan(club, page)
    event = Event.query.one()
    assert (event.missed_checks, event.status) == (2, "needs_confirmation")
    assert "on their page" in event.status_note


def test_a_post_that_comes_back_resets_the_count(app):
    club = add_club(1)
    announce(club)
    scan(club, [("2", "hello", 60), ("0", "an older post", -60)])
    assert Event.query.one().missed_checks == 1

    scan(club, [("2", "hello", 60), ("1", ANNOUNCE, 0), ("0", "an older post", -60)])

    assert Event.query.one().missed_checks == 0


def test_a_page_that_starts_after_the_post_says_nothing_about_it(app):
    club = add_club(1)
    announce(club)

    for _ in range(3):
        scan(club, [("2", "hello", 60), ("3", "hello again", 90)])

    event = Event.query.one()
    assert (event.missed_checks, event.status) == (0, "active")


def test_an_empty_page_changes_nothing(app):
    club = add_club(1)
    announce(club)

    for _ in range(3):
        process_club_posts(club, {"items": []}, 12, extractor=never, now=NOW)

    event = Event.query.one()
    assert (event.missed_checks, event.status) == (0, "active")


# old databases

def test_upgrade_adds_the_columns_to_an_old_database_and_is_safe_to_rerun(app):
    for column in ("status", "status_note", "previous_values", "caption_hash", "posted_at", "missed_checks"):
        db.session.execute(text(f"ALTER TABLE events DROP COLUMN {column}"))
    db.session.execute(text("ALTER TABLE archived_events DROP COLUMN status"))
    db.session.commit()

    assert upgrade() == [
        "added events.status", "added events.status_note", "added events.previous_values",
        "added events.caption_hash", "added events.posted_at", "added events.missed_checks",
        "added archived_events.status",
    ]
    assert upgrade() == []
    announce(add_club(1))
    assert Event.query.one().status == "active"



# cancelled events coming back

def test_a_new_announcement_turns_a_cancellation_into_a_question(app):
    club = add_club(1)
    announce(club)
    post_about(club, "Cultural Night is cancelled", post_id="2", start_time=NIGHT, change="cancelled")
    assert Event.query.one().status == "cancelled"

    result = post_about(club, "Cultural Night at HW 416, see you there!", post_id="3", is_event=True,
                        start_time=NIGHT, location="HW 416")

    assert (Event.query.one().status, result["duplicate_events"]) == ("needs_confirmation", 1)


def test_a_reschedule_after_a_cancellation_brings_the_event_back(app):
    club = add_club(1)
    announce(club)
    post_about(club, "Cultural Night is cancelled", post_id="2", start_time=NIGHT, change="cancelled")

    result = post_about(club, "Cultural Night has been rescheduled to Dec 5 at 7pm", post_id="3", is_event=True,
                        start_time=MOVED, change="rescheduled")

    event = Event.query.one()
    assert (event.status, event.start_time, event.location) == ("changed", MOVED, "HW 416")
    assert result["change_posts"] == 1


def test_cancel_then_reschedule_in_one_scan_leaves_one_event(app):
    club = add_club(1)
    cancel = "Cultural Night is cancelled"
    resched = "Cultural Night has been rescheduled to Dec 5 at 7pm"
    details = {
        ANNOUNCE: {"is_event": True, "title": "Cultural Night", "start_time": NIGHT, "location": "HW 416"},
        cancel: {"title": "Cultural Night", "start_time": NIGHT, "change": "cancelled"},
        resched: {"is_event": True, "title": "Cultural Night", "start_time": MOVED, "change": "rescheduled"},
    }

    scan(club, [("3", resched, 120), ("2", cancel, 60), ("1", ANNOUNCE, 0)], details)

    event = Event.query.one()
    assert (event.status, event.start_time, event.location) == ("changed", MOVED, "HW 416")


def test_a_missing_post_that_comes_back_clears_its_notice(app):
    club = add_club(1)
    announce(club)
    page = [("2", "hello", 60), ("0", "an older post", -60)]
    scan(club, page)
    scan(club, page)
    assert Event.query.one().status == "needs_confirmation"

    scan(club, [("2", "hello", 60), ("1", ANNOUNCE, 0), ("0", "an older post", -60)])

    event = Event.query.one()
    assert (event.status, event.status_note, event.missed_checks) == ("active", None, 0)


def test_shadow_mode_leaves_an_edit_for_live_mode_to_apply(app, monkeypatch):
    monkeypatch.setenv("EVENT_CHANGE_MODE", "shadow")
    club = add_club(1)
    announce(club)
    before = Event.query.one().caption_hash
    edited = "Cultural Night, now Dec 5 at 7pm, HW 416"
    fields = {edited: {"is_event": True, "title": "Cultural Night", "start_time": MOVED, "location": "HW 416"}}

    scan(club, [("1", edited, 0)], fields)

    event = Event.query.one()
    assert (event.caption_hash, event.status, event.start_time) == (before, "active", NIGHT)

    monkeypatch.setenv("EVENT_CHANGE_MODE", "live")
    scan(club, [("1", edited, 0)], fields)

    event = Event.query.one()
    assert (event.start_time, event.status) == (MOVED, "changed")


def test_a_missing_post_does_not_overwrite_a_change_notice(app):
    club = add_club(1)
    announce(club)
    post_about(club, "Cultural Night has been rescheduled to Dec 5 at 7pm", is_event=True,
               start_time=MOVED, change="rescheduled")
    assert Event.query.one().status == "changed"
    page = [("3", "hello", 120), ("0", "an older post", -60)]

    scan(club, page)
    scan(club, page)

    event = Event.query.one()
    assert event.status == "changed" and "isn't on their page" not in event.status_note



# shared events: the other host speaks after the cancelling one

def test_the_other_host_confirming_afterwards_clears_the_question(app):
    first, second = add_club(1), add_club(2)
    announce(first)
    db.session.add(EventCohost(post_id="1", club_id=second.id))
    db.session.commit()
    post_about(second, "Cultural Night is cancelled", post_id="9", start_time=NIGHT, change="cancelled")
    assert Event.query.one().status == "needs_confirmation"

    post_about(first, "Cultural Night tonight at HW 416!", post_id="3", is_event=True,
               start_time=NIGHT, location="HW 416")

    assert Event.query.one().status == "active"


def test_the_other_host_confirming_first_does_not_stop_a_later_cancellation_question(app):
    first, second = add_club(1), add_club(2)
    announce(first)
    db.session.add(EventCohost(post_id="1", club_id=second.id))
    db.session.commit()
    post_about(first, "Cultural Night tonight at HW 416!", post_id="3", is_event=True,
               start_time=NIGHT, location="HW 416")
    assert Event.query.one().status == "active"

    post_about(second, "Cultural Night is cancelled", post_id="9", start_time=NIGHT, change="cancelled")

    assert Event.query.one().status == "needs_confirmation"


# same title on different days

def test_an_undated_cancellation_flags_every_event_with_that_title_and_cancels_none(app):
    club = add_club(1)
    announce(club, start=NIGHT, post_id="1")
    announce(club, start=MOVED, post_id="2")

    post_about(club, "Cultural Night is cancelled", post_id="3", change="cancelled")

    assert {event.status for event in Event.query} == {"needs_confirmation"}


def test_a_dated_cancellation_only_cancels_that_day(app):
    club = add_club(1)
    announce(club, start=NIGHT, post_id="1")
    announce(club, start=MOVED, post_id="2")

    post_about(club, "Cultural Night is cancelled", post_id="3", start_time=MOVED, change="cancelled")

    assert {event.start_time.day: event.status for event in Event.query} == {4: "active", 5: "cancelled"}


# known limit: a recap that mentions a move gives a notice, never a cancellation

def test_a_recap_that_mentions_a_move_only_gives_a_notice(app):
    club = add_club(1)
    announce(club)

    scan(club, [("2", "Thanks for coming to Cultural Night! We moved to a new room for next week.", 60)])

    assert Event.query.one().status == "needs_confirmation"


def test_an_edited_caption_on_a_cancelled_event_is_left_alone(app):
    club = add_club(1)
    announce(club)
    post_about(club, "Cultural Night is cancelled", post_id="2", start_time=NIGHT, change="cancelled")
    edited = ANNOUNCE + ", doors open at 5"

    result = scan(club, [("2", "Cultural Night is cancelled", 60), ("1", edited, 0)], extractor=never)

    assert (Event.query.one().status, result["caption_rechecks"]) == ("cancelled", 0)


def test_a_cancelled_event_is_not_flagged_when_its_post_goes_missing(app):
    club = add_club(1)
    announce(club)
    post_about(club, "Cultural Night is cancelled", post_id="2", start_time=NIGHT, change="cancelled")
    page = [("3", "hello", 120), ("0", "an older post", -60)]

    scan(club, page)
    scan(club, page)

    event = Event.query.one()
    assert (event.status, event.missed_checks) == ("cancelled", 0)
