"""Tests for the new HTML-file import tab: POST /api/scrape/parse-html + /api/scrape/import."""
import io
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN_EMAIL = "admin@kinkvault.com"
ADMIN_PASSWORD = "AdminKink2026!"

SAMPLE_HTML = """<!doctype html><html><head>
<title>Saved page</title>
<meta property="og:video" content="https://cdn.x.com/clip.mp4">
</head><body>
<a href="https://xhamster.com/videos/hot-scene-12345">Hot scene</a>
<a href="https://example.com/watch?v=abcd1234">Watch abcd</a>
<a href="https://example.com/about">About us</a>
<video src="https://cdn.x.com/direct.webm"></video>
<iframe src="https://player.x.com/embed/9999"></iframe>
</body></html>"""


@pytest.fixture(scope="module")
def auth_session():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers.update({"Authorization": f"Bearer {tok}"})
    return s


def test_parse_html_extracts_video_links(auth_session):
    files = {"files": ("saved.html", io.BytesIO(SAMPLE_HTML.encode()), "text/html")}
    r = auth_session.post(f"{BASE_URL}/api/scrape/parse-html", files=files)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "ok"
    urls = [it["webpage_url"] for it in data["items"]]
    assert "https://xhamster.com/videos/hot-scene-12345" in urls
    assert "https://example.com/watch?v=abcd1234" in urls
    assert "https://cdn.x.com/direct.webm" in urls
    assert "https://cdn.x.com/clip.mp4" in urls
    assert "https://player.x.com/embed/9999" in urls
    # about nav link excluded
    assert not any("example.com/about" in u for u in urls)
    assert data["count"] == 5
    for it in data["items"]:
        assert it["media_type"] == "video"
        assert "title" in it


def test_parse_html_multiple_files_dedupes(auth_session):
    files = [
        ("files", ("a.html", io.BytesIO(SAMPLE_HTML.encode()), "text/html")),
        ("files", ("b.html", io.BytesIO(SAMPLE_HTML.encode()), "text/html")),
    ]
    r = auth_session.post(f"{BASE_URL}/api/scrape/parse-html", files=files)
    assert r.status_code == 200
    assert r.json()["count"] == 5  # dedupes across files


def test_parse_html_no_files_400(auth_session):
    r = auth_session.post(f"{BASE_URL}/api/scrape/parse-html")
    assert r.status_code in (400, 422)


def test_parse_html_requires_auth():
    files = {"files": ("saved.html", io.BytesIO(SAMPLE_HTML.encode()), "text/html")}
    r = requests.post(f"{BASE_URL}/api/scrape/parse-html", files=files)
    assert r.status_code in (401, 403)


def test_import_creates_job(auth_session):
    # First parse
    files = {"files": ("saved.html", io.BytesIO(SAMPLE_HTML.encode()), "text/html")}
    r = auth_session.post(f"{BASE_URL}/api/scrape/parse-html", files=files)
    items = r.json()["items"]
    # Now import
    r2 = auth_session.post(f"{BASE_URL}/api/scrape/import",
                           json={"items": items, "tags": "TEST_html_import", "private": True})
    assert r2.status_code == 200, r2.text
    data = r2.json()
    assert data.get("queued") == 5 or data.get("queued", 0) > 0
    assert "job_id" in data
    # Verify job exists
    r3 = auth_session.get(f"{BASE_URL}/api/import-jobs/{data['job_id']}")
    assert r3.status_code == 200
    j = r3.json()
    assert j["total"] == 5
    assert j["status"] in ("running", "cancelling", "completed", "failed", "cancelled")
    # Cancel the job so it doesn't waste resources on fake URLs
    auth_session.post(f"{BASE_URL}/api/import-jobs/{data['job_id']}/cancel")
