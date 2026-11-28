from app.extensions import db
from app.api import stats
from app.models import Club, College


def test_directory_lists_only_active_hunter_clubs_in_name_order(client, monkeypatch):
    monkeypatch.setitem(stats._cache, "data", None)
    db.session.add_all([
        College(id=1, key="hunter", name="Hunter College", seed_account="hunterusg"),
        College(id=2, key="other", name="Other College", seed_account="other"),
        Club(id=1, college_id=1, name="Zebra Club", instagram_handle="zebra", is_active=True),
        Club(id=2, college_id=1, name="Art Club", instagram_handle="art.club",
             profile_pic_url="https://example.com/art.jpg", is_active=True),
        Club(id=3, college_id=1, name="Inactive", instagram_handle="inactive", is_active=False),
        Club(id=4, college_id=2, name="Other", instagram_handle="other", is_active=True),
    ])
    db.session.commit()

    response = client.get("/api/clubs")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "public, max-age=300"
    assert response.get_json() == {"clubs": [
        {"id": 2, "name": "Art Club", "handle": "art.club",
         "image": "https://example.com/art.jpg", "link": "https://www.instagram.com/art.club/"},
        {"id": 1, "name": "Zebra Club", "handle": "zebra",
         "image": None, "link": "https://www.instagram.com/zebra/"},
    ]}
    assert client.get("/api/stats").get_json()["clubs"] == 2


def test_directory_is_empty_without_hunter_clubs(client):
    assert client.get("/api/clubs").get_json() == {"clubs": []}
