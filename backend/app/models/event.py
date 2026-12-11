from datetime import date, datetime, time, timedelta

from app.extensions import db


class Event(db.Model):
    """An upcoming event pulled from a club's Instagram post.

    Only upcoming events live here. Once an event has passed it is moved to
    archived_events (see app/services/event_archive.py).
    """

    __tablename__ = "events"

    id = db.Column(db.Integer, primary_key=True)
    club_id = db.Column(db.Integer, db.ForeignKey("clubs.id"), nullable=False)
    college_id = db.Column(db.Integer, db.ForeignKey("colleges.id"), nullable=False)
    # The Instagram post this event came from. Unique so one post can never create two events.
    post_id = db.Column(db.String(255), unique=True, nullable=True)
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=True)
    # Campus local time (America/New_York), stored without a timezone.
    start_time = db.Column(db.DateTime, nullable=True)
    end_time = db.Column(db.DateTime, nullable=True)
    location = db.Column(db.String(255), nullable=True)
    is_free_food = db.Column(db.Boolean, default=False)
    google_form_url = db.Column(db.String(500), nullable=True)
    source_url = db.Column(db.String(500), nullable=True)
    # Shared by posts about the same event (co-hosts each posting it). Set to the first post's id. Null = on its own.
    group_key = db.Column(db.String(255), nullable=True, index=True)
    created_at = db.Column(db.DateTime, server_default=db.func.now())
    # active, needs_confirmation, changed or cancelled. See app/services/event_changes.py.
    status = db.Column(db.String(20), nullable=False, default="active", server_default="active")
    # what the site shows next to the event when it isn't plain active
    status_note = db.Column(db.Text, nullable=True)
    # json of what the event said before the last change, so a wrong update can be put back by hand
    previous_values = db.Column(db.Text, nullable=True)
    # fingerprint of the caption when we last read it, so an edit shows up without calling the AI
    caption_hash = db.Column(db.String(64), nullable=True)
    # when the source post was published (naive UTC), to know if it should still be on the club's page
    posted_at = db.Column(db.DateTime, nullable=True)
    # scans in a row where the source post was missing from the club's page
    missed_checks = db.Column(db.Integer, nullable=False, default=0, server_default="0")

    __table_args__ = (
        # A reminder post ("Intro to Git is tomorrow!") is a new post_id, so post_id alone
        # can't catch it. Same club + same title (any capitalization) + same day = the same
        # event, so the database refuses a second copy. Built on expressions, so it needs no
        # extra column and works on both PostgreSQL and SQLite.
        db.Index(
            "uq_events_club_title_day",
            club_id,
            db.func.lower(title),
            db.func.date(start_time),
            unique=True,
        ),
        # The app's main question is "what's coming up at this college?", so it can jump
        # straight to one college's events in time order instead of scanning every row.
        db.Index("ix_events_college_start", college_id, start_time),
    )

    # The club's name and photo come from the club's own row, so they aren't copied here.
    club = db.relationship("Club", backref=db.backref("events", lazy="dynamic"))
    # Saves point at an event. When the event is archived (deleted from this table),
    # its saves go with it instead of pointing at a row that no longer exists.
    saves = db.relationship(
        "SavedEvent", back_populates="event", cascade="all, delete-orphan", passive_deletes=False
    )

    @classmethod
    def same_day_events(cls, club_id: int, start_time: datetime):
        # all of one club's events on that day
        return cls.on_day(start_time).filter(cls.club_id == club_id).all()

    @classmethod
    def on_day(cls, start_time: datetime):
        # A range instead of date(start_time) so the database can use an index on start_time.
        day = datetime.combine(start_time.date(), time.min)
        return cls.query.filter(cls.start_time >= day, cls.start_time < day + timedelta(days=1)).order_by(cls.id)

    @classmethod
    def find_duplicate(cls, club_id: int, title: str, start_time: datetime):
        # Looser than uq_events_club_title_day, which only catches the exact same title.
        # Imported here so loading models doesn't pull the services package in first.
        from app.services.event_dedupe import titles_match

        return next(
            (event for event in cls.same_day_events(club_id, start_time) if titles_match(event.title, title)),
            None,
        )

    @classmethod
    def upcoming(cls, college_id: int, today: date, until: date | None = None):
        """One college's events from `today` (campus date) onward, soonest first.

        Starts at midnight so a date-only event (stored at 00:00) still shows on its own day.
        `until` is inclusive: events on that day are kept.
        """
        query = cls.query.filter(
            cls.college_id == college_id,
            cls.start_time >= datetime.combine(today, time.min),
        )
        if until is not None:
            query = query.filter(cls.start_time < datetime.combine(until + timedelta(days=1), time.min))
        return query.order_by(cls.start_time, cls.id)

    def to_dict(self):
        return {
            "id": self.id,
            "club_id": self.club_id,
            "title": self.title,
            "description": self.description,
            "start_time": self.start_time.isoformat() if self.start_time else None,
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "location": self.location,
            "is_free_food": self.is_free_food,
            "google_form_url": self.google_form_url,
            "source_url": self.source_url,
            "status": self.status or "active",
            "status_note": self.status_note,
        }
