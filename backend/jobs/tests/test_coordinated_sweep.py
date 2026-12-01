from datetime import datetime, timedelta, timezone

import pytest

from app import create_app
from app.extensions import db
from app.models import ArchivedEvent, Club, ClubActivity, ClubPostCheckpoint, Event
from jobs import coordinated_sweep as sweep
from jobs.post_extraction import club_posts
from seed_colleges import seed_colleges
from sync_clubs import sync_clubs

NOW = datetime(2026, 10, 27, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def app():
    app = create_app({"SQLALCHEMY_DATABASE_URI": "sqlite://", "TESTING": True, "RATELIMIT_ENABLED": False})
    with app.app_context():
        seed_colleges()
        yield app


class FakeLurk:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []
        self.credits_charged = 0

    def get_user_posts(self, username, first, after=None):
        self.calls.append((username, after))
        page = self.pages[(username, after)]
        if isinstance(page, Exception):
            raise page
        self.credits_charged += 1
        return page


def post(post_id, age_days):
    return {
        "pk": str(post_id), "code": str(post_id),
        "taken_at": int((NOW - timedelta(days=age_days)).timestamp()),
        "caption": f"event {post_id}",
    }


def page(posts, cursor=None):
    return {"success": True, "posts": posts, "has_next_page": cursor is not None, "end_cursor": cursor}


def add_club(handle, user_id):
    sync_clubs([{"username": handle, "user_id": user_id, "full_name": handle}], "hunter")
    return Club.query.filter_by(instagram_handle=handle).one()


def extractor(caption, posted_at, club_name, college_name):
    return {
        "is_event": True, "title": caption, "description": None,
        "start_time": datetime(2026, 11, 1, 18), "end_time": None,
        "location": None, "has_free_food": False,
    }


def use_fake_extractor(monkeypatch):
    def process(club, medias, count, now):
        return club_posts.process_club_posts(club, medias, count, extractor=extractor, now=now)
    monkeypatch.setattr(sweep, "process_club_posts", process)


def test_one_fetch_updates_activity_and_scans_all_twelve_posts(app, monkeypatch):
    club = add_club("active", "1")
    use_fake_extractor(monkeypatch)
    posts = [post(i, i / 24) for i in range(1, 13)]
    client = FakeLurk({("active", None): page(posts)})

    result = sweep.run_coordinated_sweep(app, client, NOW)

    assert client.calls == [("active", None)]
    assert result["checked"] == 1 and result["events"] == 12
    assert Event.query.count() == 12
    activity = ClubActivity.query.filter_by(club_id=club.id).one()
    assert activity.status == "active"
    assert activity.next_check_at == (NOW + timedelta(days=3)).replace(tzinfo=None)
    assert ClubPostCheckpoint.query.one().last_post_id == "1"
    assert sweep.run_coordinated_sweep(app, client, NOW + timedelta(days=2))["selected"] == 0
    assert sweep.run_coordinated_sweep(
        app, client, NOW + timedelta(days=3) - timedelta(seconds=1)
    )["selected"] == 0
    result = sweep.run_coordinated_sweep(app, client, NOW + timedelta(days=3))
    assert result["selected"] == 1 and result["checked"] == 1
    assert client.calls == [("active", None), ("active", None)]
    db.session.expire_all()
    assert ClubActivity.query.filter_by(club_id=club.id).one().next_check_at == (
        NOW + timedelta(days=6)
    ).replace(tzinfo=None)


def test_sweep_archives_finished_events_even_when_no_clubs_are_due(app):
    club = add_club("not_due", "11")
    db.session.add(ClubActivity(
        club_id=club.id, college_id=club.college_id, status="active",
        next_check_at=(NOW + timedelta(days=1)).replace(tzinfo=None),
    ))
    db.session.add(Event(
        club_id=club.id, college_id=club.college_id, post_id="finished",
        title="Finished", start_time=datetime(2026, 10, 26, 18),
        end_time=datetime(2026, 10, 26, 20),
    ))
    db.session.commit()
    client = FakeLurk({})

    result = sweep.run_coordinated_sweep(app, client, NOW)

    assert result["selected"] == 0 and result["archived_events"] == 1
    assert client.calls == []
    assert Event.query.filter_by(post_id="finished").first() is None
    assert ArchivedEvent.query.filter_by(post_id="finished").one().title == "Finished"


def test_one_page_limit_warns_when_unseen_posts_may_be_skipped(app, monkeypatch, caplog):
    club = add_club("busy", "2")
    use_fake_extractor(monkeypatch)
    old = NOW - timedelta(days=4)
    db.session.add(ClubPostCheckpoint(
        club_id=club.id, checked_at=old.replace(tzinfo=None),
        last_post_id="old", last_post_at=old.replace(tzinfo=None),
    ))
    db.session.commit()
    first = [post(i, i / 12) for i in range(1, 13)]
    client = FakeLurk({
        ("busy", None): page(first, "next"),
        ("busy", "next"): page([post("newer", 2), post("old", 4)]),
    })

    result = sweep.run_coordinated_sweep(app, client, NOW)

    assert client.calls == [("busy", None)]
    assert result["events"] == 12
    assert Event.query.count() == 12
    assert ClubPostCheckpoint.query.one().last_post_id == "1"
    assert "may skip unprocessed posts" in caplog.text


def test_no_gap_warning_when_page_covers_checkpoint(app, monkeypatch, caplog):
    club = add_club("covered", "9")
    old = NOW - timedelta(days=4)
    db.session.add(ClubPostCheckpoint(
        club_id=club.id, checked_at=old.replace(tzinfo=None),
        last_post_id="old", last_post_at=old.replace(tzinfo=None),
    ))
    db.session.commit()
    use_fake_extractor(monkeypatch)
    client = FakeLurk({("covered", None): page([post("new", 1), post("older", 5)], "next")})

    result = sweep.run_coordinated_sweep(app, client, NOW)

    assert result["events"] == 1
    assert client.calls == [("covered", None)]
    assert "may skip unprocessed posts" not in caplog.text


def test_sweep_limits_oversized_provider_page_to_twelve_posts(app, monkeypatch, caplog):
    add_club("oversized", "10")
    use_fake_extractor(monkeypatch)
    client = FakeLurk({("oversized", None): page([post(i, i / 24) for i in range(1, 14)])})

    result = sweep.run_coordinated_sweep(app, client, NOW)

    assert result["events"] == 12
    assert Event.query.filter_by(post_id="13").first() is None
    assert "only the newest are processed" in caplog.text


def test_pinned_old_post_does_not_hide_possible_gap(app, monkeypatch, caplog):
    add_club("pinned", "8")
    use_fake_extractor(monkeypatch)
    client = FakeLurk({
        ("pinned", None): page([post("pinned", 100), post("new", 1)], "next"),
        ("pinned", "next"): page([post("also_new", 2), post("old", 100)]),
    })

    result = sweep.run_coordinated_sweep(app, client, NOW)

    assert result["events"] == 1
    assert client.calls == [("pinned", None)]
    assert "may skip unprocessed posts" in caplog.text


def test_first_scan_is_limited_to_one_page_and_90_days(app, monkeypatch, caplog):
    add_club("new", "6")
    use_fake_extractor(monkeypatch)
    client = FakeLurk({
        ("new", None): page([post("too_old", 100), post("recent", 80)], "next"),
    })

    result = sweep.run_coordinated_sweep(app, client, NOW)

    assert result["events"] == 1
    assert Event.query.filter_by(post_id="too_old").first() is None
    assert client.calls == [("new", None)]
    assert "may skip unprocessed posts" in caplog.text


def test_inactive_uses_one_page_and_waits_180_days(app):
    club = add_club("quiet", "3")
    client = FakeLurk({("quiet", None): page([post("old", 100)], "next")})

    result = sweep.run_coordinated_sweep(app, client, NOW)

    assert result["checked"] == 1 and client.calls == [("quiet", None)]
    activity = ClubActivity.query.filter_by(club_id=club.id).one()
    assert activity.status == "inactive"
    assert activity.next_check_at == (NOW + timedelta(days=180)).replace(tzinfo=None)
    assert Event.query.count() == 0


def test_due_inactive_club_is_scanned_when_it_posts_again(app, monkeypatch):
    club = add_club("reactivated", "7")
    db.session.add(ClubActivity(
        club_id=club.id, college_id=club.college_id, status="inactive",
        next_check_at=(NOW - timedelta(days=1)).replace(tzinfo=None),
    ))
    db.session.commit()
    use_fake_extractor(monkeypatch)
    client = FakeLurk({("reactivated", None): page([post("new", 1)])})

    result = sweep.run_coordinated_sweep(app, client, NOW)

    assert result["events"] == 1
    assert ClubActivity.query.one().status == "active"
    assert ClubActivity.query.one().next_check_at == (NOW + timedelta(days=3)).replace(tzinfo=None)


def test_missing_pagination_metadata_retries_without_advancing_checkpoint(app):
    club = add_club("broken", "4")
    client = FakeLurk({("broken", None): {
        "posts": [post("new", 1)],
    }})

    result = sweep.run_coordinated_sweep(app, client, NOW)

    assert result["failed"] == 1
    assert ClubPostCheckpoint.query.filter_by(club_id=club.id).first() is None
    assert ClubActivity.query.one().next_check_at == (NOW + timedelta(hours=1)).replace(tzinfo=None)


def test_ai_failure_does_not_defer_retry_for_three_days(app, monkeypatch):
    add_club("broken_ai", "5")
    client = FakeLurk({("broken_ai", None): page([post("new", 1)])})
    monkeypatch.setattr(sweep, "process_club_posts", lambda *args, **kwargs: {"error": "failed"})

    result = sweep.run_coordinated_sweep(app, client, NOW)

    assert result["failed"] == 1
    assert ClubActivity.query.one().next_check_at == (NOW + timedelta(hours=1)).replace(tzinfo=None)
