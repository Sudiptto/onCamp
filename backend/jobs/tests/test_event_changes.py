"""Rules for cancelled, moved and edited events, no database or AI needed.

Main rule: a wrong "cancelled" hides a real event, a wrong notice is just a notice. So cancelling takes the AI and the
words agreeing, and anything less only flags. The scan itself is in test_event_changes_db.py.
"""

import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from app.services.event_changes import (
    ACTIVE,
    CANCELLED,
    CHANGED,
    NEEDS_CONFIRMATION,
    apply_plan,
    caption_fingerprint,
    change_mode,
    change_words,
    clear_flag,
    edit_changes,
    pick_targets,
    plan_change,
)
from app.services.event_matching import card_status

NIGHT = datetime(2026, 12, 4, 18, 0)
LATER_NIGHT = datetime(2026, 12, 5, 19, 0)


def event(title="Cultural Night", club_id=1, start=NIGHT, end=None, location="HW 416", group_key=None, status=ACTIVE):
    return SimpleNamespace(
        title=title, club_id=club_id, start_time=start, end_time=end, location=location, group_key=group_key,
        status=status, status_note=None, previous_values=None, is_free_food=False,
        source_url="https://www.instagram.com/p/first/",
    )


# words

def test_cancel_and_move_words():
    for caption in ("Cultural Night is cancelled", "so sorry, canceled!", "Event called off due to rain",
                    "Cancellation notice for tonight"):
        assert change_words(caption) == "cancelled", caption
    for caption in ("Cultural Night is postponed", "Now rescheduled for Friday", "We moved to HN 118",
                    "NEW LOCATION: HN 118"):
        assert change_words(caption) == "moved", caption


def test_negated_and_unrelated_captions_have_no_words():
    for caption in ("Still on, not cancelled!", "This is NOT canceled", "it isn't cancelled", "it isn\u2019t postponed",
                    "rain or shine", "Come hang out", "", None):
        assert change_words(caption) is None, caption


def test_cancel_wins_when_a_caption_has_both():
    assert change_words("Cancelled, will be rescheduled soon") == "cancelled"


def test_fingerprint_ignores_hashtags_and_spacing_but_not_words():
    base = caption_fingerprint("Cultural Night at HW 416 #hunter #culture")
    assert caption_fingerprint("cultural  night at hw 416\n#newtag") == base
    assert caption_fingerprint("Cultural Night at HN 118 #hunter") != base


def test_change_mode_defaults_to_shadow(monkeypatch):
    monkeypatch.delenv("EVENT_CHANGE_MODE", raising=False)
    assert change_mode() == "shadow"
    for value, expected in (("live", "live"), (" OFF ", "off"), ("typo", "shadow")):
        monkeypatch.setenv("EVENT_CHANGE_MODE", value)
        assert change_mode() == expected


# which event

def test_targets_match_by_ai_title_or_by_title_in_the_caption():
    night, tabling = event(), event("Tabling")
    assert pick_targets([night, tabling], "cultural night", "x") == [night]
    assert pick_targets([night, tabling], None, "Update: Cultural Night is off") == [night]
    assert pick_targets([night, tabling], None, "see you at the fair") == []


def test_session_suffix_does_not_hide_the_title():
    assert pick_targets([event("Tabling (11 AM)")], "Tabling", "x")


def test_a_very_short_title_is_not_found_inside_a_caption():
    assert pick_targets([event("Gm")], None, "gm everyone, our gm is cancelled") == []


def test_a_cancellation_can_be_narrowed_to_its_day():
    friday, saturday = event(start=NIGHT), event(start=LATER_NIGHT)
    assert pick_targets([friday, saturday], "Cultural Night", "x", date(2026, 12, 5)) == [saturday]
    assert pick_targets([friday, saturday], "Cultural Night", "x", date(2026, 12, 9)) == []


# the plan

def test_cancelled_needs_the_ai_and_the_words_and_one_event():
    target = event()
    assert plan_change(1, "cancelled", "cancelled", [target]).status == CANCELLED
    assert plan_change(1, "cancelled", None, [target]).status == NEEDS_CONFIRMATION
    assert plan_change(1, "none", "cancelled", [target]).status == NEEDS_CONFIRMATION
    assert plan_change(1, "cancelled", "cancelled", [target, event()]).status == NEEDS_CONFIRMATION


def test_nothing_to_do_without_a_signal_or_an_event():
    assert plan_change(1, "none", None, [event()]) is None
    assert plan_change(1, "cancelled", "cancelled", []) is None


def test_one_club_cannot_cancel_a_shared_event():
    assert plan_change(2, "cancelled", "cancelled", [event(club_id=1)]).status == NEEDS_CONFIRMATION
    mine, theirs = event(club_id=1, group_key="7"), event(club_id=2, group_key="7")
    apply_plan(plan_change(1, "cancelled", "cancelled", [mine, theirs]), club_id=1)
    assert (mine.status, theirs.status) == (CANCELLED, NEEDS_CONFIRMATION)


def test_a_move_needs_the_new_time_or_place():
    target = event()
    assert plan_change(1, "rescheduled", "moved", [target], start_time=LATER_NIGHT).status == CHANGED
    assert plan_change(1, "location_changed", "moved", [target], location="HN 118").status == CHANGED
    assert plan_change(1, "rescheduled", "moved", [target]).status == NEEDS_CONFIRMATION
    assert plan_change(1, "rescheduled", None, [target], start_time=LATER_NIGHT).status == NEEDS_CONFIRMATION
    assert plan_change(1, "location_changed", "moved", [target]).status == NEEDS_CONFIRMATION


# writing it down

def test_cancelling_sets_the_status_and_links_the_post():
    target = event()
    plan = plan_change(1, "cancelled", "cancelled", [target])
    assert apply_plan(plan, "https://www.instagram.com/p/abc/") == 1
    assert target.status == CANCELLED
    assert target.status_note.endswith("https://www.instagram.com/p/abc/")


def test_a_move_keeps_the_length_and_remembers_the_old_values():
    target = event(end=NIGHT + timedelta(hours=2))
    plan = plan_change(1, "rescheduled", "moved", [target], start_time=LATER_NIGHT, location="HN 118")
    apply_plan(plan)

    assert (target.start_time, target.end_time) == (LATER_NIGHT, LATER_NIGHT + timedelta(hours=2))
    assert target.location == "HN 118"
    assert target.status == CHANGED
    assert json.loads(target.previous_values) == {
        "start_time": NIGHT.isoformat(), "end_time": (NIGHT + timedelta(hours=2)).isoformat(), "location": "HW 416",
        "food": False, "by": "",
    }


def test_a_location_only_move_leaves_the_time_alone():
    target = event()
    apply_plan(plan_change(1, "location_changed", "moved", [target], location="HN 118"))
    assert (target.start_time, target.location) == (NIGHT, "HN 118")


def test_a_vaguer_post_never_undoes_a_cancellation():
    target = event(status=CANCELLED)
    assert apply_plan(plan_change(1, "none", "moved", [target])) == 0
    assert target.status == CANCELLED


def test_a_reminder_clears_a_question_but_not_a_cancellation():
    asked, cancelled = event(status=NEEDS_CONFIRMATION), event(status=CANCELLED)
    asked.status_note = "check"
    assert clear_flag(asked) and asked.status == ACTIVE and asked.status_note is None
    assert not clear_flag(cancelled) and cancelled.status == CANCELLED


# edited captions

def edited(**details):
    return {"start_time": None, "location": None, **details}


def test_an_edit_that_changes_the_date_or_room_counts():
    target = event()
    assert edit_changes(target, edited(start_time=LATER_NIGHT)) == {"start_time": LATER_NIGHT}
    assert edit_changes(target, edited(location="HN 118")) == {"location": "HN 118"}


def test_an_edit_that_only_drops_details_is_not_a_change():
    target = event()
    assert edit_changes(target, edited()) == {}
    assert edit_changes(target, edited(start_time=NIGHT.replace(hour=0))) == {}  # date only, same day
    assert edit_changes(target, edited(location="hw 416")) == {}
    assert edit_changes(event(location=None), edited(location="HN 118")) == {}


# combined cards

def test_card_status_cancelled_only_when_every_post_says_so():
    assert card_status([{"status": "cancelled", "status_note": "a"}, {"status": "cancelled"}]) == ("cancelled", "a")
    assert card_status([{"status": "cancelled", "status_note": "a"}, {"status": "active"}])[0] == "needs_confirmation"
    assert card_status([{"status": "needs_confirmation"}, {"status": "changed"}])[0] == "needs_confirmation"
    assert card_status([{"status": "active"}, {"status": "changed"}])[0] == "changed"
    assert card_status([{"status": "active"}, {}]) == ("active", None)


def test_a_room_change_ignores_a_date_only_time():
    target = event()
    plan = plan_change(1, "location_changed", "moved", [target], start_time=NIGHT.replace(hour=0), location="HN 118")
    assert plan.status == CHANGED and plan.start_time is None
    apply_plan(plan)
    assert (target.start_time, target.location) == (NIGHT, "HN 118")


def test_a_reschedule_brings_a_cancelled_event_back():
    target = event(status=CANCELLED)
    plan = plan_change(1, "rescheduled", "moved", [target], start_time=LATER_NIGHT)
    assert apply_plan(plan) == 1
    assert (target.status, target.start_time) == (CHANGED, LATER_NIGHT)


def test_a_room_change_does_not_bring_a_cancelled_event_back():
    target = event(status=CANCELLED)
    assert apply_plan(plan_change(1, "location_changed", "moved", [target], location="HN 118")) == 0
    assert target.status == CANCELLED


def test_a_plain_announcement_turns_a_cancellation_into_a_question():
    from app.services.event_changes import reinstate

    target = event(status=CANCELLED)
    assert reinstate(target, "none", "Cultural Night tonight at HW 416!")
    assert target.status == NEEDS_CONFIRMATION and target.status_note


def test_a_post_that_still_says_cancelled_leaves_the_cancellation_alone():
    from app.services.event_changes import reinstate

    target = event(status=CANCELLED)
    assert not reinstate(target, "none", "Cultural Night is cancelled")
    assert not reinstate(target, "cancelled", "Cultural Night tonight!")
    assert target.status == CANCELLED


def test_the_missing_post_notice_clears_but_other_notices_stay():
    from app.services.event_changes import MISSING_NOTE, clear_missing_flag, missing_plan

    gone = event(status=NEEDS_CONFIRMATION)
    apply_plan(missing_plan(gone), "https://www.instagram.com/p/abc/")
    assert gone.status_note.startswith(MISSING_NOTE)
    assert clear_missing_flag(gone) and gone.status == ACTIVE and gone.status_note is None

    asked = event(status=NEEDS_CONFIRMATION)
    asked.status_note = "The club may have changed or cancelled this. Check their post."
    assert not clear_missing_flag(asked) and asked.status == NEEDS_CONFIRMATION

    moved = event(status=CHANGED)
    assert not clear_missing_flag(moved) and moved.status == CHANGED
