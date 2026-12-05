"""Read event details off a flyer image when the caption leaves them out (issue #39).

Many club posts put the date, time and room on the flyer and leave the caption empty or
vague ("link in bio!"). The caption extractor can't see those, so the post is skipped as
undated, or a reminder post never fills in the room.

How it fits in:

1. The cheap caption extraction runs first, as before.
2. needs_flyer_read() decides whether the caption left gaps (no event, no date, date but
   no time, or no location) and the post has an image. Complete captions never hit vision.
3. read_post_flyer() downloads up to MAX_IMAGES images, decodes QR codes locally with
   zxing-cpp (free, exact, and more reliable than asking an LLM to read a QR), shrinks
   each image, and asks a cheap vision model for the same fields as the caption prompt plus
   `is_flyer`. Providers are tried in order until one answers.
4. Caption/flyer conflicts are logged for review. merge_flyer_details() keeps everything
   the caption already had and only fills gaps.

Vision failures never block the club's scan: the caption result is used, as before.

Providers (all OpenAI-compatible, configured with env vars):
- deepseek: `deepseek-flash` (V4.1 Flash) takes images on the normal chat endpoint and uses
  the DEEPSEEK_API_KEY we already have. Each image costs at most 1024 input tokens.
- gemini: `gemini-2.5-flash-lite` via Google's OpenAI-compatible endpoint. Has a free tier,
  so it's a good fallback (or primary) by setting GEMINI_API_KEY.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import sys
from dataclasses import dataclass
from datetime import datetime, time, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import requests
from openai import OpenAI
from PIL import Image, ImageOps, UnidentifiedImageError

from jobs.ai.club_filter import REQUEST_TIMEOUT_SECONDS
from jobs.post_extraction.ai import (
    CAMPUS_TIMEZONE,
    ExtractionError,
    clean_extraction,
    find_google_form_url,
    load_json_object,
)

try:  # QR decoding is optional at import time so the web app never fails to boot over it.
    import zxingcpp
except ImportError:  # pragma: no cover - exercised only when the wheel is missing
    zxingcpp = None

logger = logging.getLogger(__name__)

FLYER_PROMPT_PATH = Path(__file__).parent / "flyer_prompt.md"

MAX_IMAGES = 3  # first slides of a carousel; the flyer is almost always slide 1 or 2
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000  # refuse decompression bombs before decoding
SEND_MAX_SIDE = 1536  # flyer text stays legible; keeps each image near the 1024-token cap
DOWNLOAD_TIMEOUT = (5, 20)
# Instagram media lives on these CDNs. The URL comes from a third-party API, so we only
# fetch from hosts we expect instead of any URL it hands us. Extend with FLYER_IMAGE_HOSTS.
DEFAULT_IMAGE_HOSTS = ("cdninstagram.com", "fbcdn.net")

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_PROVIDER_ORDER = "deepseek,gemini"


@dataclass(frozen=True)
class VisionProvider:
    name: str
    base_url: str
    api_key: str
    model: str


# ---------------------------------------------------------------- configuration


def flyer_vision_enabled() -> bool:
    return os.getenv("FLYER_VISION_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}


def vision_providers() -> list[VisionProvider]:
    """Providers with a key set, in FLYER_VISION_PROVIDERS order (default deepseek,gemini)."""
    known = {
        "deepseek": lambda: VisionProvider(
            "deepseek",
            os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            os.getenv("DEEPSEEK_API_KEY", ""),
            # Separate from DEEPSEEK_MODEL: older text-only names like deepseek-chat reject images.
            os.getenv("FLYER_DEEPSEEK_MODEL", "deepseek-flash"),
        ),
        "gemini": lambda: VisionProvider(
            "gemini",
            os.getenv("GEMINI_BASE_URL", GEMINI_OPENAI_BASE_URL),
            os.getenv("GEMINI_API_KEY", ""),
            os.getenv("FLYER_GEMINI_MODEL", "gemini-2.5-flash-lite"),
        ),
    }
    order = os.getenv("FLYER_VISION_PROVIDERS", DEFAULT_PROVIDER_ORDER)
    providers = []
    for name in (part.strip().lower() for part in order.split(",")):
        if name in known and (provider := known[name]()).api_key:
            providers.append(provider)
        elif name and name not in known:
            logger.warning("Unknown flyer vision provider %r ignored", name)
    return providers


def _allowed_hosts() -> tuple[str, ...]:
    extra = tuple(h.strip().lower() for h in os.getenv("FLYER_IMAGE_HOSTS", "").split(",") if h.strip())
    return DEFAULT_IMAGE_HOSTS + extra


# ---------------------------------------------------------------- when to look


def _is_date_only(value: datetime | None) -> bool:
    return value is not None and value.time() == time(0, 0)


def needs_flyer_read(details: dict[str, Any], post: dict[str, Any]) -> bool:
    """True when the caption left a gap a flyer could fill and the post has an image."""
    if not post_image_urls(post):
        return False
    if not (details.get("is_event") and details.get("title")):
        return True
    start = details.get("start_time")
    return start is None or _is_date_only(start) or not details.get("location")


def post_image_urls(post: dict[str, Any]) -> list[str]:
    urls = post.get("image_urls") or ([post["image_url"]] if post.get("image_url") else [])
    return [url for url in urls if isinstance(url, str) and url][:MAX_IMAGES]


# ---------------------------------------------------------------- images


def download_image(url: str, allowed_hosts: tuple[str, ...] | None = None) -> bytes:
    """Fetch one image over https from an allowed host, capped at MAX_IMAGE_BYTES.

    Pass allowed_hosts=() to skip the host check (local CLI use only).
    """
    hosts = _allowed_hosts() if allowed_hosts is None else allowed_hosts
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError as exc:
        raise ExtractionError("invalid image URL") from exc
    if parts.scheme != "https" or not host or parts.username is not None or parts.password is not None:
        raise ExtractionError("refusing invalid or non-https image URL")
    if port not in (None, 443):
        raise ExtractionError("refusing image URL with non-https port")
    if hosts and not any(host == h or host.endswith("." + h) for h in hosts):
        raise ExtractionError(f"image host {host!r} is not in the allowed list")
    try:
        with requests.get(url, timeout=DOWNLOAD_TIMEOUT, stream=True, allow_redirects=False) as response:
            if 300 <= response.status_code < 400:
                raise ExtractionError("image redirects are not allowed")
            response.raise_for_status()
            try:
                declared = int(response.headers.get("Content-Length") or 0)
            except ValueError as exc:
                raise ExtractionError("invalid image Content-Length") from exc
            if declared < 0:
                raise ExtractionError("invalid image Content-Length")
            if declared > MAX_IMAGE_BYTES:
                raise ExtractionError(f"image is {declared} bytes, over the limit")
            data = bytearray()
            for chunk in response.iter_content(64 * 1024):
                data.extend(chunk)
                if len(data) > MAX_IMAGE_BYTES:
                    raise ExtractionError("image is over the size limit")
            return bytes(data)
    except requests.RequestException as exc:
        raise ExtractionError(f"image download failed ({type(exc).__name__})") from exc


def load_image(data: bytes) -> Image.Image:
    """Open image bytes safely, apply EXIF rotation, and return an RGB image."""
    try:
        with Image.open(io.BytesIO(data)) as probe:
            width, height = probe.size
        if width * height > MAX_IMAGE_PIXELS:
            raise ExtractionError(f"image is {width}x{height}, too large to decode")
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ExtractionError(f"not a readable image: {exc}") from exc
    image = ImageOps.exif_transpose(image)
    if image.mode in {"RGBA", "LA", "P"}:
        image = image.convert("RGBA")
        background = Image.new("RGB", image.size, "white")
        background.paste(image, mask=image.getchannel("A"))
        return background
    return image.convert("RGB")


def decode_codes(image: Image.Image) -> list[str]:
    """Text of every QR / matrix code in the image, in reading order, without duplicates."""
    if zxingcpp is None:
        logger.warning("zxing-cpp is not installed; skipping QR decoding")
        return []
    try:
        found = zxingcpp.read_barcodes(image, formats=zxingcpp.BarcodeFormat.AllMatrix)
    except Exception as exc:  # a decoder crash must not cost us the flyer
        logger.warning("QR decoding failed: %s", exc)
        return []
    texts: list[str] = []
    for code in found:
        text = (code.text or "").strip()
        if text and text not in texts:
            texts.append(text)
    return texts


def to_data_url(image: Image.Image) -> str:
    """Shrink to SEND_MAX_SIDE, re-encode as JPEG (drops metadata), and base64 it.

    We send bytes rather than the CDN link: Instagram links are signed and expire, and the
    model provider's servers may be refused by the CDN.
    """
    image = image.copy()
    image.info.clear()
    image.thumbnail((SEND_MAX_SIDE, SEND_MAX_SIDE))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=85, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


# ---------------------------------------------------------------- the model call


def parse_flyer_response(content: str) -> dict[str, Any]:
    data = load_json_object(content)
    if not isinstance(data.get("is_flyer"), bool):
        raise ExtractionError("flyer response must include a boolean is_flyer")
    fields = clean_extraction(data if data["is_flyer"] else {"is_event": False})
    # a poster can't cancel or move anything, "change" only means something for a caption
    fields.pop("change")
    return {"is_flyer": data["is_flyer"], **fields}


def _make_client(provider: VisionProvider) -> Any:
    return OpenAI(
        api_key=provider.api_key,
        base_url=provider.base_url,
        timeout=REQUEST_TIMEOUT_SECONDS,
        max_retries=1,
    )


def ask_vision_model(
    provider: VisionProvider,
    payload: dict[str, Any],
    data_urls: list[str],
    client_factory: Callable[[VisionProvider], Any] = _make_client,
) -> str:
    options: dict[str, Any] = {}
    if provider.name == "deepseek":
        options["extra_body"] = {"thinking": {"type": "disabled"}}
    content: list[dict[str, Any]] = [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]
    content += [{"type": "image_url", "image_url": {"url": url, "detail": "high"}} for url in data_urls]
    try:
        response = client_factory(provider).chat.completions.create(
            model=provider.model,
            temperature=0,
            max_tokens=600,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": FLYER_PROMPT_PATH.read_text(encoding="utf-8")},
                {"role": "user", "content": content},
            ],
            **options,
        )
    except Exception as exc:
        raise ExtractionError(f"{provider.name} vision request failed ({type(exc).__name__})") from exc
    usage = getattr(response, "usage", None)
    logger.info(
        "Flyer vision usage provider=%s model=%s images=%s prompt_tokens=%s completion_tokens=%s",
        provider.name, provider.model, len(data_urls),
        getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None),
    )
    if not response.choices:
        raise ExtractionError(f"{provider.name} vision response has no choices")
    return response.choices[0].message.content or ""


def read_flyer_images(
    images: list[Image.Image],
    caption: str,
    posted_at: datetime,
    club_name: str,
    college_name: str,
    providers: list[VisionProvider] | None = None,
    client_factory: Callable[[VisionProvider], Any] = _make_client,
) -> dict[str, Any]:
    """Decode QR codes, ask each provider in turn, and return the flyer fields + qr_codes."""
    if not images:
        raise ExtractionError("no images to read")
    providers = vision_providers() if providers is None else providers
    if not providers:
        raise ExtractionError("no flyer vision provider configured (set DEEPSEEK_API_KEY or GEMINI_API_KEY)")

    qr_codes: list[str] = []
    for image in images:
        qr_codes += [code for code in decode_codes(image) if code not in qr_codes]
    payload = {
        "club_name": club_name,
        "college_name": college_name,
        "posted_at": posted_at.isoformat(),
        "timezone": CAMPUS_TIMEZONE,
        "caption": caption or "",
        "qr_codes": qr_codes,
    }
    data_urls = [to_data_url(image) for image in images]

    errors = []
    for provider in providers:
        try:
            result = parse_flyer_response(ask_vision_model(provider, payload, data_urls, client_factory))
        except ExtractionError as exc:
            logger.warning("Flyer read with %s failed: %s", provider.name, exc)
            errors.append(str(exc))
            continue
        return {**result, "qr_codes": qr_codes, "provider": provider.name}
    raise ExtractionError("every flyer vision provider failed: " + " | ".join(errors))


def read_post_flyer(
    post: dict[str, Any],
    caption_details: dict[str, Any],
    club_name: str,
    college_name: str,
    posted_at: datetime,
    downloader: Callable[[str], bytes] = download_image,
    providers: list[VisionProvider] | None = None,
    client_factory: Callable[[VisionProvider], Any] = _make_client,
) -> dict[str, Any] | None:
    """Flyer fields for one post, or None when vision is off or no image could be loaded.

    Raises ExtractionError if images loaded but every model call failed.
    """
    if not flyer_vision_enabled():
        return None
    providers = vision_providers() if providers is None else providers
    if not providers:
        logger.warning("Flyer vision enabled but no provider is configured")
        return None
    images = []
    for url in post_image_urls(post):
        try:
            images.append(load_image(downloader(url)))
        except ExtractionError as exc:
            logger.warning("Skipping image for post %s: %s", post.get("post_id"), exc)
    if not images:
        return None
    return read_flyer_images(
        images, post.get("caption") or "", posted_at, club_name, college_name, providers, client_factory
    )


# ---------------------------------------------------------------- combining results


def _links(codes: list[str]) -> list[str]:
    return [code for code in codes if code.lower().startswith(("https://", "http://"))]


def flyer_mismatches(details: dict[str, Any], flyer: dict[str, Any] | None) -> list[str]:
    """Fields with independently extracted, conflicting caption and flyer values."""
    if not flyer or not flyer.get("is_flyer") or not flyer.get("is_event"):
        return []
    conflicts = []
    for field in ("start_time", "end_time"):
        caption_time, flyer_time = details.get(field), flyer.get(field)
        if caption_time and flyer_time:
            if caption_time.date() != flyer_time.date() or (
                not _is_date_only(caption_time) and not _is_date_only(flyer_time) and caption_time != flyer_time
            ):
                conflicts.append(field)
    caption_location, flyer_location = details.get("location"), flyer.get("location")
    if caption_location and flyer_location:
        if " ".join(caption_location.casefold().split()) != " ".join(flyer_location.casefold().split()):
            conflicts.append("location")
    return conflicts


def merge_flyer_details(details: dict[str, Any], flyer: dict[str, Any] | None) -> dict[str, Any]:
    """Fill the caption's gaps from the flyer. Anything the caption already has wins.

    One exception: if the caption only gave a date and the flyer has a time on that same
    date, the flyer's time is used. QR links become google_form_url (forms) or are added to
    the description so students can still reach an RSVP page.
    """
    merged = dict(details)
    codes = (flyer or {}).get("qr_codes") or []
    form_url = next((url for code in codes if (url := find_google_form_url(code))), None)
    if form_url:
        merged["google_form_url"] = form_url
    if not flyer or not flyer.get("is_flyer"):
        return merged

    merged["is_event"] = bool(details.get("is_event") or flyer.get("is_event"))
    for field in ("title", "description", "location"):
        merged[field] = details.get(field) or flyer.get(field)

    caption_start, flyer_start = details.get("start_time"), flyer.get("start_time")
    if caption_start is None:
        merged["start_time"] = flyer_start
    elif _is_date_only(caption_start) and flyer_start and flyer_start.date() == caption_start.date():
        merged["start_time"] = flyer_start
    same_start = not caption_start or not flyer_start or (
        caption_start.date() == flyer_start.date()
        and (_is_date_only(caption_start) or _is_date_only(flyer_start) or caption_start == flyer_start)
    )
    merged["end_time"] = details.get("end_time") or (flyer.get("end_time") if same_start else None)
    if merged["start_time"] and merged["end_time"] and merged["end_time"] < merged["start_time"]:
        merged["end_time"] = None
    merged["has_free_food"] = bool(details.get("has_free_food") or flyer.get("has_free_food"))

    other_links = [link for link in _links(codes) if not find_google_form_url(link)]
    if other_links and merged["is_event"]:
        extra = "\n".join(f"Link from flyer QR code: {link}" for link in other_links)
        merged["description"] = (f"{merged['description']}\n\n{extra}" if merged["description"] else extra)[:2000]
    return merged


# ---------------------------------------------------------------- manual check


def main(argv: list[str] | None = None) -> int:
    """Try the flyer reader on a local file or https URL:

        python -m jobs.post_extraction.flyer path/to/flyer.jpg --caption "see flyer!"
    """
    import argparse

    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Read event details from a flyer image.")
    parser.add_argument("images", nargs="+", help="Image file paths or https URLs")
    parser.add_argument("--caption", default="")
    parser.add_argument("--posted-at", default=None, help="ISO time the post went up (default: now, UTC)")
    parser.add_argument("--club", default="Test Club")
    parser.add_argument("--college", default="Hunter College")
    parser.add_argument("--provider", help="Only use this provider (deepseek or gemini)")
    args = parser.parse_args(argv)

    if args.provider:
        os.environ["FLYER_VISION_PROVIDERS"] = args.provider
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    posted_at = datetime.fromisoformat(args.posted_at) if args.posted_at else now
    try:
        images = [
            load_image(
                download_image(src, allowed_hosts=()) if src.startswith("https://") else Path(src).read_bytes()
            )
            for src in args.images
        ]
        result = read_flyer_images(images, args.caption, posted_at, args.club, args.college)
    except ExtractionError as exc:
        print(f"Flyer read failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
