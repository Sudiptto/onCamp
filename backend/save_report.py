"""Saves over time, from save_log. Read-only.

Usage (from backend):
    python save_report.py --setup      # once per database: creates save_log, copies in current saves
    python save_report.py              # 3-day windows since the first save
    python save_report.py --days 7     # weekly windows
"""

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from sqlalchemy import inspect

from app import create_app
from app.extensions import db
from app.models import Club, Event, SavedEvent, SaveLog


def setup() -> str:
    """Creates save_log and backfills the saves that exist today. Safe to run more than once."""
    if inspect(db.engine).has_table(SaveLog.__tablename__):
        return "save_log already exists."
    SaveLog.__table__.create(bind=db.engine)
    # Saves on events that were already archived are gone, so history starts with what's left.
    rows = SavedEvent.query.join(Event).with_entities(
        SavedEvent.user_id, SavedEvent.event_id, Event.club_id, SavedEvent.created_at
    ).all()
    for user_id, event_id, club_id, created_at in rows:
        db.session.add(SaveLog(user_id=user_id, event_id=event_id, club_id=club_id,
                               action="save", created_at=created_at))
    db.session.commit()
    return f"Created save_log with {len(rows)} existing saves."


def build_report(days: int = 3, now: datetime | None = None) -> dict:
    logs = SaveLog.query.order_by(SaveLog.created_at, SaveLog.id).all()
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)  # stored times are naive UTC
    saves = [log for log in logs if log.action == "save"]
    report = {
        "total_saves": len(saves),
        "unsaves": sum(log.action == "unsave" for log in logs),
        "unique_savers": len({log.user_id for log in saves}),
        "windows": [],
        "top_clubs": [],
    }
    if not saves:
        return report

    first_seen: dict[int, datetime] = {}
    for log in saves:
        first_seen.setdefault(log.user_id, log.created_at)

    start = saves[0].created_at.replace(hour=0, minute=0, second=0, microsecond=0)
    step = timedelta(days=days)
    while start <= now:
        end = start + step
        in_window = [log for log in saves if start <= log.created_at < end]
        report["windows"].append({
            "from": start.date().isoformat(),
            "to": (end - timedelta(days=1)).date().isoformat(),
            "saves": len(in_window),
            "unique_savers": len({log.user_id for log in in_window}),
            "first_time_savers": sum(start <= seen < end for seen in first_seen.values()),
        })
        start = end

    by_club = Counter(log.club_id for log in saves if log.club_id is not None)
    handles = dict(Club.query.filter(Club.id.in_(by_club)).with_entities(Club.id, Club.instagram_handle))
    report["top_clubs"] = [(handles.get(club_id, f"club {club_id}"), count)
                           for club_id, count in by_club.most_common(10)]
    return report


def print_report(report: dict, days: int) -> None:
    print(f"All time: {report['total_saves']} saves by {report['unique_savers']} students"
          f" ({report['unsaves']} unsaves)\n")
    print(f"Every {days} days (dates in UTC):")
    print(f"{'window':<25}{'saves':>7}{'savers':>8}{'new':>6}")
    for w in report["windows"]:
        print(f"{w['from'] + ' to ' + w['to']:<25}{w['saves']:>7}{w['unique_savers']:>8}{w['first_time_savers']:>6}")
    if report["top_clubs"]:
        print("\nMost-saved clubs:")
        for handle, count in report["top_clubs"]:
            print(f"  @{handle}: {count}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=3, help="window size in days (default 3)")
    parser.add_argument("--setup", action="store_true", help="create save_log once and copy in current saves")
    args = parser.parse_args()
    load_dotenv()
    with create_app({"AUTO_CREATE_TABLES": False}).app_context():
        if args.setup:
            print(setup())
        else:
            print_report(build_report(max(args.days, 1)), max(args.days, 1))
