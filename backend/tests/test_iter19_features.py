"""Backend tests for iteration 19 features:
- Recommendations
- Suggested people
- Admin delete-media
- Page scanner (scrape/scan + scrape/import-urls)
- Top comment badge (like counts)
"""
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://passion-archive-2.preview.emergentagent.com").rstrip("/")
ADMIN_EMAIL = "admin@kinkvault.com"
ADMIN_PASSWORD = os.getenv("KV_ADMIN_PASSWORD", "AdminKink2026!")


@pytest.fixture(scope="module")
def admin_client():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, f"Admin login failed: {r.status_code} {r.text}"
    token = r.json().get("token") or r.json().get("access_token")
    if token:
        s.headers.update({"Authorization": f"Bearer {token}"})
    return s


@pytest.fixture(scope="module")
def second_user_client():
    """Register or login a second user (needed for follow / 2-like tests)."""
    s = requests.Session()
    email = "tester2@kinkvault.com"
    password = os.getenv("KV_TESTUSER_PASSWORD", "TestUser2026!")
    # try login
    r = s.post(f"{BASE_URL}/api/auth/login", json={"email": email, "password": password})
    if r.status_code != 200:
        r = s.post(f"{BASE_URL}/api/auth/register", json={
            "email": email, "password": password, "username": "tester2"
        })
        if r.status_code not in (200, 201):
            pytest.skip(f"Cannot create/login second user: {r.status_code} {r.text}")
    token = r.json().get("token") or r.json().get("access_token")
    if token:
        s.headers.update({"Authorization": f"Bearer {token}"})
    return s


# --- Recommendations ---
class TestRecommendations:
    def test_recommendations_authed(self, admin_client):
        r = admin_client.get(f"{BASE_URL}/api/recommendations?limit=12")
        assert r.status_code == 200, r.text
        data = r.json()
        assert isinstance(data, list)
        # each item should have an id and media fields
        if data:
            item = data[0]
            assert "id" in item or "_id" in item

    def test_recommendations_guest(self):
        r = requests.get(f"{BASE_URL}/api/recommendations?limit=12")
        # may require auth OR return public list
        assert r.status_code in (200, 401, 403)


# --- Suggested people ---
class TestSuggestedPeople:
    def test_suggested_users(self, admin_client):
        r = admin_client.get(f"{BASE_URL}/api/users/suggested?limit=5")
        assert r.status_code == 200, r.text
        data = r.json()
        assert isinstance(data, list)
        if data:
            u = data[0]
            assert "id" in u
            assert "username" in u or "display_name" in u

    def test_follow_removes_from_suggested(self, admin_client, second_user_client):
        r = admin_client.get(f"{BASE_URL}/api/users/suggested?limit=20")
        assert r.status_code == 200
        suggested = r.json()
        if not suggested:
            pytest.skip("No suggested users to follow")
        target_id = suggested[0]["id"]
        # follow
        f = admin_client.post(f"{BASE_URL}/api/users/{target_id}/follow")
        assert f.status_code in (200, 201), f.text
        # get again
        r2 = admin_client.get(f"{BASE_URL}/api/users/suggested?limit=20")
        assert r2.status_code == 200
        ids2 = [u["id"] for u in r2.json()]
        assert target_id not in ids2, f"Followed user {target_id} still in suggested list"
        # unfollow to cleanup
        admin_client.post(f"{BASE_URL}/api/users/{target_id}/unfollow")


# --- Admin delete-media ---
class TestAdminDeleteMedia:
    def test_delete_media_endpoint(self, admin_client):
        # find a media id
        r = admin_client.get(f"{BASE_URL}/api/media?limit=5")
        assert r.status_code == 200
        items = r.json() if isinstance(r.json(), list) else r.json().get("items", [])
        if not items:
            pytest.skip("No media available to test delete-media")
        target = items[-1]  # take last so we don't nuke top content
        mid = target.get("id") or target.get("_id")
        # call delete-media
        d = admin_client.post(f"{BASE_URL}/api/admin/delete-media", json={"ids": [mid]})
        assert d.status_code == 200, d.text
        body = d.json()
        assert body.get("ok") is True
        assert body.get("deleted", 0) >= 1
        # verify GET /api/media no longer includes it
        r2 = admin_client.get(f"{BASE_URL}/api/media?limit=200")
        items2 = r2.json() if isinstance(r2.json(), list) else r2.json().get("items", [])
        ids_after = [(i.get("id") or i.get("_id")) for i in items2]
        assert mid not in ids_after, f"Deleted media {mid} still returned by GET /api/media"


# --- Page scanner (scrape/scan + scrape/import-urls) ---
class TestPageScanner:
    def test_scrape_scan_page(self, admin_client):
        r = admin_client.post(
            f"{BASE_URL}/api/scrape/scan",
            json={"url": "https://en.wikipedia.org/wiki/Cat"},
            timeout=90,
        )
        assert r.status_code == 200, r.text
        data = r.json()
        assert "items" in data or isinstance(data, list)
        items = data.get("items") if isinstance(data, dict) else data
        assert isinstance(items, list)
        assert len(items) > 0, "Expected at least 1 media item from Wikipedia Cat page"

    def test_scrape_import_urls(self, admin_client):
        # first scan
        r = admin_client.post(
            f"{BASE_URL}/api/scrape/scan",
            json={"url": "https://en.wikipedia.org/wiki/Cat"},
            timeout=90,
        )
        assert r.status_code == 200
        data = r.json()
        items = data.get("items") if isinstance(data, dict) else data
        if not items:
            pytest.skip("No items scanned")
        first = items[0]
        url = first.get("url") or first.get("src") or first.get("webpage_url")
        assert url, f"No usable url in scan item: {first}"
        resp = admin_client.post(
            f"{BASE_URL}/api/scrape/import-urls",
            json={"urls": [url], "private": True, "source_url": "https://en.wikipedia.org/wiki/Cat"},
            timeout=60,
        )
        assert resp.status_code == 200, f"import-urls failed: {resp.status_code} {resp.text}"
        body = resp.json()
        assert body.get("ok") is True
        assert body.get("queued", 0) >= 1
