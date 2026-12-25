"""Use one Lurk post fetch for activity classification and event extraction."""

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from flask import Flask
from sqlalchemy import or_

from app import create_app
from app.extensions import db
from app.models import Club, ClubActivity, ClubPostCheckpoint
from app.services.event_archive import archive_past_events
from app.services.lurk_client import LurkAPIError, LurkClient, USER_POSTS_PAGE_SIZE
from jobs.activity_check.buckets import ACTIVE_WINDOW_DAYS, classify_activity
from jobs.activity_check.posts import parse_latest_post
from jobs.lurk.posts import lurk_posts_to_medias
from jobs.post_extraction.club_posts import process_club_posts
from jobs.post_extraction.posts import extract_recent_posts
from sync_club_activity import sync_club_activity, to_db_time

logger = logging.getLogger(__name__)
BATCH_SIZE = 10
RETRY_DELAY = timedelta(hours=1)


def _validated_page(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw.get("has_next_page"), bool):
        raise LurkAPIError("Lurk post response is missing pagination metadata.")
    medias = lurk_posts_to_medias(raw)
    posts = extract_recent_posts(medias, count=len(raw["posts"]))
    if len(posts) != len(raw["posts"]) or any(not post["post_id"] for post in posts):
        raise LurkAPIError("Lurk post response contains a post without an ID or timestamp.")
    return medias


def _fetch_posts(
    client: LurkClient, username: str, checkpoint: ClubPostCheckpoint | None, now: datetime
) -> tuple[dict[str, Any], dict[str, Any]]:
    cutoff = (
        checkpoint.last_post_at.replace(tzinfo=timezone.utc)
        if checkpoint and checkpoint.last_post_at
        else now - timedelta(days=ACTIVE_WINDOW_DAYS)
    )
    raw = client.get_user_posts(username, first=USER_POSTS_PAGE_SIZE)
    medias = _validated_page(raw)
    items = medias["items"]
    if not items and raw["has_next_page"]:
        raise LurkAPIError("Lurk post response has an empty page with more pages indicated.")

    latest = parse_latest_post(medias)
    if classify_activity(latest["taken_at"] if latest else None, now)["status"] != "active":
        return medias, medias

    # Pinned posts can lead the page, so compare its last provider-ordered post.
    last_post = extract_recent_posts({"items": [items[-1]]}, count=1)[0]
    if raw["has_next_page"] and datetime.fromisoformat(last_post["taken_at"]) >= cutoff:
        logger.warning(
            "One-page limit for @%s may skip unprocessed posts older than the fetched page.",
            username,
        )
    if len(items) > USER_POSTS_PAGE_SIZE:
        logger.warning("Lurk returned more than %s posts for @%s; only the newest are processed.",
                       USER_POSTS_PAGE_SIZE, username)

    if not (checkpoint and checkpoint.last_post_at):
        items = [
            item for item in items
            if datetime.fromisoformat(
                extract_recent_posts({"items": [item]}, count=1)[0]["taken_at"]
            ) >= cutoff
        ]
    return medias, {"items": items}


def _defer_retry(club: Club, now: datetime) -> None:
    activity = ClubActivity.query.filter_by(club_id=club.id).first()
    if activity is None:
        activity = ClubActivity(club_id=club.id, college_id=club.college_id, status="error")
        db.session.add(activity)
    activity.next_check_at = to_db_time(now + RETRY_DELAY)
    db.session.commit()


def run_coordinated_sweep(
    app: Flask | None = None,
    client: LurkClient | None = None,
    now: datetime | None = None,
    limit: int = BATCH_SIZE,
) -> dict[str, int]:
    """Process a bounded batch of due clubs across all colleges."""
    if limit < 1:
        raise ValueError("Sweep batch size must be positive.")
    if app is None:
        database_url = os.getenv("DATABASE_URL", "")
        if not database_url or database_url.lower().startswith("sqlite"):
            raise RuntimeError("Set DATABASE_URL to a persistent PostgreSQL database before scheduling sweeps.")
        app = create_app()
    client = client or LurkClient()
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Sweep time must include a timezone.")
    now = now.astimezone(timezone.utc)

    with app.app_context():
        archived_events = archive_past_events(now)
        due = (
            Club.query.outerjoin(ClubActivity, ClubActivity.club_id == Club.id)
            .filter(or_(ClubActivity.id.is_(None), ClubActivity.next_check_at.is_(None),
                        ClubActivity.next_check_at <= to_db_time(now)))
            .order_by(db.func.coalesce(ClubActivity.next_check_at, datetime.min), Club.id)
        )
        due_count = due.order_by(None).count()
        clubs = due.limit(limit).all()
        summary = {"due": due_count, "selected": len(clubs), "checked": 0, "events": 0,
                   "failed": 0, "archived_events": archived_events,
                   "cancelled": 0, "changed": 0, "flagged": 0, "credits_by_club": {}}
        for club in clubs:
            checkpoint = ClubPostCheckpoint.query.filter_by(club_id=club.id).first()
            try:
                credits_before = client.credits_charged
                first, medias = _fetch_posts(client, club.instagram_handle, checkpoint, now)
                summary["credits_by_club"][club.instagram_handle] = client.credits_charged - credits_before
                latest = parse_latest_post(first)
                last_post_at = latest["taken_at"] if latest else None
                record = {
                    "user_id": club.instagram_user_id,
                    "username": club.instagram_handle,
                    "last_post_at": last_post_at.isoformat() if last_post_at else None,
                    "last_post_id": latest["post_id"] if latest else None,
                    **classify_activity(last_post_at, now),
                }
                if record["status"] == "active":
                    result = process_club_posts(
                        club, medias, min(len(medias["items"]), USER_POSTS_PAGE_SIZE), now=now
                    )
                    if result["error"]:
                        logger.error("Event extraction failed for @%s: %s", club.instagram_handle, result["error"])
                        _defer_retry(club, now)
                        summary["failed"] += 1
                        continue
                    summary["events"] += len(result["events"])
                    summary["cancelled"] += result["events_cancelled"]
                    summary["changed"] += result["events_changed"]
                    summary["flagged"] += result["events_flagged"]
                sync_club_activity([record], now=now)
                summary["checked"] += 1
            except LurkAPIError as exc:
                logger.error("Lurk sweep failed for @%s: %s", club.instagram_handle, exc)
                if exc.status_code in {403, 404, 410}:
                    sync_club_activity([], now=now, errors=[{
                        "user_id": club.instagram_user_id,
                        "username": club.instagram_handle,
                        "status_code": exc.status_code,
                    }])
                else:
                    _defer_retry(club, now)
                summary["failed"] += 1
                if exc.status_code in {401, 402, 429}:
                    break
        summary["credits"] = client.credits_charged
        return summary
