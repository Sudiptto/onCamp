"""Event changes as a student would see them: the whole scan runs, then the card is read back from the API.

The rules on their own are in test_event_changes.py. The helpers and the fake AI come from test_event_changes_db.py.
"""

from datetime import datetime, timedelta

import pytest

from app.extensions import db
from app.models import Event
from app.services.calendar_events import get_calendar_events
from app.services.event_archive import archive_past_events
from jobs.tests.test_event_changes_db import (  # noqa: F401 (app is a fixture)
    ANNOUNCE, MOVED, NIGHT, NOW, add_club, announce, app, never, post_about, reads, scan,
)

SAME = {"is_event": True, "title": "Cultural Night", "start_time": NIGHT, "location": "HW 416"}


def card():
    cards = get_calendar_events(now=NOW)
    assert len(cards) == 1, [c["event_name"] for c in cards]
    return cards[0]


def move(club, start=MOVED, post_id="2", caption="Cultural Night has been rescheduled!", **fields):
    return post_about(club, caption, post_id=post_id, is_event=True, start_time=start, change="rescheduled", **fields)


def cancel(club, post_id="2"):
    return post_about(club, "Cultural Night is cancelled", post_id=post_id, start_time=NIGHT, change="cancelled")


def shared_event(food=False):
    first, second = add_club(1), add_club(2)
    announce(first, post_id="1", food=food)
    announce(second, post_id="2", food=food)
    for event in Event.query:
        event.group_key = "1"
    db.session.commit()
    return first, second


# one club changes its own event

def test_the_note_says_exactly_what_changed(app):
    club = add_club(1)
    announce(club)
    move(club, location="HN 118")

    note = card()["status_note"]
    assert note.startswith("This event has changed.")
    assert "Date: Fri, Dec 4 → Sat, Dec 5." in note
    assert "Time: 6:00 PM → 7:00 PM." in note
    assert "Location: HW 416 → HN 118." in note
    assert note.endswith("https://www.instagram.com/p/C2/")


def test_the_note_leaves_out_what_did_not_change(app):
    club = add_club(1)
    announce(club)
    post_about(club, "Cultural Night moved to HN 118", is_event=True, location="HN 118", change="location_changed")

    note = card()["status_note"]
    assert "Location: HW 416 → HN 118." in note
    assert "Date:" not in note and "Time:" not in note


def test_a_new_date_without_a_time_keeps_the_time(app):
    club = add_club(1)
    announce(club)
    Event.query.one().end_time = NIGHT + timedelta(hours=2)
    db.session.commit()

    move(club, start=datetime(2026, 12, 5))

    event = Event.query.one()
    assert (event.start_time, event.end_time) == (datetime(2026, 12, 5, 18), datetime(2026, 12, 5, 20))
    # at 9am campus time on the new day it's still upcoming
    assert archive_past_events(now=datetime(2026, 12, 5, 14, 0)) == 0


def test_a_small_edit_to_the_old_post_does_not_undo_a_reschedule(app):
    club = add_club(1)
    announce(club)
    move(club)
    fixed_typo = ANNOUNCE + " see you there!"

    scan(club, [("2", "Cultural Night has been rescheduled!", 60), ("1", fixed_typo, 0)], {fixed_typo: SAME})

    assert Event.query.one().start_time == MOVED


def test_a_second_post_about_the_same_move_keeps_the_original_details(app):
    club = add_club(1)
    announce(club)
    move(club)
    before = card()["status_note"]
    move(club, post_id="3", caption="Reminder: Cultural Night was rescheduled!")

    assert "Fri, Dec 4 → Sat, Dec 5" in card()["status_note"]
    assert card()["status_note"] == before


def test_two_moves_show_the_first_date_and_the_latest(app):
    club = add_club(1)
    announce(club)
    move(club)
    move(club, start=datetime(2026, 12, 9, 18), post_id="3", caption="Cultural Night was rescheduled again")

    assert "Date: Fri, Dec 4 → Wed, Dec 9." in card()["status_note"]
    assert "Time:" not in card()["status_note"]


def test_a_reminder_with_a_new_room_updates_the_room(app):
    club = add_club(1)
    announce(club)
    post_about(club, "Cultural Night tonight in HN 118!", is_event=True, start_time=NIGHT, location="HN 118")

    assert card()["location"] == "HN 118"
    assert "HW 416 → HN 118" in card()["status_note"]


def test_a_reminder_with_the_same_room_written_differently_is_not_a_change(app):
    club = add_club(1)
    announce(club)
    post_about(club, "Cultural Night tonight!", is_event=True, start_time=NIGHT, location="Hunter West 416")

    assert (card()["status"], card()["location"]) == ("active", "HW 416")


def test_cancelling_one_event_while_naming_another_only_cancels_the_first(app):
    club = add_club(1)
    announce(club)
    other = "General Meeting at HN 118"
    scan(club, [("5", other, 5)], {other: {**SAME, "title": "General Meeting", "location": "HN 118"}})

    post_about(club, "Cultural Night is cancelled but the General Meeting is still happening",
               post_id="6", start_time=NIGHT, change="cancelled")

    assert {e.title: e.status for e in Event.query} == {"Cultural Night": "cancelled", "General Meeting": "active"}


@pytest.mark.parametrize("caption", [
    "Cultural Night is pushed back to Saturday 7pm", "Cultural Night is delayed to Saturday 7pm",
    "Date change! Cultural Night is Saturday 7pm", "Room change for Cultural Night, and it's Saturday 7pm",
])
def test_other_ways_clubs_say_it_moved(app, caption):
    club = add_club(1)
    announce(club)
    move(club, caption=caption)

    assert (Event.query.one().status, Event.query.one().start_time) == ("changed", MOVED)


def test_postponed_with_no_new_date_only_asks_to_check(app):
    club = add_club(1)
    announce(club)
    move(club, start=None, caption="Cultural Night is postponed, new date TBD")

    assert (card()["status"], card()["date"]) == ("needs_confirmation", "2026-12-04")


def test_clearing_a_question_keeps_the_note_about_an_earlier_change(app):
    club = add_club(1)
    announce(club)
    move(club)
    changed = card()["status_note"]
    post_about(club, "Cultural Night might be postponed", post_id="3")
    assert card()["status"] == "needs_confirmation"
    post_about(club, "Cultural Night, see you Saturday!", post_id="4", is_event=True, start_time=MOVED)

    assert (card()["status"], card()["status_note"]) == ("changed", changed)


# reversals

def test_moving_back_to_the_original_date_clears_the_notice(app):
    club = add_club(1)
    announce(club)
    move(club)
    move(club, start=NIGHT, post_id="3", caption="Cultural Night moved to Friday again, original plan!")

    assert (card()["status"], card()["status_note"], card()["date"]) == ("active", None, "2026-12-04")


@pytest.mark.parametrize("caption", [
    "Cultural Night is back on!",
    "Ignore our last post saying it was cancelled, Cultural Night is happening as planned",
    "Cultural Night is NOT cancelled, still happening!",
])
@pytest.mark.parametrize("dated", [True, False])
def test_a_cancelled_event_that_is_back_on_comes_back(app, caption, dated):
    club = add_club(1)
    announce(club)
    cancel(club)
    post_about(club, caption, post_id="3", is_event=True, start_time=NIGHT if dated else None)

    assert card()["status"] == "changed"
    assert "back on" in card()["status_note"]


def test_back_on_campus_does_not_bring_a_cancelled_event_back(app):
    club = add_club(1)
    announce(club)
    cancel(club)
    post_about(club, "We're back on campus next week! RIP Cultural Night", post_id="3")

    assert card()["status"] == "cancelled"


# food

@pytest.mark.parametrize("caption", [
    "Sorry, we ran out of pizza for Cultural Night", "Cultural Night will no longer have free food",
    "Heads up: there won't be food at Cultural Night", "No more snacks at Cultural Night, they're all gone",
    "We are all out of pizza at Cultural Night",
])
def test_when_the_food_is_gone_the_tag_goes_and_the_note_says_so(app, caption):
    club = add_club(1)
    announce(club, food=True)
    assert card()["free_food"]
    post_about(club, caption)

    assert (card()["free_food"], card()["status"]) == (False, "changed")
    assert "Free food: no longer offered." in card()["status_note"]


@pytest.mark.parametrize("caption", [
    "Come to Cultural Night before we run out of pizza!", "No food or drinks allowed in the theater at Cultural Night",
    "Cultural Night: free snacks while supplies last",
])
def test_captions_that_only_sound_like_the_food_is_gone(app, caption):
    club = add_club(1)
    announce(club, food=True)
    post_about(club, caption)

    assert (card()["free_food"], card()["status"]) == (True, "active")


def test_food_coming_back_clears_the_note(app):
    club = add_club(1)
    announce(club, food=True)
    post_about(club, "Cultural Night will no longer have free food")
    post_about(club, "Pizza is confirmed for Cultural Night!", post_id="3", is_event=True, start_time=NIGHT, has_free_food=True)

    assert (card()["free_food"], card()["status"], card()["status_note"]) == (True, "active", None)


def test_editing_the_post_to_say_there_is_no_food_counts(app):
    club = add_club(1)
    announce(club, food=True)
    edited = ANNOUNCE + ". UPDATE: we will no longer have free food"
    scan(club, [("1", edited, 0)], {edited: SAME})

    assert not card()["free_food"]


# several clubs on one event

@pytest.mark.parametrize("who", [0, 1], ids=["first club", "co-host"])
def test_either_host_moving_a_shared_event_moves_the_one_card(app, who):
    clubs = shared_event()
    move(clubs[who], post_id="9")

    assert (card()["status"], card()["start_datetime"]) == ("changed", MOVED.isoformat())
    assert "Fri, Dec 4 → Sat, Dec 5" in card()["status_note"]
    assert len(card()["hosts"]) == 2


def test_an_edited_post_moves_every_host_together(app):
    first, _second = shared_event()
    edited = "Cultural Night, now Dec 5 at 7pm"
    scan(first, [("1", edited, 0)], {edited: {**SAME, "start_time": MOVED}})

    assert {e.start_time for e in Event.query} == {MOVED}
    assert card()["start_datetime"] == MOVED.isoformat()


def test_food_gone_at_a_shared_event_drops_the_tag(app):
    _first, second = shared_event(food=True)
    post_about(second, "Cultural Night will no longer have free food", post_id="9")

    assert not card()["free_food"]


def test_a_shared_event_is_cancelled_once_every_host_says_so(app):
    first, second = shared_event()
    cancel(second, post_id="9")
    assert card()["status"] == "needs_confirmation"
    assert "cancelled" in card()["status_note"]

    cancel(first, post_id="8")
    assert card()["status"] == "cancelled"


def test_a_shared_move_that_would_collide_moves_nobody(app):
    first, second = shared_event()
    # the co-host already has its own event with that name on the new day
    announce(second, start=MOVED, post_id="7")
    move(first, post_id="9")

    moved = [e for e in Event.query if e.post_id in ("1", "2")]
    assert {(e.start_time, e.status) for e in moved} == {(NIGHT, "needs_confirmation")}


# cost

def test_nothing_new_costs_no_ai_call(app):
    club = add_club(1)
    announce(club)
    move(club)
    page = [("2", "Cultural Night has been rescheduled!", 60), ("1", ANNOUNCE, 0)]

    for _ in range(5):
        assert scan(club, page, extractor=never)["caption_rechecks"] == 0


def test_one_edit_costs_one_ai_call_once(app):
    club = add_club(1)
    announce(club)
    edited, calls = ANNOUNCE + " bring a friend", []

    def counting(*args):
        calls.append(args[0])
        return reads({edited: SAME})(*args)

    for _ in range(3):
        scan(club, [("1", edited, 0)], extractor=counting)
    assert calls == [edited]


def test_an_event_saved_before_this_feature_can_still_be_noticed_missing(app):
    club = add_club(1)
    announce(club)
    event = Event.query.one()
    event.posted_at = event.caption_hash = None
    db.session.commit()

    scan(club, [("1", ANNOUNCE, 0)], extractor=never)
    for _ in range(2):
        scan(club, [("4", "hello", 90), ("0", "an older post", -60)])

    assert card()["status"] == "needs_confirmation"
