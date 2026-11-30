import re
from typing import Any
from urllib.parse import urlsplit

from jobs.activity_check.posts import _taken_at

DEFAULT_POST_COUNT = 3
# Instagram shortcodes are letters, digits, "_" and "-".
_SHORTCODE = re.compile(r"[A-Za-z0-9_-]{1,64}")
_INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com"}
MEDIA_TYPES = {1: "photo", 2: "video", 8: "carousel"}


def _caption_text(item: dict[str, Any]) -> str:
    caption = item.get("caption") or item.get("caption_text") or ""
    if isinstance(caption, dict):
        caption = caption.get("text") or ""
    return caption if isinstance(caption, str) else ""


def _image_url(item: dict[str, Any]) -> str | None:
    if isinstance(item.get("thumbnail_url"), str):
        return item["thumbnail_url"]
    candidates = (item.get("image_versions2") or {}).get("candidates") or []
    return candidates[0].get("url") if candidates and isinstance(candidates[0], dict) else None


def _image_urls(item: dict[str, Any]) -> list[str]:
    """Every image we know for the post (carousel slides in order), first one = cover."""
    urls: list[str] = []
    given = item.get("image_urls")
    if isinstance(given, list):
        urls += [url for url in given if isinstance(url, str) and url]
    for child in item.get("carousel_media") or []:
        if isinstance(child, dict) and (url := _image_url(child)):
            urls.append(url)
    cover = _image_url(item)
    if cover:
        urls.insert(0, cover)
    return list(dict.fromkeys(urls))


def post_url(code: Any, permalink: Any) -> str:
    """The link to the original post, or "" if the API gave us nothing safe.

    The link ends up as an <a href> on the site, so it must be an https Instagram URL.
    A `javascript:` or other odd value from an upstream API is dropped, not stored.
    """
    if isinstance(code, str) and _SHORTCODE.fullmatch(code):
        return f"https://www.instagram.com/p/{code}/"
    if isinstance(permalink, str):
        parts = urlsplit(permalink.strip())
        if parts.scheme == "https" and parts.hostname in _INSTAGRAM_HOSTS:
            return parts.geturl()
    return ""


def normalize_post(item: dict[str, Any]) -> dict[str, Any] | None:
    """Pull the fields we care about out of one raw media item; None if it has no usable timestamp."""
    taken_at = _taken_at(item)
    if taken_at is None:
        return None
    code = item.get("code") or item.get("short_code") or ""
    media_type = item.get("media_type")
    return {
        "post_id": str(item.get("pk") or item.get("id") or ""),
        "post_code": code,
        "post_url": post_url(code, item.get("permalink")),
        "taken_at": taken_at.isoformat(),
        "media_type": MEDIA_TYPES.get(media_type, media_type),
        "caption": _caption_text(item),
        "image_url": _image_url(item),
        "image_urls": _image_urls(item),
        "like_count": item.get("like_count"),
        "comment_count": item.get("comment_count"),
    }


def extract_recent_posts(response: Any, count: int = DEFAULT_POST_COUNT) -> list[dict[str, Any]]:
    """Return the newest `count` posts (newest first) from a flat /gql/user/medias response."""
    items = response.get("items") if isinstance(response, dict) else None
    posts = [post for item in items or [] if isinstance(item, dict) and (post := normalize_post(item))]
    # Pinned posts can sit at the top of the grid, so sort by timestamp instead of trusting order.
    posts.sort(key=lambda post: post["taken_at"], reverse=True)
    return posts[:count]
