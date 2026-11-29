import json
from pathlib import Path

import pytest

from jobs.ai import club_filter
from jobs.ai.campus_prefilter import other_college, split_other_colleges
from jobs.tests.conftest import load_fixture

PROMPT_PATH = Path(__file__).parent.parent / "ai" / "prompts" / "club_filter.md"


def account(username, full_name):
    return {"username": username, "user_id": username, "full_name": full_name}


@pytest.mark.parametrize(
    "username, full_name",
    [
        ("jjccouncil", "John Jay Student Council"),
        ("jjchonorscouncil", "John Jay Honors Council"),
        ("usgccny", "CCNY Student Government"),
        ("queenscollegesa", "Queens College Student Association"),
        ("usgbaruch", "USG Baruch"),
        ("york_cuny_s.g.a", "Sga York"),
        ("kccsga", "Student Government Association (SGA)"),
        ("bcstudentgov", "BC Student Government (USG)"),
        ("baruchdebate", "Baruch College Debate"),
    ],
)
def test_other_college_accounts_are_caught(username, full_name):
    assert other_college(account(username, full_name)) is not None


@pytest.mark.parametrize(
    "username, full_name",
    [
        ("bcc.hunter", "Burmese Culture Club at Hunter College"),
        ("huntermsa", "Hunter MSA"),
        ("hunterxbaruch", "Hunter x Baruch College Debate"),
        ("silbermansocialwork", "Silberman School of Social Work Student Association"),
        ("newyorkdancers", "New York Dance Society"),
        ("queensmuslimstudents", "Queens Muslim Students"),
        ("newyorkcollegedems", "New York College Democrats at Hunter"),
        ("chessclub", "Chess Club"),
        ("cunypride", "CUNY Pride Alliance"),
        ("mysocialdesigner", "Roger Coles"),
        ("yorkvillevolunteers", "Yorkville Volunteers"),
        ("macaulayhunter", "Macaulay Honors College at Hunter College"),
    ],
)
def test_hunter_and_unclear_accounts_are_left_alone(username, full_name):
    assert other_college(account(username, full_name)) is None


# joint clubs should stay
def test_hunter_signal_beats_other_college_name():
    assert other_college(account("hunterjjc", "Hunter and John Jay Joint Society")) is None


def test_split_returns_which_college_matched():
    keep, dropped = split_other_colleges(
        [account("usgccny", "CCNY Student Government"), account("huntermsa", "Hunter MSA")]
    )
    assert [item["username"] for item in keep] == ["huntermsa"]
    assert dropped[0]["matched_college"] == "ccny"


def test_nothing_in_the_hunter_fixture_is_dropped():
    following = load_fixture("following_sample.json")
    keep, dropped = split_other_colleges(club_filter.build_candidates(following))
    assert dropped == []
    assert len(keep) == len(following)


def test_run_filter_never_sends_other_college_accounts_to_the_ai(tmp_path, monkeypatch):
    following = [
        account("jjccouncil", "John Jay Student Council"),
        account("huntermsa", "Hunter MSA"),
    ]
    input_path = tmp_path / "following.json"
    input_path.write_text(json.dumps(following), encoding="utf-8")

    sent = []

    def fake_classify(candidates, prompt_path):
        sent.extend(item["username"] for item in candidates)
        return [{"user_id": item["user_id"], "username": item["username"]} for item in candidates]

    monkeypatch.setattr(club_filter, "classify_with_deepseek", fake_classify)

    result = club_filter.run_filter(
        input_path=input_path,
        filtered_output_path=tmp_path / "clubs.json",
        prompt_path=PROMPT_PATH,
    )

    assert sent == ["huntermsa"]
    clubs = json.loads((tmp_path / "clubs.json").read_text(encoding="utf-8"))
    assert [club["username"] for club in clubs] == ["huntermsa"]
