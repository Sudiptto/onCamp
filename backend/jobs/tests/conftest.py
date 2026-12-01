import json
from pathlib import Path

import pytest

from jobs.post_extraction import club_posts, matcher

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def load_fixture(name: str):
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def no_real_duplicate_check(monkeypatch):
    # Tests shouldn't call DeepSeek. By default the AI says "not a duplicate".
    monkeypatch.setattr(club_posts, "judge_same_event_with_deepseek", lambda new_post, candidates: None)


@pytest.fixture(autouse=True)
def no_real_event_matching(monkeypatch):
    # matching runs after every sweep too, tests that care pass their own judge
    monkeypatch.setattr(matcher, "judge_pair_with_deepseek", lambda first, second: (False, "test"))


@pytest.fixture(autouse=True)
def no_real_flyer_read(monkeypatch):
    # Tests shouldn't download images or call a vision model. Tests that want a flyer
    # pass flyer_reader= to process_club_posts.
    monkeypatch.setattr(club_posts, "read_post_flyer", lambda *args, **kwargs: None)


@pytest.fixture(autouse=True)
def clear_events_cache():
    # The API reuses event query results for a few seconds; tests must not share them.
    from app.services import calendar_events

    calendar_events._EVENTS_CACHE.clear()
    yield
    calendar_events._EVENTS_CACHE.clear()
