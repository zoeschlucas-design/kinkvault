"""Backend tests for Save For Later (iteration 21)"""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    # Fallback for local runs
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = line.split("=", 1)[1].strip().rstrip("/")

ADMIN_EMAIL = "admin@kinkvault.com"
ADMIN_PW = "AdminKink2026!"


@pytest.fixture(scope="module")
def admin_session():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PW}, timeout=15)
    assert r.status_code == 200, f"login failed {r.status_code} {r.text[:200]}"
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers.update({"Authorization": f"Bearer {tok}"})
    return s


@pytest.fixture(scope="module")
def sample_media_id(admin_session):
    r = admin_session.get(f"{BASE_URL}/api/media?limit=5", timeout=15)
    assert r.status_code == 200
    items = r.json()
    if isinstance(items, dict):
        items = items.get("items") or items.get("media") or []
    assert items, "no media in DB to test with"
    return items[0]["id"]


def test_media_list_has_saved_field(admin_session):
    r = admin_session.get(f"{BASE_URL}/api/media?limit=3", timeout=15)
    assert r.status_code == 200
    items = r.json()
    if isinstance(items, dict):
        items = items.get("items") or items.get("media") or []
    assert items
    for it in items:
        assert "saved" in it, f"media item missing 'saved' field: {list(it.keys())[:12]}"
        assert isinstance(it["saved"], bool)


def test_get_media_single_has_saved(admin_session, sample_media_id):
    r = admin_session.get(f"{BASE_URL}/api/media/{sample_media_id}", timeout=15)
    assert r.status_code == 200
    body = r.json()
    assert "saved" in body


def test_feed_has_saved_field(admin_session):
    r = admin_session.get(f"{BASE_URL}/api/feed?limit=3", timeout=15)
    assert r.status_code == 200
    items = r.json()
    if isinstance(items, dict):
        items = items.get("items") or []
    if items:
        assert "saved" in items[0]


def test_recommendations_has_saved_field(admin_session):
    r = admin_session.get(f"{BASE_URL}/api/recommendations?limit=3", timeout=15)
    assert r.status_code == 200
    items = r.json()
    if isinstance(items, dict):
        items = items.get("items") or []
    if items:
        assert "saved" in items[0]


def test_toggle_save_on_off(admin_session, sample_media_id):
    # Ensure clean state: if currently saved, toggle to unsave first
    r = admin_session.get(f"{BASE_URL}/api/media/{sample_media_id}", timeout=15)
    if r.json().get("saved"):
        admin_session.post(f"{BASE_URL}/api/media/{sample_media_id}/save", timeout=15)

    # Toggle ON
    r = admin_session.post(f"{BASE_URL}/api/media/{sample_media_id}/save", timeout=15)
    assert r.status_code == 200, r.text[:200]
    assert r.json().get("saved") is True

    # Confirm in /api/saved
    r = admin_session.get(f"{BASE_URL}/api/saved", timeout=15)
    assert r.status_code == 200
    saved_items = r.json()
    if isinstance(saved_items, dict):
        saved_items = saved_items.get("items") or []
    ids = [it["id"] for it in saved_items]
    assert sample_media_id in ids
    for it in saved_items:
        assert it.get("saved") is True

    # Toggle OFF
    r = admin_session.post(f"{BASE_URL}/api/media/{sample_media_id}/save", timeout=15)
    assert r.status_code == 200
    assert r.json().get("saved") is False

    # Confirm removed from /api/saved
    r = admin_session.get(f"{BASE_URL}/api/saved", timeout=15)
    assert r.status_code == 200
    saved_items = r.json()
    if isinstance(saved_items, dict):
        saved_items = saved_items.get("items") or []
    ids = [it["id"] for it in saved_items]
    assert sample_media_id not in ids


def test_saved_requires_auth():
    r = requests.get(f"{BASE_URL}/api/saved", timeout=15)
    assert r.status_code in (401, 403)


def test_toggle_save_requires_auth(sample_media_id):
    r = requests.post(f"{BASE_URL}/api/media/{sample_media_id}/save", timeout=15)
    assert r.status_code in (401, 403)


def test_admin_system_stats(admin_session):
    r = admin_session.get(f"{BASE_URL}/api/admin/system-stats", timeout=15)
    assert r.status_code == 200
    body = r.json()
    # Ensure basic gauge-ish fields exist for the SystemPanel to render charts
    # Loose contract: expect cpu/mem related keys
    keys = " ".join(body.keys()).lower() if isinstance(body, dict) else ""
    assert any(k in keys for k in ["cpu", "mem", "process", "rss"]), f"unexpected shape: {list(body.keys())[:20]}"
