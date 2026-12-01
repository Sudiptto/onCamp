"""Groups posts about the same event, or fixes a wrong group. Events are never edited or deleted.

Usage (from backend):
    python link_events.py --create-tables       # once, on a database that already exists
    python link_events.py                       # preview: current groups and pairs to ask
    python link_events.py --run                 # ask the AI about new pairs
    python link_events.py --split POST_A POST_B # keep these two separate
"""

import argparse

from dotenv import load_dotenv

from app import create_app
from app.extensions import db
from app.models import EventCohost, EventMatch
from app.services.event_matching import group_events, pairs_to_ask
from jobs.post_extraction.matcher import load_answers, match_events, save_answer, upcoming_by_day


def create_tables():
    # production doesn't create tables on startup, checkfirst makes it ok to rerun
    for model in (EventMatch, EventCohost):
        model.__table__.create(bind=db.engine, checkfirst=True)


def preview():
    waiting = 0
    for events, _names in upcoming_by_day():
        approved, answered = load_answers(events)
        for group in group_events(events, approved, answered):
            if len(group) > 1:
                print(f"{group[0].start_time:%Y-%m-%d}  one card:")
                for event in group:
                    print(f"    {event.key}  {event.club_name}: {event.title!r}")
        for first, second in pairs_to_ask(events, approved, answered):
            waiting += 1
            print(
                f"to ask  {first.start_time:%Y-%m-%d}  {first.key} {first.title!r} ({first.club_name})"
                f"  <->  {second.key} {second.title!r} ({second.club_name})"
            )
    print(f"\n{waiting} pair(s) to ask. Use --run to ask the AI.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Group posts about the same event.")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--create-tables", action="store_true")
    action.add_argument("--run", action="store_true", help="ask the AI and save its answers")
    action.add_argument("--split", nargs=2, metavar=("POST_A", "POST_B"))
    parser.add_argument("--max-calls", type=int, default=100, help="AI call limit with --run")
    args = parser.parse_args(argv)

    load_dotenv()
    app = create_app()
    with app.app_context():
        if args.create_tables:
            create_tables()
            print("event_matches and event_cohosts are ready.")
        elif args.split:
            if args.split[0] == args.split[1]:
                parser.error("--split needs two different post ids")
            save_answer(*args.split, False, "split by hand", None, manual=True)
            print("Saved. These two will be shown separately.")
        elif args.run:
            print(match_events(max_calls=args.max_calls))
            preview()
        else:
            preview()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
