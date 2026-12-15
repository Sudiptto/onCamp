"""Adds what cancelled/changed event tracking needs to a database that already exists. Safe to run more than once.

create_all() makes new tables but never changes existing ones, so production needs this once before deploying:
    python add_event_status.py          (from backend)
"""

from dotenv import load_dotenv
from sqlalchemy import inspect, text

from app import create_app
from app.extensions import db

COLUMNS = {
    "events": {
        "status": "VARCHAR(20) NOT NULL DEFAULT 'active'",
        "status_note": "TEXT",
        "previous_values": "TEXT",
        "caption_hash": "VARCHAR(64)",
        "posted_at": "TIMESTAMP",
        "missed_checks": "INTEGER NOT NULL DEFAULT 0",
    },
    "archived_events": {
        "status": "VARCHAR(20) NOT NULL DEFAULT 'active'",
    },
}


def upgrade() -> list[str]:
    """Returns what it changed, empty if the database was already up to date."""
    changed = []
    inspector = inspect(db.engine)
    for table, columns in COLUMNS.items():
        have = {column["name"] for column in inspector.get_columns(table)}
        for name, definition in columns.items():
            if name in have:
                continue
            with db.engine.begin() as connection:
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {definition}"))
            changed.append(f"added {table}.{name}")
    return changed


if __name__ == "__main__":
    load_dotenv()
    with create_app({"AUTO_CREATE_TABLES": False}).app_context():
        print("\n".join(upgrade()) or "Already up to date.")
