"""Adds what co-host grouping needs to a database that already exists. Safe to run more than once.

create_all() makes new tables but never changes existing ones, so production needs this once before deploying:
    python add_event_groups.py          (from backend)
"""

from dotenv import load_dotenv
from sqlalchemy import inspect, text

from app import create_app
from app.extensions import db
from app.models import EventCohost


def upgrade() -> list[str]:
    """Returns what it changed, empty if the database was already up to date."""
    changed = []
    inspector = inspect(db.engine)
    if not inspector.has_table(EventCohost.__tablename__):
        EventCohost.__table__.create(bind=db.engine)
        changed.append("created event_cohosts")
    for table in ("events", "archived_events"):
        if "group_key" in {column["name"] for column in inspector.get_columns(table)}:
            continue
        with db.engine.begin() as connection:
            connection.execute(text(f"ALTER TABLE {table} ADD COLUMN group_key VARCHAR(255)"))
            connection.execute(text(f"CREATE INDEX ix_{table}_group_key ON {table} (group_key)"))
        changed.append(f"added {table}.group_key")
    return changed


if __name__ == "__main__":
    load_dotenv()
    with create_app({"AUTO_CREATE_TABLES": False}).app_context():
        print("\n".join(upgrade()) or "Already up to date.")
