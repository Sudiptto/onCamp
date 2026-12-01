from urllib.parse import quote

from flask import jsonify
from sqlalchemy import func

from app.api import api_bp
from app.extensions import db
from app.services.calendar_events import safe_link
from app.models import Club, College


def hunter_clubs():
    return db.session.query(Club).join(College, Club.college_id == College.id).filter(
        College.key == "hunter", Club.is_active.is_(True)
    )


@api_bp.get("/clubs")
def get_clubs():
    clubs = hunter_clubs().order_by(func.lower(Club.name), Club.id).all()
    response = jsonify({
        "clubs": [
            {
                "id": club.id,
                "name": club.name,
                "image": safe_link(club.profile_pic_url),
                "handle": club.instagram_handle,
                "link": f"https://www.instagram.com/{quote(club.instagram_handle, safe='')}/",
            }
            for club in clubs
        ]
    })
    response.headers["Cache-Control"] = "public, max-age=300"
    return response
