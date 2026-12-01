"""Unit tests for reading flyers when captions leave out the details (issue #39).

Nothing here touches the network: images are drawn in memory and the vision model is a fake.
Run just these with:

    cd backend && python -m pytest jobs/tests/test_flyer.py -v
"""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
import requests

from app import create_app
from app.models import Club, Event
from jobs.post_extraction import flyer
from jobs.post_extraction.ai import ExtractionError
from jobs.post_extraction.club_posts import process_club_posts
from jobs.post_extraction.flyer import (
    VisionProvider,
    decode_codes,
    download_image,
    flyer_mismatches,
    load_image,
    merge_flyer_details,
    needs_flyer_read,
    parse_flyer_response,
    post_image_urls,
    read_flyer_images,
    read_post_flyer,
    to_data_url,
    vision_providers,
)
from jobs.post_extraction.posts import extract_recent_posts
from jobs.lurk.posts import lurk_posts_to_medias
from jobs.tests.flyer_images import SIP_N_CHAT_LINES, make_flyer, make_photo, to_bytes
from seed_colleges import seed_colleges
from sync_clubs import sync_clubs

POSTED = datetime(2026, 11, 30, 15, 0)
FORM = "https://forms.gle/sipnchat123"
CDN = "https://scontent-lga3-1.cdninstagram.com/v/t51/flyer.jpg"
PROVIDER = VisionProvider("deepseek", "https://api.deepseek.com", "test-key", "deepseek-flash")
GEMINI = VisionProvider("gemini", flyer.GEMINI_OPENAI_BASE_URL, "g-key", "gemini-2.5-flash-lite")


def caption_details(**overrides):
    base = {
        "is_event": True, "title": "Sip N Chat", "description": None,
        "start_time": datetime(2026, 12, 3, 16, 0), "end_time": None,
        "location": "HW 714", "has_free_food": False,
    }
    return {**base, **overrides}


def nothing_from_caption():
    return caption_details(is_event=False, title=None, start_time=None, location=None)


def flyer_answer(**overrides):
    base = {
        "is_flyer": True, "is_event": True, "title": "Sip N' Chat",
        "description": "Hang out over boba.", "start_time": "2026-12-03T16:00:00",
        "end_time": "2026-12-03T18:00:00", "location": "Hunter West 714", "has_free_food": True,
    }
    return json.dumps({**base, **overrides})


class FakeClient:
    """Stands in for openai.OpenAI; records each request and replies with canned content."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=reply))],
            usage=SimpleNamespace(prompt_tokens=900, completion_tokens=80),
        )


def factory_for(client):
    seen = []

    def make(provider):
        seen.append(provider.name)
        return client

    make.seen = seen
    return make


# ---------------------------------------------------------------- QR codes


def test_decodes_qr_code_on_flyer():
    image = make_flyer(SIP_N_CHAT_LINES, qr_text=FORM)
    assert decode_codes(image) == [FORM]


def test_decodes_qr_code_after_jpeg_round_trip():
    # Instagram serves JPEGs, so the code has to survive compression.
    image = load_image(to_bytes(make_flyer(SIP_N_CHAT_LINES, qr_text=FORM), "JPEG"))
    assert decode_codes(image) == [FORM]


def test_no_qr_code_returns_empty_list():
    assert decode_codes(make_flyer(SIP_N_CHAT_LINES)) == []
    assert decode_codes(make_photo()) == []


def test_qr_decoder_crash_is_not_fatal(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("decoder blew up")

    monkeypatch.setattr(flyer.zxingcpp, "read_barcodes", boom)
    assert decode_codes(make_flyer(["X"], qr_text=FORM)) == []


# ---------------------------------------------------------------- images


def test_load_image_flattens_transparency_and_rejects_garbage():
    from PIL import Image

    rgba = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
    assert load_image(to_bytes(rgba, "PNG")).mode == "RGB"
    with pytest.raises(ExtractionError):
        load_image(b"definitely not an image")


def test_load_image_rejects_huge_dimensions(monkeypatch):
    monkeypatch.setattr(flyer, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(ExtractionError, match="too large"):
        load_image(to_bytes(make_photo((50, 50)), "PNG"))


def test_to_data_url_shrinks_and_reencodes_as_jpeg():
    import base64
    import io

    from PIL import Image

    url = to_data_url(make_flyer(["BIG"], size=(3000, 4000)))
    assert url.startswith("data:image/jpeg;base64,")
    sent = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
    assert max(sent.size) == flyer.SEND_MAX_SIDE


def test_to_data_url_drops_image_metadata():
    import base64
    import io
    from PIL import Image

    image = make_photo()
    image.info["exif"] = b"private metadata"
    data = base64.b64decode(to_data_url(image).split(",", 1)[1])
    with Image.open(io.BytesIO(data)) as sent:
        assert "exif" not in sent.info


# ---------------------------------------------------------------- downloads


class FakeResponse:
    def __init__(self, body=b"img", headers=None, status=200):
        self.body, self.headers, self.status_code = body, headers or {}, status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")

    def iter_content(self, size):
        for start in range(0, len(self.body), size):
            yield self.body[start:start + size]


def test_download_only_from_https_instagram_cdn(monkeypatch):
    calls = []
    monkeypatch.setattr(flyer.requests, "get", lambda url, **kw: calls.append((url, kw)) or FakeResponse())

    assert download_image(CDN) == b"img"
    assert calls[0][1]["allow_redirects"] is False
    for bad in ("http://scontent.cdninstagram.com/a.jpg", "https://evil.example/a.jpg",
                "https://cdninstagram.com.evil.example/a.jpg", "file:///etc/passwd"):
        with pytest.raises(ExtractionError):
            download_image(bad)
    assert len(calls) == 1


def test_download_extra_hosts_from_env(monkeypatch):
    monkeypatch.setenv("FLYER_IMAGE_HOSTS", "media.lurkapi.com")
    monkeypatch.setattr(flyer.requests, "get", lambda url, **kw: FakeResponse())
    assert download_image("https://media.lurkapi.com/p/1.jpg") == b"img"


def test_download_size_limit_and_http_errors(monkeypatch):
    monkeypatch.setattr(flyer, "MAX_IMAGE_BYTES", 10)
    monkeypatch.setattr(flyer.requests, "get", lambda url, **kw: FakeResponse(b"x" * 11))
    with pytest.raises(ExtractionError, match="size limit"):
        download_image(CDN)
    monkeypatch.setattr(flyer.requests, "get", lambda url, **kw: FakeResponse(headers={"Content-Length": "99"}))
    with pytest.raises(ExtractionError, match="over the limit"):
        download_image(CDN)
    monkeypatch.setattr(flyer.requests, "get", lambda url, **kw: FakeResponse(status=403))
    with pytest.raises(ExtractionError, match="download failed"):
        download_image(CDN)


@pytest.mark.parametrize("url", [
    "https://user:password@cdninstagram.com/image",
    "https://cdninstagram.com:8443/image",
    "https://cdninstagram.com:invalid/image",
])
def test_download_rejects_unsafe_urls_before_request(monkeypatch, url):
    def never(*args, **kwargs):
        raise AssertionError("request should not be made")

    monkeypatch.setattr(flyer.requests, "get", never)
    with pytest.raises(ExtractionError):
        download_image(url)


@pytest.mark.parametrize("response", [
    FakeResponse(status=302),
    FakeResponse(headers={"Content-Length": "invalid"}),
    FakeResponse(headers={"Content-Length": "-1"}),
])
def test_download_rejects_redirects_and_invalid_lengths(monkeypatch, response):
    monkeypatch.setattr(flyer.requests, "get", lambda *args, **kwargs: response)
    with pytest.raises(ExtractionError):
        download_image(CDN)


def test_download_error_does_not_expose_signed_url(monkeypatch):
    def fail(url, **kwargs):
        raise requests.ConnectionError(url)

    monkeypatch.setattr(flyer.requests, "get", fail)
    with pytest.raises(ExtractionError) as error:
        download_image(CDN + "?secret=signed")
    assert "secret" not in str(error.value)


# ---------------------------------------------------------------- when to read a flyer


@pytest.mark.parametrize("details, expected", [
    (caption_details(), False),  # caption had everything
    (caption_details(start_time=None), True),
    (caption_details(start_time=datetime(2026, 12, 3)), True),  # date but no time
    (caption_details(location=None), True),
    (caption_details(title=None), True),
    (nothing_from_caption(), True),  # empty / "see flyer" caption
])
def test_needs_flyer_read(details, expected):
    assert needs_flyer_read(details, {"image_url": CDN}) is expected


def test_never_reads_a_flyer_without_an_image():
    assert needs_flyer_read(nothing_from_caption(), {"image_url": None, "image_urls": []}) is False


def test_post_image_urls_caps_carousel():
    post = {"image_urls": [f"{CDN}?{i}" for i in range(6)]}
    assert len(post_image_urls(post)) == flyer.MAX_IMAGES
    assert post_image_urls({"image_url": CDN}) == [CDN]


def test_carousel_slides_reach_the_post():
    hiker = {"items": [{
        "pk": "5", "code": "C5", "taken_at": 1_700_000_000, "caption": {"text": ""},
        "image_versions2": {"candidates": [{"url": "https://a/cover.jpg"}]},
        "carousel_media": [
            {"image_versions2": {"candidates": [{"url": "https://a/cover.jpg"}]}},
            {"image_versions2": {"candidates": [{"url": "https://a/slide2.jpg"}]}},
        ],
    }]}
    assert extract_recent_posts(hiker)[0]["image_urls"] == ["https://a/cover.jpg", "https://a/slide2.jpg"]

    lurk = lurk_posts_to_medias({"posts": [{
        "pk": "6", "code": "C6", "taken_at": 1_700_000_000, "caption": "",
        "display_url": "https://b/1.jpg", "images": [{"url": "https://b/1.jpg"}, {"url": "https://b/2.jpg"}],
    }]})
    assert extract_recent_posts(lurk)[0]["image_urls"] == ["https://b/1.jpg", "https://b/2.jpg"]


# ---------------------------------------------------------------- parsing the model's answer


def test_parse_flyer_response_valid():
    result = parse_flyer_response(flyer_answer())
    assert result["is_flyer"] and result["is_event"]
    assert result["start_time"] == datetime(2026, 12, 3, 16, 0)
    assert result["end_time"] == datetime(2026, 12, 3, 18, 0)
    assert result["location"] == "Hunter West 714"


def test_parse_flyer_response_strips_markdown_fences():
    assert parse_flyer_response("```json\n" + flyer_answer() + "\n```")["title"] == "Sip N' Chat"


def test_parse_flyer_response_not_a_flyer_clears_fields():
    result = parse_flyer_response(flyer_answer(is_flyer=False))  # model left junk in the fields
    assert result == {
        "is_flyer": False, "is_event": False, "title": None, "description": None,
        "start_time": None, "end_time": None, "location": None, "has_free_food": False,
    }


@pytest.mark.parametrize("content", ["nope", "[]", '{"is_event": true}', '{"is_flyer": "yes"}',
                                     '{"is_flyer": true}'])
def test_parse_flyer_response_rejects_bad_output(content):
    with pytest.raises(ExtractionError):
        parse_flyer_response(content)


# ---------------------------------------------------------------- merging


def test_merge_fills_gaps_from_flyer():
    merged = merge_flyer_details(nothing_from_caption(), {**parse_flyer_response(flyer_answer()), "qr_codes": []})
    assert merged["is_event"] and merged["title"] == "Sip N' Chat"
    assert merged["start_time"] == datetime(2026, 12, 3, 16, 0)
    assert merged["location"] == "Hunter West 714"
    assert merged["has_free_food"] is True


def test_merge_keeps_what_the_caption_said():
    details = caption_details(title="Sip & Chat w/ USG", location="HW 714")
    merged = merge_flyer_details(details, {**parse_flyer_response(flyer_answer(location="Room 1")), "qr_codes": []})
    assert merged["title"] == "Sip & Chat w/ USG"
    assert merged["location"] == "HW 714"
    assert merged["end_time"] == datetime(2026, 12, 3, 18, 0)  # caption had no end; flyer did


def test_merge_upgrades_date_only_caption_with_flyer_time_same_day():
    details = caption_details(start_time=datetime(2026, 12, 3))
    merged = merge_flyer_details(details, {**parse_flyer_response(flyer_answer()), "qr_codes": []})
    assert merged["start_time"] == datetime(2026, 12, 3, 16, 0)


def test_merge_ignores_flyer_time_on_a_different_day():
    details = caption_details(start_time=datetime(2026, 12, 4))
    merged = merge_flyer_details(details, {**parse_flyer_response(flyer_answer()), "qr_codes": []})
    assert merged["start_time"] == datetime(2026, 12, 4)
    assert merged["end_time"] is None  # flyer's end (Dec 3) would be before the start


def test_mismatched_flyer_dates_are_flagged_and_end_time_not_mixed():
    details = caption_details(start_time=datetime(2026, 12, 2, 16), location=None)
    flyer_details = parse_flyer_response(flyer_answer())
    assert flyer_mismatches(details, flyer_details) == ["start_time"]
    merged = merge_flyer_details(details, flyer_details)
    assert merged["start_time"] == datetime(2026, 12, 2, 16)
    assert merged["end_time"] is None


def test_mismatch_ignores_date_only_precision_but_reports_location():
    details = caption_details(start_time=datetime(2026, 12, 3), location="Room 1")
    flyer_details = parse_flyer_response(flyer_answer())
    assert flyer_mismatches(details, flyer_details) == ["location"]


def test_merge_not_a_flyer_changes_nothing():
    details = nothing_from_caption()
    not_flyer = {**parse_flyer_response(flyer_answer(is_flyer=False)), "qr_codes": []}
    assert merge_flyer_details(details, not_flyer) == details
    assert merge_flyer_details(details, None) == details


def test_merge_uses_qr_codes_for_form_and_links():
    found = {**parse_flyer_response(flyer_answer()),
             "qr_codes": [FORM, "https://linktr.ee/hunterusg", "WIFI:S:guest;;"]}
    merged = merge_flyer_details(nothing_from_caption(), found)
    assert merged["google_form_url"] == FORM
    assert "Link from flyer QR code: https://linktr.ee/hunterusg" in merged["description"]
    assert "WIFI" not in merged["description"]


# ---------------------------------------------------------------- providers


def test_providers_from_env(monkeypatch):
    for name in ("DEEPSEEK_API_KEY", "GEMINI_API_KEY", "FLYER_VISION_PROVIDERS", "FLYER_DEEPSEEK_MODEL"):
        monkeypatch.delenv(name, raising=False)
    assert vision_providers() == []

    monkeypatch.setenv("DEEPSEEK_API_KEY", "d")
    assert [(p.name, p.model) for p in vision_providers()] == [("deepseek", "deepseek-flash")]

    monkeypatch.setenv("GEMINI_API_KEY", "g")
    assert [p.name for p in vision_providers()] == ["deepseek", "gemini"]
    assert vision_providers()[1].base_url == flyer.GEMINI_OPENAI_BASE_URL

    monkeypatch.setenv("FLYER_VISION_PROVIDERS", "gemini, deepseek, bogus")
    assert [p.name for p in vision_providers()] == ["gemini", "deepseek"]


def test_flyer_model_is_separate_from_text_model(monkeypatch):
    # DEEPSEEK_MODEL=deepseek-chat is text-only and would reject images.
    monkeypatch.setenv("DEEPSEEK_API_KEY", "d")
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-chat")
    monkeypatch.delenv("FLYER_DEEPSEEK_MODEL", raising=False)
    monkeypatch.delenv("FLYER_VISION_PROVIDERS", raising=False)
    assert vision_providers()[0].model == "deepseek-flash"


# ---------------------------------------------------------------- the vision request


def test_request_sends_images_qr_text_and_caption():
    client = FakeClient([flyer_answer()])
    image = make_flyer(SIP_N_CHAT_LINES, qr_text=FORM)

    result = read_flyer_images([image], "see flyer!", POSTED, "Hunter USG", "Hunter College",
                               [PROVIDER], factory_for(client))

    assert result["qr_codes"] == [FORM] and result["provider"] == "deepseek"
    request = client.requests[0]
    assert request["model"] == "deepseek-flash"
    assert request["response_format"] == {"type": "json_object"}
    assert request["extra_body"] == {"thinking": {"type": "disabled"}}
    parts = request["messages"][1]["content"]
    payload = json.loads(parts[0]["text"])
    assert payload["qr_codes"] == [FORM] and payload["caption"] == "see flyer!"
    assert payload["timezone"] == "America/New_York"
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_gemini_request_has_no_deepseek_options():
    client = FakeClient([flyer_answer()])
    read_flyer_images([make_flyer(["X"])], "", POSTED, "c", "u", [GEMINI], factory_for(client))
    assert "extra_body" not in client.requests[0]
    assert client.requests[0]["model"] == "gemini-2.5-flash-lite"


def test_falls_back_to_next_provider():
    client = FakeClient([RuntimeError("deepseek 503"), flyer_answer()])
    factory = factory_for(client)
    result = read_flyer_images([make_flyer(["X"])], "", POSTED, "c", "u", [PROVIDER, GEMINI], factory)
    assert result["provider"] == "gemini"
    assert factory.seen == ["deepseek", "gemini"]


def test_falls_back_on_bad_json_too():
    client = FakeClient(["this is not json", flyer_answer()])
    result = read_flyer_images([make_flyer(["X"])], "", POSTED, "c", "u", [PROVIDER, GEMINI], factory_for(client))
    assert result["provider"] == "gemini"


def test_all_providers_failing_raises():
    client = FakeClient([RuntimeError("a"), RuntimeError("b")])
    with pytest.raises(ExtractionError, match="every flyer vision provider failed"):
        read_flyer_images([make_flyer(["X"])], "", POSTED, "c", "u", [PROVIDER, GEMINI], factory_for(client))


def test_no_provider_configured_raises():
    with pytest.raises(ExtractionError, match="no flyer vision provider"):
        read_flyer_images([make_flyer(["X"])], "", POSTED, "c", "u", [], factory_for(FakeClient([])))


# ---------------------------------------------------------------- read_post_flyer


def test_read_post_flyer_downloads_and_reads():
    images = {CDN: to_bytes(make_flyer(SIP_N_CHAT_LINES, qr_text=FORM))}
    client = FakeClient([flyer_answer()])
    post = {"post_id": "1", "caption": "", "image_url": CDN, "image_urls": [CDN]}

    result = read_post_flyer(post, nothing_from_caption(), "Hunter USG", "Hunter College", POSTED,
                             downloader=images.__getitem__, providers=[PROVIDER],
                             client_factory=factory_for(client))
    assert result["is_flyer"] and result["qr_codes"] == [FORM]


def test_read_post_flyer_skips_bad_images_and_returns_none_if_none_load():
    def broken(url):
        raise ExtractionError("403 expired link")

    post = {"post_id": "1", "caption": "", "image_urls": [CDN, CDN + "2"]}
    client = FakeClient([])
    assert read_post_flyer(post, {}, "c", "u", POSTED, downloader=broken, providers=[PROVIDER],
                           client_factory=factory_for(client)) is None
    assert client.requests == []


def test_read_post_flyer_respects_kill_switch_and_missing_keys(monkeypatch):
    post = {"post_id": "1", "caption": "", "image_urls": [CDN]}

    def never(url):
        raise AssertionError("should not download")

    monkeypatch.setenv("FLYER_VISION_ENABLED", "0")
    assert read_post_flyer(post, {}, "c", "u", POSTED, downloader=never, providers=[PROVIDER]) is None
    monkeypatch.setenv("FLYER_VISION_ENABLED", "1")
    assert read_post_flyer(post, {}, "c", "u", POSTED, downloader=never, providers=[]) is None


# ---------------------------------------------------------------- the pipeline (issue #39 end to end)

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def club():
    app = create_app({"SQLALCHEMY_DATABASE_URI": "sqlite://", "TESTING": True, "RATELIMIT_ENABLED": False})
    with app.app_context():
        seed_colleges()
        sync_clubs([{"username": "hunterusg", "user_id": "1", "full_name": "Hunter USG"}], "hunter")
        yield Club.query.first()


def raw_posts(*posts):
    return {"items": [
        {"pk": pk, "code": f"C{pk}", "taken_at": ts, "caption": {"text": text}, "thumbnail_url": image}
        for pk, ts, text, image in posts
    ]}


def caption_only_extractor(caption, posted_at, club_name, college_name):
    """'reel' captions name the event and day but not the time or room; others say nothing."""
    if "reel" in caption:
        return caption_details(start_time=datetime(2026, 12, 3), location=None)
    return nothing_from_caption()


def fake_flyer_reader(answer=None, qr_codes=(FORM,)):
    calls = []

    def read(post, details, club_name, college_name, posted_at):
        calls.append(post["post_id"])
        return {**parse_flyer_response(answer or flyer_answer()), "qr_codes": list(qr_codes)}

    read.calls = calls
    return read


def test_captionless_flyer_post_becomes_an_event(club):
    reader = fake_flyer_reader()
    raw = raw_posts(("1", 1_795_900_000, "", CDN))

    result = process_club_posts(club, raw, 5, extractor=caption_only_extractor, now=NOW, flyer_reader=reader)

    assert reader.calls == ["1"]
    assert (result["flyer_reads"], result["flyers_used"], result["flyer_errors"]) == (1, 1, 0)
    event = Event.query.one()
    assert event.title == "Sip N' Chat"
    assert event.start_time == datetime(2026, 12, 3, 16, 0)
    assert event.location == "Hunter West 714"
    assert event.is_free_food and event.google_form_url == FORM


def test_flyer_fills_in_the_event_a_reel_already_created(club):
    # The issue: a reel created the event without time/room, the flyer post had them.
    reader = fake_flyer_reader(flyer_answer(title="Sip N Chat"))
    raw = raw_posts(
        ("1", 1_795_850_000, "sip n chat reel thursday!", None),  # reel, no image to read
        ("2", 1_795_900_000, "", CDN),                           # flyer post, no caption
    )

    result = process_club_posts(club, raw, 5, extractor=caption_only_extractor, now=NOW, flyer_reader=reader)

    assert reader.calls == ["2"]
    assert len(result["events"]) == 1 and result["duplicate_events"] == 1
    event = Event.query.one()
    assert event.location == "Hunter West 714"
    assert event.start_time == datetime(2026, 12, 3, 16, 0)  # reel only had the date
    assert event.end_time == datetime(2026, 12, 3, 18, 0)
    assert event.google_form_url == FORM


def test_complete_caption_never_calls_vision(club):
    reader = fake_flyer_reader()
    complete = lambda *args: caption_details()  # noqa: E731
    process_club_posts(club, raw_posts(("1", 1_795_900_000, "all details", CDN)), 5,
                       extractor=complete, now=NOW, flyer_reader=reader)
    assert reader.calls == []


def test_pipeline_reports_caption_flyer_mismatch(club, caplog):
    reader = fake_flyer_reader()
    extractor = lambda *args: caption_details(start_time=datetime(2026, 12, 2, 16), location=None)
    result = process_club_posts(club, raw_posts(("1", 1_795_900_000, "all details", CDN)), 5,
                                extractor=extractor, now=NOW, flyer_reader=reader)
    assert result["flyer_mismatches"] == 1
    assert "Possible caption/flyer mismatch for post 1: start_time" in caplog.text
    event = Event.query.one()
    assert event.start_time == datetime(2026, 12, 2, 16)
    assert event.end_time is None


def test_not_a_flyer_photo_is_still_not_an_event(club):
    reader = fake_flyer_reader(flyer_answer(is_flyer=False), qr_codes=())
    result = process_club_posts(club, raw_posts(("1", 1_795_900_000, "", CDN)), 5,
                                extractor=caption_only_extractor, now=NOW, flyer_reader=reader)
    assert result["not_events"] == 1 and result["flyers_used"] == 0
    assert Event.query.count() == 0


def test_vision_failure_falls_back_to_caption_and_keeps_going(club):
    def broken(*args):
        raise ExtractionError("every flyer vision provider failed")

    raw = raw_posts(("1", 1_795_850_000, "", CDN), ("2", 1_795_900_000, "", CDN))
    result = process_club_posts(club, raw, 5, extractor=caption_only_extractor, now=NOW, flyer_reader=broken)

    assert result["error"] is None  # the scan isn't stalled
    assert result["flyer_errors"] == 2 and result["not_events"] == 2


def test_past_event_on_flyer_is_skipped(club):
    reader = fake_flyer_reader(flyer_answer(start_time="2026-11-01T16:00:00", end_time=None))
    result = process_club_posts(club, raw_posts(("1", 1_795_900_000, "", CDN)), 5,
                                extractor=caption_only_extractor, now=NOW, flyer_reader=reader)
    assert result["past_events"] == 1 and Event.query.count() == 0
