from app.extensions import db


class EventMatch(db.Model):
    """Whether two posts are about the same event.

    Uses Instagram post ids since those don't change when an event gets archived. Delete the row or set same_event to
    false and the two show separately again.
    """

    __tablename__ = "event_matches"

    post_id_a = db.Column(db.String(255), primary_key=True)  # smaller id goes first
    post_id_b = db.Column(db.String(255), primary_key=True)
    same_event = db.Column(db.Boolean, nullable=False)
    reason = db.Column(db.String(500), nullable=True)
    # hash of both events' details, if they change we ask again
    fingerprint = db.Column(db.String(64), nullable=True)
    # set with link_events.py --split, the AI can't override it
    is_manual = db.Column(db.Boolean, nullable=False, default=False)
    decided_at = db.Column(db.DateTime, server_default=db.func.now(), nullable=False)


class EventCohost(db.Model):
    """A second club on the same Instagram post (collab post)."""

    __tablename__ = "event_cohosts"

    post_id = db.Column(db.String(255), primary_key=True)
    # no foreign key on purpose, a leftover row shouldn't block archiving a club
    club_id = db.Column(db.Integer, primary_key=True, autoincrement=False)
    created_at = db.Column(db.DateTime, server_default=db.func.now(), nullable=False)
