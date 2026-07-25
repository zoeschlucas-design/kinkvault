"""Tests for new iteration features: search/suggest, infinite-scroll pagination, following feed."""
import os
import io
import uuid
import pytest
import requests

BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or "https://passion-archive-2.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN_EMAIL = "admin@kinkvault.com"
ADMIN_PASSWORD = os.getenv("KV_ADMIN_PASSWORD", "AdminKink2026!")

PNG_BYTES = bytes.fromhex(
    "89504E470D0A1A0A0000000D49484452000000010000000108060000001F15C489"
    "0000000D49444154789C63F8CFC0F00F000301010050D9F4530000000049454E44AE426082"
)


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def user_a():
    """Creator user A — uploads media."""
    uname = "TESTa" + uuid.uuid4().hex[:6]
    r = requests.post(f"{API}/auth/register", json={
        "email": f"{uname}@kinkvault.com", "password": "Passw0rd!", "username": uname,
    })
    assert r.status_code == 200, r.text
    d = r.json()
    return {"id": d["user"]["id"], "username": d["user"]["username"], "token": d["token"]}


@pytest.fixture(scope="module")
def user_b():
    """Follower user B — follows A and views following feed."""
    uname = "TESTb" + uuid.uuid4().hex[:6]
    r = requests.post(f"{API}/auth/register", json={
        "email": f"{uname}@kinkvault.com", "password": "Passw0rd!", "username": uname,
    })
    assert r.status_code == 200, r.text
    d = r.json()
    return {"id": d["user"]["id"], "username": d["user"]["username"], "token": d["token"]}


@pytest.fixture(scope="module")
def seeded_media_ids(admin_token):
    """Seed 30 media items as admin so we can test pagination (>24)."""
    ids = []
    h = {"Authorization": f"Bearer {admin_token}"}
    for i in range(30):
        files = {"file": (f"s{i}.png", io.BytesIO(PNG_BYTES), "image/png")}
        data = {
            "title": f"TEST_seed_{i}_{uuid.uuid4().hex[:4]}",
            "description": "seeded for pagination",
            "tags": "seedtag,paging" if i % 2 == 0 else "seedtag,other",
        }
        r = requests.post(f"{API}/media", files=files, data=data, headers=h)
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])
    return ids


# ---------------- Search Suggest ----------------
class TestSearchSuggest:
    def test_suggest_empty_query(self):
        r = requests.get(f"{API}/search/suggest", params={"q": ""})
        assert r.status_code == 200
        d = r.json()
        assert d == {"tags": [], "titles": []}

    def test_suggest_returns_tags_and_titles(self, seeded_media_ids):
        r = requests.get(f"{API}/search/suggest", params={"q": "seed"})
        assert r.status_code == 200
        d = r.json()
        assert "tags" in d and "titles" in d
        # tag "seedtag" should appear (starts with "seed")
        tag_names = [t["tag"] for t in d["tags"]]
        assert "seedtag" in tag_names
        # tag count should be a positive int
        for t in d["tags"]:
            assert isinstance(t["count"], int) and t["count"] >= 1
        # titles include the seeded TEST_seed_* titles
        assert any("TEST_seed_" in t for t in d["titles"])

    def test_suggest_limit_param(self, seeded_media_ids):
        r = requests.get(f"{API}/search/suggest", params={"q": "TEST_seed", "limit": 3})
        assert r.status_code == 200
        d = r.json()
        assert len(d["titles"]) <= 3

    def test_suggest_no_match(self):
        r = requests.get(f"{API}/search/suggest", params={"q": "zzzznonexistentkink"})
        assert r.status_code == 200
        d = r.json()
        assert d["tags"] == [] and d["titles"] == []


# ---------------- Pagination ----------------
class TestPagination:
    def test_first_page_24(self, seeded_media_ids):
        r = requests.get(f"{API}/media", params={"limit": 24, "skip": 0})
        assert r.status_code == 200
        data = r.json()
        assert len(data) == 24

    def test_second_page_no_duplicates(self, seeded_media_ids):
        r1 = requests.get(f"{API}/media", params={"limit": 24, "skip": 0})
        r2 = requests.get(f"{API}/media", params={"limit": 24, "skip": 24})
        assert r1.status_code == 200 and r2.status_code == 200
        ids1 = {m["id"] for m in r1.json()}
        ids2 = {m["id"] for m in r2.json()}
        # No overlap between pages
        assert ids1.isdisjoint(ids2)
        # Page 2 should have at least some items (we seeded 30 total in this run)
        assert len(ids2) >= 1

    def test_skip_beyond_returns_empty(self, seeded_media_ids):
        r = requests.get(f"{API}/media", params={"limit": 24, "skip": 100000})
        assert r.status_code == 200
        assert r.json() == []


# ---------------- Following Feed ----------------
class TestFollowingFeed:
    def test_following_unauth_returns_empty(self):
        r = requests.get(f"{API}/media", params={"following": "true"})
        assert r.status_code == 200
        assert r.json() == []

    def test_following_no_follows_returns_empty(self, user_b):
        h = {"Authorization": f"Bearer {user_b['token']}"}
        r = requests.get(f"{API}/media", params={"following": "true"}, headers=h)
        assert r.status_code == 200
        assert r.json() == []

    def test_following_after_follow_returns_creator_media(self, user_a, user_b):
        # User A uploads a uniquely-tagged media
        unique_title = f"TEST_followfeed_{uuid.uuid4().hex[:8]}"
        files = {"file": ("a.png", io.BytesIO(PNG_BYTES), "image/png")}
        data = {"title": unique_title, "tags": "followtest"}
        ru = requests.post(f"{API}/media", files=files, data=data,
                           headers={"Authorization": f"Bearer {user_a['token']}"})
        assert ru.status_code == 200, ru.text
        mid = ru.json()["id"]

        # User B follows A
        hb = {"Authorization": f"Bearer {user_b['token']}"}
        rf = requests.post(f"{API}/users/{user_a['id']}/follow", headers=hb)
        assert rf.status_code == 200
        assert rf.json()["following"] is True

        # User B fetches following feed — should contain A's media
        rg = requests.get(f"{API}/media", params={"following": "true"}, headers=hb)
        assert rg.status_code == 200
        ids = [m["id"] for m in rg.json()]
        assert mid in ids

    def test_all_feed_still_works_with_skip_limit(self, user_b):
        h = {"Authorization": f"Bearer {user_b['token']}"}
        r = requests.get(f"{API}/media", params={"limit": 5, "skip": 0}, headers=h)
        assert r.status_code == 200
        assert isinstance(r.json(), list)
        assert len(r.json()) <= 5
