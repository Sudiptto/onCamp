from app.extensions import db


class EventCohost(db.Model):
    """Another club on the same Instagram post (a collab post shows up on both accounts with one post id)."""

    __tablename__ = "event_cohosts"

    post_id = db.Column(db.String(255), primary_key=True)
    # no foreign key on purpose, a leftover row shouldn't block archiving a club
    club_id = db.Column(db.Integer, primary_key=True, autoincrement=False)
    created_at = db.Column(db.DateTime, server_default=db.func.now(), nullable=False)
