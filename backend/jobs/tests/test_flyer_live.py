"""Live checks against the real vision models. Skipped unless you opt in, since they cost
(a fraction of a cent) and need API keys:

    cd backend
    FLYER_LIVE_TESTS=1 python -m pytest jobs/tests/test_flyer_live.py -v -s

Each configured provider (DEEPSEEK_API_KEY, GEMINI_API_KEY in the root .env) is tested
separately. To also try a real flyer you saved from Instagram:

    FLYER_LIVE_TESTS=1 FLYER_LIVE_IMAGE=~/Downloads/sipnchat.jpg python -m pytest jobs/tests/test_flyer_live.py -v -s
"""

import json
import os
from datetime import datetime
from pathlib import Path

import pytest
from dotenv import load_dotenv

from jobs.post_extraction.flyer import load_image, read_flyer_images, vision_providers
from jobs.tests.flyer_images import SIP_N_CHAT_LINES, make_flyer, make_photo

load_dotenv(Path(__file__).resolve().parents[3] / ".env")

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.getenv("FLYER_LIVE_TESTS") != "1", reason="set FLYER_LIVE_TESTS=1 to call real models"),
]

POSTED = datetime(2026, 11, 30, 15, 0)  # Monday; the flyer says Thursday, December 3
FORM = "https://forms.gle/sipnchat123"


def _provider(name, monkeypatch):
    monkeypatch.setenv("FLYER_VISION_PROVIDERS", name)
    found = vision_providers()
    if not found:
        pytest.skip(f"no API key for {name}")
    return found


@pytest.mark.parametrize("name", ["deepseek", "gemini"])
def test_reads_synthetic_flyer(name, monkeypatch):
    providers = _provider(name, monkeypatch)
    image = make_flyer(SIP_N_CHAT_LINES, qr_text=FORM)

    result = read_flyer_images([image], "", POSTED, "Hunter USG", "Hunter College", providers)
    print(json.dumps(result, indent=2, default=str))

    assert result["is_flyer"] and result["is_event"]
    assert result["start_time"] == datetime(2026, 12, 3, 16, 0)
    assert result["end_time"] == datetime(2026, 12, 3, 18, 0)
    assert "714" in (result["location"] or "")
    assert result["has_free_food"] is True
    assert result["qr_codes"] == [FORM]


@pytest.mark.parametrize("name", ["deepseek", "gemini"])
def test_plain_photo_is_not_a_flyer(name, monkeypatch):
    providers = _provider(name, monkeypatch)
    result = read_flyer_images([make_photo()], "great turnout today!", POSTED, "Hunter USG",
                               "Hunter College", providers)
    assert result["is_flyer"] is False


@pytest.mark.skipif(not os.getenv("FLYER_LIVE_IMAGE"), reason="set FLYER_LIVE_IMAGE to a flyer file")
@pytest.mark.parametrize("name", ["deepseek", "gemini"])
def test_real_flyer_file(name, monkeypatch):
    providers = _provider(name, monkeypatch)
    image = load_image(Path(os.environ["FLYER_LIVE_IMAGE"]).expanduser().read_bytes())
    result = read_flyer_images([image], os.getenv("FLYER_LIVE_CAPTION", ""), POSTED,
                               "Test Club", "Hunter College", providers)
    print(json.dumps(result, indent=2, default=str))
    assert result["is_flyer"]
