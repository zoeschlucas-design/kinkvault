"""Backend tests for the universal URL importer (yt-dlp based).

Covers:
- POST /api/scrape/preview - single video URL
- POST /api/scrape/preview - playlist URL
- POST /api/scrape/preview - unauth
- POST /api/scrape/import - queues items and returns {ok, queued:N}
- POST /api/scrape/import - rejects empty items list
"""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN = {"email": "admin@kinkvault.com", "password": os.getenv("KV_ADMIN_PASSWORD", "AdminKink2026!")}

SINGLE_VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
# small stable public playlist (Google Developers - short) — using YouTube playlist
PLAYLIST = "https://www.youtube.com/playlist?list=PLbpi6ZahtOH6J5oPGySZcmbRfT7Hyq1sZ"


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{API}/auth/login", json=ADMIN, timeout=20)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    tok = r.json().get("token") or r.json().get("access_token")
    assert tok, f"no token in login response: {r.json()}"
    return tok


@pytest.fixture(scope="module")
def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


class TestScrapePreview:
    def test_preview_requires_auth(self):
        r = requests.post(f"{API}/scrape/preview", json={"url": SINGLE_VIDEO}, timeout=20)
        assert r.status_code in (401, 403), f"expected auth error, got {r.status_code}"

    def test_preview_single_video(self, auth_headers):
        r = requests.post(
            f"{API}/scrape/preview",
            headers=auth_headers,
            json={"url": SINGLE_VIDEO, "limit": 30},
            timeout=60,
        )
        assert r.status_code == 200, f"preview failed: {r.status_code} {r.text}"
        data = r.json()
        assert data.get("status") == "ok", f"status not ok: {data}"
        assert data.get("count") == 1, f"expected 1 item, got {data.get('count')}"
        items = data.get("items", [])
        assert len(items) == 1
        it = items[0]
        for k in ("index", "source", "source_id", "title", "media_type"):
            assert k in it, f"missing key {k} in item: {it}"
        assert it["media_type"] == "video"

    def test_preview_playlist_multiple_items(self, auth_headers):
        r = requests.post(
            f"{API}/scrape/preview",
            headers=auth_headers,
            json={"url": PLAYLIST, "limit": 10},
            timeout=90,
        )
        assert r.status_code == 200, f"playlist preview failed: {r.status_code} {r.text}"
        data = r.json()
        if data.get("status") != "ok":
            pytest.skip(f"playlist unavailable in this env: {data}")
        assert data.get("count", 0) >= 2, f"expected multiple items, got {data}"
        items = data.get("items", [])
        # each item should have index and webpage_url or source_id
        for it in items:
            assert "index" in it
            assert it.get("source_id") or it.get("webpage_url")


class TestScrapeImport:
    def test_import_rejects_empty(self, auth_headers):
        r = requests.post(
            f"{API}/scrape/import",
            headers=auth_headers,
            json={"items": [], "tags": "test"},
            timeout=20,
        )
        assert r.status_code == 400, f"expected 400 on empty items, got {r.status_code} {r.text}"

    def test_import_queues_single_item(self, auth_headers):
        # first preview to get an item shape
        p = requests.post(
            f"{API}/scrape/preview",
            headers=auth_headers,
            json={"url": SINGLE_VIDEO, "limit": 30},
            timeout=60,
        )
        assert p.status_code == 200 and p.json().get("status") == "ok"
        items = p.json()["items"]
        assert len(items) == 1
        # send it to import - do NOT wait for the async download to finish
        r = requests.post(
            f"{API}/scrape/import",
            headers=auth_headers,
            json={"items": items, "tags": "TEST_url_import"},
            timeout=20,
        )
        assert r.status_code == 200, f"import failed: {r.status_code} {r.text}"
        data = r.json()
        assert data.get("ok") is True, f"ok not True: {data}"
        assert data.get("queued") == 1, f"queued != 1: {data}"

    def test_import_requires_auth(self):
        r = requests.post(
            f"{API}/scrape/import",
            json={"items": [{"index": 1, "source": "youtube", "source_id": "x", "title": "t"}]},
            timeout=15,
        )
        assert r.status_code in (401, 403)
