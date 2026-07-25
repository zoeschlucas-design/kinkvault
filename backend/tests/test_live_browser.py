"""E2E tests for the Live Browser feature (iteration 20)."""
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/") or \
    open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].splitlines()[0].strip()

ADMIN = {"email": "admin@kinkvault.com", "password": os.getenv("KV_ADMIN_PASSWORD", "AdminKink2026!")}
TESTER2 = {"email": "tester2@kinkvault.com", "password": os.getenv("KV_TESTUSER_PASSWORD", "TestUser2026!")}


def _login(s, creds):
    r = s.post(f"{BASE_URL}/api/auth/login", json=creds, timeout=15)
    if r.status_code != 200:
        # Try register for tester2 fallback
        s.post(f"{BASE_URL}/api/auth/register", json={
            "email": creds["email"], "password": creds["password"],
            "username": creds["email"].split("@")[0], "display_name": "Tester"}, timeout=15)
        r = s.post(f"{BASE_URL}/api/auth/login", json=creds, timeout=15)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers.update({"Authorization": f"Bearer {tok}"})
    return r.json()


@pytest.fixture(scope="module")
def admin_sess():
    s = requests.Session()
    _login(s, ADMIN)
    yield s


@pytest.fixture(scope="module")
def tester_sess():
    s = requests.Session()
    _login(s, TESTER2)
    yield s


@pytest.fixture(scope="module")
def sid(admin_sess):
    r = admin_sess.post(f"{BASE_URL}/api/browser/start",
                        json={"url": "https://www.google.com"}, timeout=45)
    assert r.status_code == 200, r.text
    d = r.json()
    assert "session_id" in d
    assert d.get("width") == 1280 and d.get("height") == 800
    yield d["session_id"]
    admin_sess.post(f"{BASE_URL}/api/browser/stop",
                    json={"session_id": d["session_id"]}, timeout=15)


def test_start_returns_frame(sid, admin_sess):
    # sid fixture already validated. Get frame and confirm image bytes.
    r = admin_sess.post(f"{BASE_URL}/api/browser/frame", json={"session_id": sid}, timeout=25)
    assert r.status_code == 200
    d = r.json()
    assert "image" in d and "url" in d


def test_navigate_wikipedia(sid, admin_sess):
    r = admin_sess.post(f"{BASE_URL}/api/browser/navigate",
                        json={"session_id": sid, "url": "https://en.wikipedia.org/wiki/Cat"},
                        timeout=45)
    assert r.status_code == 200
    d = r.json()
    assert "wikipedia.org" in d["url"].lower()
    assert d["image"]  # non-empty base64


def test_click_returns_frame(sid, admin_sess):
    r = admin_sess.post(f"{BASE_URL}/api/browser/click",
                        json={"session_id": sid, "x": 100, "y": 100}, timeout=25)
    assert r.status_code == 200
    assert "url" in r.json()


def test_scroll_ok(sid, admin_sess):
    r = admin_sess.post(f"{BASE_URL}/api/browser/scroll",
                        json={"session_id": sid, "dy": 500}, timeout=20)
    assert r.status_code == 200


def test_type_and_key(sid, admin_sess):
    r = admin_sess.post(f"{BASE_URL}/api/browser/type",
                        json={"session_id": sid, "text": "hello"}, timeout=15)
    assert r.status_code == 200
    r2 = admin_sess.post(f"{BASE_URL}/api/browser/key",
                         json={"session_id": sid, "key": "Escape"}, timeout=15)
    assert r2.status_code == 200


def test_scan_wikipedia_finds_items(sid, admin_sess):
    # Ensure we're on wikipedia cat page
    admin_sess.post(f"{BASE_URL}/api/browser/navigate",
                    json={"session_id": sid, "url": "https://en.wikipedia.org/wiki/Cat"}, timeout=45)
    time.sleep(2)
    r = admin_sess.post(f"{BASE_URL}/api/browser/scan",
                        json={"session_id": sid}, timeout=45)
    assert r.status_code == 200
    d = r.json()
    assert d.get("status") == "ok", d
    assert len(d.get("items", [])) >= 50, f"only {len(d.get('items', []))} items"


def test_import_returns_queued(sid, admin_sess):
    # Scan and grab one url
    r = admin_sess.post(f"{BASE_URL}/api/browser/scan",
                        json={"session_id": sid}, timeout=45)
    items = r.json().get("items", [])
    assert len(items) > 0
    url = items[0]["url"]
    imp = admin_sess.post(f"{BASE_URL}/api/browser/import", json={
        "session_id": sid, "urls": [url], "tags": "test-livebrowser", "private": True
    }, timeout=15)
    assert imp.status_code == 200, imp.text
    assert imp.json() == {"ok": True, "queued": 1}


def test_import_empty_urls_400(sid, admin_sess):
    r = admin_sess.post(f"{BASE_URL}/api/browser/import",
                        json={"session_id": sid, "urls": [], "private": True}, timeout=10)
    assert r.status_code == 400


def test_cross_user_session_404(sid, tester_sess):
    for path in ["/api/browser/frame", "/api/browser/scan"]:
        r = tester_sess.post(f"{BASE_URL}{path}", json={"session_id": sid}, timeout=15)
        assert r.status_code == 404, f"{path} -> {r.status_code}"


def test_bogus_session_404(admin_sess):
    r = admin_sess.post(f"{BASE_URL}/api/browser/frame",
                        json={"session_id": "deadbeefdeadbeef"}, timeout=10)
    assert r.status_code == 404


def test_unauth_401(sid):
    r = requests.post(f"{BASE_URL}/api/browser/frame",
                      json={"session_id": sid}, timeout=10)
    assert r.status_code in (401, 403)


def test_stop_session_ok(admin_sess):
    r = admin_sess.post(f"{BASE_URL}/api/browser/start",
                        json={"url": "https://example.com"}, timeout=45)
    assert r.status_code == 200
    sid2 = r.json()["session_id"]
    r2 = admin_sess.post(f"{BASE_URL}/api/browser/stop",
                        json={"session_id": sid2}, timeout=10)
    assert r2.status_code == 200
    # After stop, session should be 404
    r3 = admin_sess.post(f"{BASE_URL}/api/browser/frame",
                         json={"session_id": sid2}, timeout=10)
    assert r3.status_code == 404
