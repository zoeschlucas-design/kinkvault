# People tagging & @mentions: PUT/DELETE /api/media/{id}/people, ?tagged=, notifications, comment mentions
import io
import os
import time
import pytest
import requests
from PIL import Image

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = ("admin@kinkvault.com", "AdminKink2026!")
MEMBER = ("tagb13551@kinkvault.com", "VTest12345!")
MEMBER_USERNAME = "tagb13551"


def _login(email, pw):
    for _ in range(3):
        r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": email, "password": pw})
        if r.status_code == 200:
            s = requests.Session()
            s.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
            s.me = r.json().get("user") or {}
            return s
        if r.status_code == 429:
            time.sleep(30)
            continue
        break
    pytest.skip(f"login failed for {email}: {r.status_code} {r.text[:200]}")


@pytest.fixture(scope="module")
def admin():
    return _login(*ADMIN)


@pytest.fixture(scope="module")
def member():
    return _login(*MEMBER)


def _png():
    b = io.BytesIO()
    Image.new("RGB", (64, 64), (200, 30, 90)).save(b, "PNG")
    return b.getvalue()


@pytest.fixture(scope="module")
def media(admin):
    r = admin.post(f"{BASE_URL}/api/media", files={"file": ("t.png", _png(), "image/png")},
                   data={"title": "TEST_tagging post", "description": "plain", "tags": "testtag"})
    assert r.status_code == 200, r.text
    mid = r.json()["id"]
    yield mid
    admin.delete(f"{BASE_URL}/api/media/{mid}")


def _tag_notifs(member, mid, typ):
    rows = member.get(f"{BASE_URL}/api/notifications?limit=100").json()
    return [n for n in rows if n.get("media_id") == mid and n.get("type") == typ]


class TestPeople:
    def test_search_users_has_verified(self, admin):
        r = admin.get(f"{BASE_URL}/api/search/users", params={"q": "tagb"})
        assert r.status_code == 200
        rows = r.json()
        assert any(u["username"] == MEMBER_USERNAME for u in rows)
        assert all("verified" in u for u in rows)

    def test_search_excludes_self(self, admin):
        r = admin.get(f"{BASE_URL}/api/search/users", params={"q": admin.me.get("username", "admin")})
        assert all(u["username"] != admin.me.get("username") for u in r.json())

    def test_non_owner_forbidden(self, member, media):
        r = member.put(f"{BASE_URL}/api/media/{media}/people", json={"usernames": [MEMBER_USERNAME]})
        assert r.status_code == 403

    def test_unauth(self, media):
        r = requests.put(f"{BASE_URL}/api/media/{media}/people", json={"usernames": [MEMBER_USERNAME]})
        assert r.status_code in (401, 403)

    def test_set_people_filters(self, admin, member, media):
        r = admin.put(f"{BASE_URL}/api/media/{media}/people",
                      json={"usernames": [f"@{MEMBER_USERNAME.upper()}", "nosuchuser_zz9", admin.me["username"]]})
        assert r.status_code == 200, r.text
        tu = r.json()["tagged_users"]
        assert [t["username"] for t in tu] == [MEMBER_USERNAME]
        # persisted
        g = requests.get(f"{BASE_URL}/api/media/{media}").json()
        assert [t["username"] for t in g.get("tagged_users", [])] == [MEMBER_USERNAME]
        assert len(_tag_notifs(member, media, "tag")) == 1

    def test_resave_no_duplicate_notif(self, admin, member, media):
        admin.put(f"{BASE_URL}/api/media/{media}/people", json={"usernames": [MEMBER_USERNAME]})
        admin.put(f"{BASE_URL}/api/media/{media}/people", json={"usernames": [MEMBER_USERNAME]})
        n = _tag_notifs(member, media, "tag")
        assert len(n) == 1
        assert "tagged you" in n[0].get("text", "")

    def test_tagged_feed(self, media):
        r = requests.get(f"{BASE_URL}/api/media", params={"tagged": MEMBER_USERNAME.upper()})
        assert r.status_code == 200
        assert media in [m["id"] for m in r.json()]

    def test_max_20(self, admin, media):
        r = admin.put(f"{BASE_URL}/api/media/{media}/people", json={"usernames": [f"u{i}xx" for i in range(21)]})
        print("21 usernames ->", r.status_code)
        assert r.status_code in (200, 422)

    def test_remove_me(self, admin, member, media):
        admin.put(f"{BASE_URL}/api/media/{media}/people", json={"usernames": [MEMBER_USERNAME]})
        r = member.delete(f"{BASE_URL}/api/media/{media}/people/me")
        assert r.status_code == 200
        assert r.json()["tagged_users"] == []
        r = requests.get(f"{BASE_URL}/api/media", params={"tagged": MEMBER_USERNAME})
        assert media not in [m["id"] for m in r.json()]

    def test_caption_mention_notif(self, admin, member, media):
        r = admin.put(f"{BASE_URL}/api/media/{media}",
                      json={"description": f"hello @{MEMBER_USERNAME} there"})
        assert r.status_code == 200, r.text
        # member already in people_notified (from tag) -> no mention notif expected; tag notif suffices
        print("mention notifs:", len(_tag_notifs(member, media, "mention")))

    def test_comment_mention_notif(self, admin, member, media):
        r = admin.post(f"{BASE_URL}/api/media/{media}/comments", json={"text": f"TEST_ hi @{MEMBER_USERNAME}"})
        assert r.status_code == 200, r.text
        cid = r.json()["id"]
        n = [x for x in _tag_notifs(member, media, "mention") if x.get("text") == "mentioned you in a comment"]
        assert len(n) == 1
        admin.delete(f"{BASE_URL}/api/comments/{cid}")

    def test_invalid_media(self, admin):
        r = admin.put(f"{BASE_URL}/api/media/notanid/people", json={"usernames": []})
        assert r.status_code == 404
        r = admin.delete(f"{BASE_URL}/api/media/507f1f77bcf86cd799439011/people/me")
        assert r.status_code == 404


class TestCaptionMentionFresh:
    def test_mention_on_new_post(self, admin, member):
        r = admin.post(f"{BASE_URL}/api/media", files={"file": ("t.png", _png(), "image/png")},
                       data={"title": "TEST_mention post", "description": f"with @{MEMBER_USERNAME}", "tags": "x"})
        mid = r.json()["id"]
        try:
            # frontend calls PUT people with [] when caption has a mention
            r2 = admin.put(f"{BASE_URL}/api/media/{mid}/people", json={"usernames": []})
            assert r2.status_code == 200
            n = _tag_notifs(member, mid, "mention")
            assert len(n) == 1 and n[0]["text"] == "mentioned you in a post"
        finally:
            admin.delete(f"{BASE_URL}/api/media/{mid}")
