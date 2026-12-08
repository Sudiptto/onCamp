"""Add signup source tracking to an existing database; safe to run more than once.

Run before deploying the updated backend:
    python add_signup_source.py
"""

from dotenv import load_dotenv
from sqlalchemy import inspect, text

from app import create_app
from app.extensions import db


def upgrade() -> list[str]:
    columns = {column["name"] for column in inspect(db.engine).get_columns("users")}
    if "signup_source" in columns:
        return []
    with db.engine.begin() as connection:
        connection.execute(text("ALTER TABLE users ADD COLUMN signup_source VARCHAR(32)"))
    return ["added users.signup_source"]


if __name__ == "__main__":
    load_dotenv()
    with create_app({"AUTO_CREATE_TABLES": False}).app_context():
        print("\n".join(upgrade()) or "Already up to date.")
