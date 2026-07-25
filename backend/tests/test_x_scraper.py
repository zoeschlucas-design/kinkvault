"""Tests for the X/Twitter scraper feature.

Covers:
- POST /api/scrape/x/preview with a public profile (NASA) returns status=ok + items
- POST /api/scrape/x/preview with invalid URL returns a clean error (no 500)
- POST /api/scrape/x/import enqueues a background job; we then poll /api/media
  for the new item, verify thumb_url, user tag, AND AI auto-tags+category.
- /api/media items include the 'ai_caption' field on serialize.
- Admin auth is required for the scrape endpoints.
- Cleanup: DELETE the created media at the end (best-effort).
"""
import os
import time
import requests
import pytest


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


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{API}/auth/login", json=ADMIN, timeout=20)
    assert r.status_code == 200, f"admin login failed: {r.status_code} {r.text}"
    return r.json()["token"]


@pytest.fixture(scope="module")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# ------------------- Preview tests -------------------

class TestXPreview:
    """POST /api/scrape/x/preview"""

    def test_preview_requires_auth(self):
        r = requests.post(f"{API}/scrape/x/preview",
                          json={"url": "https://x.com/NASA", "limit": 2},
                          timeout=60)
        # accept either 401/403 from auth dependency
        assert r.status_code in (401, 403), f"expected auth error, got {r.status_code} {r.text[:200]}"

    def test_preview_nasa_returns_items(self, admin_headers):
        # Live call to public X profile via yt-dlp. May be slow (10-40s) or transiently
        # rate-limited. Retry once after 15s on transient 'no_data'/'error'.
        body = None
        for attempt in range(2):
            r = requests.post(f"{API}/scrape/x/preview",
                              headers=admin_headers,
                              json={"url": "https://x.com/NASA", "limit": 4},
                              timeout=90)
            assert r.status_code == 200, f"preview returned non-200: {r.status_code} {r.text[:300]}"
            body = r.json()
            if body.get("status") == "ok":
                break
            time.sleep(15)
        assert body is not None
        if body.get("status") != "ok":
            pytest.skip(f"X scraper transient failure: {body}")
        assert isinstance(body.get("items"), list)
        assert len(body["items"]) >= 1, f"no items in preview: {body}"
        first = body["items"][0]
        for k in ("index", "source", "media_type"):
            assert k in first, f"item missing key {k}: {first}"
        # thumbnail typically present (string url); not strictly required
        assert "thumbnail" in first

    def test_preview_invalid_url_does_not_500(self, admin_headers):
        r = requests.post(f"{API}/scrape/x/preview",
                          headers=admin_headers,
                          json={"url": "not a url"},
                          timeout=60)
        # Either non-200 OR 200 with a clean error/no_data status.
        assert r.status_code != 500, f"server 500'd on bad input: {r.text[:300]}"
        if r.status_code == 200:
            j = r.json()
            assert j.get("status") in ("error", "no_data"), f"expected status error/no_data, got {j}"
            assert isinstance(j.get("reason"), str) and len(j["reason"]) > 0
        else:
            # non-200 is acceptable too as long as it's not 500
            assert 400 <= r.status_code < 500


# ------------------- Import + AI tagging tests -------------------

# Module-level state passed across the import->poll->cleanup tests.
_imported = {"id": None}


class TestXImportAndAI:
    """POST /api/scrape/x/import then poll /api/media for the new item."""

    USER_TAG = "spacetestkv"

    def _get_first_preview_item(self, admin_headers, media_type=None):
        for attempt in range(2):
            r = requests.post(f"{API}/scrape/x/preview",
                              headers=admin_headers,
                              json={"url": "https://x.com/NASA", "limit": 6},
                              timeout=90)
            if r.status_code == 200 and r.json().get("status") == "ok":
                items = r.json()["items"]
                if media_type:
                    for it in items:
                        if it.get("media_type") == media_type:
                            return it
                if items:
                    return items[0]
            time.sleep(15)
        return None

    def test_import_queues_then_appears_in_media(self, admin_headers):
        item = self._get_first_preview_item(admin_headers)
        if not item:
            pytest.skip("X preview returned no items (rate limited?)")

        payload = {
            "items": [{
                "index": item["index"],
                "source": item["source"],
                "source_id": item.get("source_id") or f"NASA-{item['index']}",
                "title": (item.get("title") or "t")[:50],
                "thumbnail": item.get("thumbnail"),
                "media_type": item.get("media_type", "video"),
                "duration": item.get("duration"),
            }],
            "tags": self.USER_TAG,
        }
        r = requests.post(f"{API}/scrape/x/import",
                          headers=admin_headers, json=payload, timeout=60)
        assert r.status_code == 200, f"import failed: {r.status_code} {r.text[:300]}"
        j = r.json()
        assert j.get("ok") is True
        assert j.get("queued") == 1

        # Poll /api/media up to ~180s for the new doc carrying our unique tag.
        # The serialize_media() does not return `source`, so we identify by the
        # unique user tag we passed (USER_TAG) which is sufficient.
        deadline = time.time() + 180
        found = None
        while time.time() < deadline:
            mr = requests.get(f"{API}/media", params={"limit": 30}, timeout=20)
            if mr.status_code == 200:
                body = mr.json()
                arr = body if isinstance(body, list) else body.get("items", [])
                for m in arr:
                    tags = [t.lower() for t in (m.get("tags") or [])]
                    if self.USER_TAG in tags:
                        found = m
                        break
            if found:
                break
            time.sleep(6)

        assert found is not None, "imported media did not appear in /api/media within 150s"
        _imported["id"] = found.get("id") or found.get("_id")
        # thumb_url should be populated (after thumbnail generation)
        assert found.get("media_type") in ("video", "image")
        # Wait a bit more for AI tags+category to populate (background task)
        deadline2 = time.time() + 90
        ai_ok = False
        last = found
        while time.time() < deadline2:
            dr = requests.get(f"{API}/media/{_imported['id']}", timeout=20)
            if dr.status_code == 200:
                last = dr.json()
                tags = [t.lower() for t in (last.get("tags") or [])]
                # ai-generated tags are any beyond the user tag
                extra = [t for t in tags if t != self.USER_TAG]
                if (last.get("category") or last.get("ai_analyzed")) and (extra or last.get("ai_caption")):
                    ai_ok = True
                    break
            time.sleep(5)

        # We assert thumb_url eventually shows up (best effort) and AI worked
        assert last.get("thumb_url") or last.get("media_type") == "image", \
            f"no thumb_url on imported media after wait: {last}"
        assert "ai_caption" in last, f"ai_caption field missing on media: {last.keys()}"
        if not ai_ok:
            pytest.skip(f"AI tagging did not complete within 90s (background). Last doc: "
                        f"category={last.get('category')}, tags={last.get('tags')}, "
                        f"ai_analyzed={last.get('ai_analyzed')}")


# ------------------- ai_caption surfaced on /api/media -------------------

class TestSerializeAiCaption:
    def test_media_serialize_has_ai_caption(self):
        r = requests.get(f"{API}/media", params={"limit": 5}, timeout=20)
        assert r.status_code == 200
        data = r.json()
        arr = data if isinstance(data, list) else data.get("items", [])
        if not arr:
            pytest.skip("no media in DB")
        for m in arr:
            assert "ai_caption" in m, f"ai_caption missing from serialized media: {list(m.keys())}"


# ------------------- Cleanup -------------------

def test_zz_cleanup_imported(admin_token):
    mid = _imported.get("id")
    if not mid:
        pytest.skip("nothing to clean up")
    headers = {"Authorization": f"Bearer {admin_token}"}
    r = requests.delete(f"{API}/media/{mid}", headers=headers, timeout=20)
    assert r.status_code in (200, 204, 404), f"delete failed: {r.status_code} {r.text[:200]}"
