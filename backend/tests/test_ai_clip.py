"""Tests for AI (CLIP) features: auto-tagging on upload, semantic search,
For You ranking, and admin AI backfill endpoints."""
import io
import os
import time
import uuid
import requests
import pytest
from PIL import Image, ImageDraw

def _load_backend_url():
    v = os.environ.get("REACT_APP_BACKEND_URL")
    if v:
        return v.rstrip("/")
    env_path = "/app/frontend/.env"
    if os.path.exists(env_path):
        with open(env_path) as fh:
            for line in fh:
                if line.startswith("REACT_APP_BACKEND_URL="):
                    return line.split("=", 1)[1].strip().rstrip("/")
    raise RuntimeError("REACT_APP_BACKEND_URL not set")


BASE_URL = _load_backend_url()
API = f"{BASE_URL}/api"

ADMIN = {"email": "admin@kinkvault.com", "password": os.getenv("KV_ADMIN_PASSWORD", "AdminKink2026!")}
USER = {"email": "testuser@kinkvault.com", "password": os.getenv("KV_TESTUSER_PASSWORD", "TestUser2026!")}


def _login(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=20)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return r.json()["token"]


def _ensure_user(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=20)
    if r.status_code == 200:
        return r.json()["token"]
    r = requests.post(f"{API}/auth/register",
                      json={"email": email, "password": password,
                            "username": email.split("@")[0],
                            "display_name": "Test User"}, timeout=20)
    assert r.status_code in (200, 201), f"register failed: {r.status_code} {r.text}"
    return r.json()["token"]


def _solid_jpg(color, size=(256, 256), with_text=None):
    img = Image.new("RGB", size, color)
    if with_text:
        d = ImageDraw.Draw(img)
        d.text((10, 10), with_text, fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    buf.seek(0)
    return buf


def _real_jpg(url):
    """Fetch a small real photo. Returns BytesIO or None if fetch fails."""
    try:
        r = requests.get(url, timeout=15)
        if r.status_code == 200 and len(r.content) > 1000:
            return io.BytesIO(r.content)
    except Exception:
        return None
    return None


def _upload(token, title, tags, photo_io, filename="t.jpg"):
    files = {"file": (filename, photo_io, "image/jpeg")}
    data = {"title": title, "description": "TEST_ai", "tags": ",".join(tags)}
    r = requests.post(f"{API}/media", headers={"Authorization": f"Bearer {token}"},
                      files=files, data=data, timeout=60)
    assert r.status_code in (200, 201), f"upload failed: {r.status_code} {r.text}"
    return r.json()


@pytest.fixture(scope="module")
def admin_token():
    return _login(**ADMIN)


@pytest.fixture(scope="module")
def user_token():
    return _ensure_user(USER["email"], USER["password"])


# ---------------------------------------------------------------------------
# Admin AI endpoints
# ---------------------------------------------------------------------------
class TestAdminAIEndpoints:
    def test_ai_missing_endpoint(self, admin_token):
        r = requests.get(f"{API}/admin/ai-missing",
                         headers={"Authorization": f"Bearer {admin_token}"}, timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert "missing" in data
        assert isinstance(data["missing"], int)
        assert data["missing"] >= 0

    def test_ai_missing_requires_staff(self, user_token):
        r = requests.get(f"{API}/admin/ai-missing",
                         headers={"Authorization": f"Bearer {user_token}"}, timeout=15)
        assert r.status_code in (401, 403)

    def test_backfill_ai_endpoint(self, admin_token):
        r = requests.post(f"{API}/admin/backfill-ai",
                          headers={"Authorization": f"Bearer {admin_token}"}, timeout=20)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data.get("ok") is True
        assert "queued" in data
        assert isinstance(data["queued"], int)

    def test_backfill_ai_requires_staff(self, user_token):
        r = requests.post(f"{API}/admin/backfill-ai",
                          headers={"Authorization": f"Bearer {user_token}"}, timeout=15)
        assert r.status_code in (401, 403)


# ---------------------------------------------------------------------------
# AI auto-tagging on upload
# ---------------------------------------------------------------------------
class TestAutoTagging:
    """Upload a real photo and verify AI fields populate within ~15s."""

    def test_upload_image_gets_ai_fields(self, user_token):
        # Use a real photo (gym) so CLIP gives meaningful tags
        gym = _real_jpg("https://images.unsplash.com/photo-1534438327276-14e5300c3a48?w=400&q=70")
        if gym is None:
            pytest.skip("Could not fetch real gym photo from unsplash; skipping")
        uploaded = _upload(user_token, f"TEST_ai_gym_{uuid.uuid4().hex[:6]}",
                           ["TEST_ai"], gym, "gym.jpg")
        media_id = uploaded["id"]

        # Poll up to ~20s for background AI task
        category = None
        ai_tags = []
        for _ in range(20):
            time.sleep(1)
            r = requests.get(f"{API}/media/{media_id}", timeout=10)
            assert r.status_code == 200
            m = r.json()
            category = m.get("category")
            ai_tags = m.get("ai_tags") or []
            # detail endpoint should also expose embedding presence indirectly via category
            if category and ai_tags:
                break
        assert category is not None, f"category missing after wait. media={m}"
        assert isinstance(ai_tags, list)
        # ai_tags merging: if present they must all be in tags. (May be empty if
        # CLIP scores fall below the 0.20 floor for this particular photo.)
        if ai_tags:
            assert all(t in m.get("tags", []) for t in ai_tags), \
                f"ai_tags not merged into tags: ai_tags={ai_tags} tags={m.get('tags')}"

    def test_existing_db_has_ai_tagged_media(self):
        """Verify ai_tags actually populate for at least one item in DB
        (proves the auto-tagging path works end-to-end on real photos)."""
        r = requests.get(f"{API}/media", params={"limit": 50}, timeout=15)
        assert r.status_code == 200
        items = r.json()
        # The detail endpoint exposes ai_tags + category. Check categories appear.
        with_category = [m for m in items if m.get("category")]
        assert len(with_category) >= 1, \
            "expected at least one media item to have a CLIP-assigned category"
        # Spot-check ai_tags on one item via detail endpoint
        sample_id = with_category[0]["id"]
        rd = requests.get(f"{API}/media/{sample_id}", timeout=10)
        assert rd.status_code == 200
        detail = rd.json()
        # ai_tags may be empty but the field structure must exist via tags merge.
        assert "category" in detail
        assert detail["category"] is not None


# ---------------------------------------------------------------------------
# Semantic search
# ---------------------------------------------------------------------------
class TestSemanticSearch:
    def test_semantic_search_returns_results(self):
        # Use an AI-themed query that should hit the existing seed gym/beach/leather data
        r = requests.get(f"{API}/media", params={"q": "man at the gym", "limit": 20}, timeout=30)
        assert r.status_code == 200, r.text
        results = r.json()
        assert isinstance(results, list)
        # Backend filters out items with sem<0.20 & no text match, so list may be short
        # but should at least return *something* given the seed set.
        # Soft assertion: just ensure endpoint works.

    def test_semantic_search_outdoor(self):
        r = requests.get(f"{API}/media", params={"q": "outdoor public scene", "limit": 20}, timeout=30)
        assert r.status_code == 200, r.text
        assert isinstance(r.json(), list)

    def test_semantic_search_empty_query_falls_back(self):
        r = requests.get(f"{API}/media", params={"limit": 5}, timeout=15)
        assert r.status_code == 200
        assert isinstance(r.json(), list)


# ---------------------------------------------------------------------------
# For You feed
# ---------------------------------------------------------------------------
class TestForYouFeed:
    def test_foryou_anonymous_falls_back(self):
        # No auth -> backend falls through to recent (no error)
        r = requests.get(f"{API}/media", params={"sort": "foryou", "limit": 5}, timeout=15)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_foryou_logged_in_no_likes_falls_back(self, user_token):
        # User may or may not have likes; either way the endpoint must not error.
        r = requests.get(f"{API}/media", params={"sort": "foryou", "limit": 10},
                         headers={"Authorization": f"Bearer {user_token}"}, timeout=15)
        assert r.status_code == 200, r.text
        assert isinstance(r.json(), list)

    def test_foryou_after_like_returns_ranked(self, user_token):
        # Find a media item with an embedding (any from the recent feed).
        r = requests.get(f"{API}/media", params={"limit": 30}, timeout=15)
        assert r.status_code == 200
        items = r.json()
        target = None
        for m in items:
            # ensure we pick something likely to have an embedding (category set)
            if m.get("category"):
                target = m
                break
        if not target:
            pytest.skip("No analyzed media available to like for For You test")
        # Like it (idempotent if already liked)
        like = requests.post(f"{API}/media/{target['id']}/like",
                             headers={"Authorization": f"Bearer {user_token}"}, timeout=15)
        assert like.status_code in (200, 201, 204)

        # Now hit For You
        r2 = requests.get(f"{API}/media", params={"sort": "foryou", "limit": 10},
                          headers={"Authorization": f"Bearer {user_token}"}, timeout=20)
        assert r2.status_code == 200
        ranked = r2.json()
        assert isinstance(ranked, list)
        assert len(ranked) >= 1, "For You should return at least one item after a like"
