"""Tests for TikTok-style FYP feed endpoint /api/feed."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    # fallback: read frontend/.env directly
    try:
        with open("/app/frontend/.env") as f:
            for line in f:
                if line.startswith("REACT_APP_BACKEND_URL="):
                    BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
                    break
    except Exception:
        pass

API = f"{BASE_URL}/api"

ADMIN_EMAIL = "admin@kinkvault.com"
ADMIN_PASSWORD = os.getenv("KV_ADMIN_PASSWORD", "AdminKink2026!")


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=15)
    if r.status_code != 200:
        pytest.skip(f"admin login failed: {r.status_code} {r.text[:200]}")
    return r.json().get("token") or r.json().get("access_token")


@pytest.fixture
def auth_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# --- Feed shape (logged out) ---
class TestFeedShape:
    def test_logged_out_returns_list(self):
        r = requests.get(f"{API}/feed", timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert isinstance(data, list)
        assert len(data) > 0, "expected at least seeded media"

    def test_item_shape(self):
        r = requests.get(f"{API}/feed", timeout=15)
        assert r.status_code == 200
        data = r.json()
        required = {"id", "media_type", "url", "title", "tags", "likes_count", "comments_count", "views", "author_username"}
        first = data[0]
        missing = required - set(first.keys())
        assert not missing, f"missing keys in feed item: {missing}. got={list(first.keys())}"
        assert first["media_type"] in ("video", "image")
        assert isinstance(first["tags"], list)
        # thumb_url should be present (may be null for images w/o backfill, but key should exist)
        assert "thumb_url" in first, "thumb_url key missing"


# --- exclude pagination (no-repeat) ---
class TestExcludePagination:
    def test_exclude_removes_ids(self):
        r1 = requests.get(f"{API}/feed", params={"limit": 2}, timeout=15)
        assert r1.status_code == 200
        first_batch = r1.json()
        if len(first_batch) < 2:
            pytest.skip("not enough media to test exclude")
        ids = [m["id"] for m in first_batch]
        exclude = ",".join(ids)
        r2 = requests.get(f"{API}/feed", params={"exclude": exclude, "limit": 4}, timeout=15)
        assert r2.status_code == 200
        second_batch = r2.json()
        second_ids = [m["id"] for m in second_batch]
        overlap = set(ids) & set(second_ids)
        assert not overlap, f"excluded ids appeared in second batch: {overlap}"


# --- media_type filter ---
class TestMediaTypeFilter:
    def test_videos_only(self):
        r = requests.get(f"{API}/feed", params={"media_type": "video", "limit": 8}, timeout=15)
        assert r.status_code == 200
        for item in r.json():
            assert item["media_type"] == "video", f"non-video slipped through: {item.get('id')} {item.get('media_type')}"

    def test_images_only(self):
        r = requests.get(f"{API}/feed", params={"media_type": "image", "limit": 8}, timeout=15)
        assert r.status_code == 200
        for item in r.json():
            assert item["media_type"] == "image", f"non-image slipped through: {item.get('id')} {item.get('media_type')}"


# --- personalization ---
class TestPersonalization:
    def test_logged_in_feed_after_like(self, auth_headers):
        # get one media id
        r = requests.get(f"{API}/feed", timeout=15)
        assert r.status_code == 200
        items = r.json()
        assert items, "no feed items to like"
        media_id = items[0]["id"]

        # like it (idempotent-ish)
        rl = requests.post(f"{API}/media/{media_id}/like", headers=auth_headers, timeout=15)
        assert rl.status_code in (200, 201), rl.text
        body = rl.json()
        assert "liked" in body and "likes_count" in body

        # feed with auth should still return items and not error out
        r2 = requests.get(f"{API}/feed", headers=auth_headers, timeout=15)
        assert r2.status_code == 200, r2.text
        data = r2.json()
        assert isinstance(data, list)
        assert len(data) > 0

    def test_following_empty(self, auth_headers):
        r = requests.get(f"{API}/feed", params={"following": "true"}, headers=auth_headers, timeout=15)
        assert r.status_code == 200
        # admin currently has no follows in seeded DB => expect []
        assert r.json() == [], f"expected empty following feed, got {r.json()}"
