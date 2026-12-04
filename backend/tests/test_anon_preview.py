from datetime import datetime

from app.api import routes

NOW = datetime(2026, 12, 3, 9)


def _event(n, date, food=False, time="12:00"):
    return {"event_id": f"e{n}", "date": date, "start_time": time, "free_food": food}


def _preview(app, monkeypatch, events):
    monkeypatch.setattr(routes, "campus_now", lambda: NOW)
    with app.app_context():
        visible, locked = routes._anon_preview(events)
    return [e["event_id"] for e in visible], locked


def test_regular_events_get_their_own_quarter(app, monkeypatch):
    # 20 regular + 10 free food: 5 regular (25%) and 2 food show, 23 of 30 locked.
    events = [_event(i, f"2026-12-{4 + i % 4:02d}", food=i % 3 == 2, time=f"{10 + i // 4}:00") for i in range(30)]
    shown, locked = _preview(app, monkeypatch, events)
    regular_shown = [e for e in events if e["event_id"] in shown and not e["free_food"]]
    assert len(regular_shown) == 5
    assert len(shown) - len(regular_shown) == 2
    assert locked["locked_count"] == 23


def test_teaser_shows_about_a_quarter_and_counts_the_rest(app, monkeypatch):
    events = [_event(i, f"2026-12-{4 + i // 2:02d}") for i in range(12)]
    shown, locked = _preview(app, monkeypatch, events)
    assert shown == ["e0", "e1", "e2"]  # 25% of 12, soonest first
    assert locked["locked_count"] == 9


def test_free_food_is_capped(app, monkeypatch):
    events = [_event(i, "2026-12-04", food=True, time=f"1{i}:00") for i in range(5)]
    events += [_event(9, "2026-12-05")]
    shown, locked = _preview(app, monkeypatch, events)
    assert shown == ["e0", "e1", "e9"]
    assert locked["locked_free_food"] == 3
    # placeholders carry no names, clubs or places
    assert locked["locked_events"][0] == {"date": "2026-12-04", "start_time": "12:00", "free_food": True}


def test_busy_day_locks_tomorrow(app, monkeypatch):
    events = [_event(i, "2026-12-03", time=f"1{i}:00") for i in range(3)]
    events += [_event(i, "2026-12-04") for i in range(3, 24)]
    shown, locked = _preview(app, monkeypatch, events)
    assert shown == ["e0", "e1", "e2"]  # today only, though 25% of 24 would allow 6
    assert locked["locked_dates"] == {"2026-12-04": 21}


def test_past_events_stay_visible(app, monkeypatch):
    events = [_event(1, "2026-12-01"), _event(2, "2026-12-04")]
    shown, locked = _preview(app, monkeypatch, events)
    assert shown == ["e1", "e2"]
    assert locked["locked_count"] == 0
