from app.extensions import db


class SaveLog(db.Model):
    """One row per save or unsave, never updated or deleted.

    saved_events only holds current saves of upcoming events (archiving an event deletes its
    saves), so this is what keeps the history for counting impact.
    """

    __tablename__ = "save_log"

    id = db.Column(db.Integer, primary_key=True)
    # no foreign keys on purpose, so archiving an event or club never erases the history
    user_id = db.Column(db.Integer, nullable=False)
    event_id = db.Column(db.Integer, nullable=False)
    club_id = db.Column(db.Integer, nullable=True)
    action = db.Column(db.String(10), nullable=False)  # "save" | "unsave"
    created_at = db.Column(db.DateTime, server_default=db.func.now(), nullable=False, index=True)
