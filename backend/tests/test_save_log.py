from datetime import datetime

from app.extensions import db
from app.models import SavedEvent, SaveLog
from app.services.event_archive import archive_past_events
from save_report import build_report, setup
from tests.helpers import sign_in
from tests import test_saved_events
from tests.test_saved_events import save, unsave

events = test_saved_events.events  # reuse that file's fixture


def test_saves_and_unsaves_are_logged(client, monkeypatch, events):
    sign_in(client, monkeypatch)
    save(client, events["sooner"])
    save(client, events["sooner"])  # repeat save is not a second row
    unsave(client, events["sooner"])
    assert [log.action for log in SaveLog.query.order_by(SaveLog.id)] == ["save", "unsave"]
    assert SaveLog.query.first().club_id is not None


def test_history_survives_archiving(client, monkeypatch, events):
    sign_in(client, monkeypatch)
    save(client, events["sooner"])
    archive_past_events(now=datetime(2031, 1, 1))
    assert SavedEvent.query.count() == 0
    assert build_report()["total_saves"] == 1


def test_report_counts_windows_and_unique_savers(app):
    rows = [(1, datetime(2026, 12, 1, 10)), (1, datetime(2026, 12, 1, 11)),
            (2, datetime(2026, 12, 2, 9)), (2, datetime(2026, 12, 5, 9)), (3, datetime(2026, 12, 6, 9))]
    for user_id, at in rows:
        db.session.add(SaveLog(user_id=user_id, event_id=1, club_id=None, action="save", created_at=at))
    db.session.commit()

    report = build_report(days=3, now=datetime(2026, 12, 7))
    assert (report["total_saves"], report["unique_savers"]) == (5, 3)
    assert [(w["saves"], w["unique_savers"], w["first_time_savers"]) for w in report["windows"]] == [
        (3, 2, 2),  # Dec 1-3
        (2, 2, 1),  # Dec 4-6: user 2 is back, user 3 is new
        (0, 0, 0),  # Dec 7-9
    ]


def test_setup_backfills_current_saves_once(client, monkeypatch, events):
    sign_in(client, monkeypatch)
    save(client, events["sooner"])
    SaveLog.__table__.drop(bind=db.engine)
    assert setup().startswith("Created save_log with 1")
    assert setup() == "save_log already exists."
    assert SaveLog.query.count() == 1
