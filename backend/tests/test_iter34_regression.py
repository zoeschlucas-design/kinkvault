# Iteration 34: direct-to-R2 upload, chunked fallback, /files redirect + private gating,
# social (reblog/notes/like/save/follow/comments), feeds, search, notifications, admin ops.
import io
import os
import time
import pytest
import requests
from PIL import Image

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
CREATED = []


def _login(email, pw):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {email}: {r.status_code}")
    d = r.json()
    s.headers.update({"Authorization": f"Bearer {d['token']}"})
    s.user = d["user"]
    return s


@pytest.fixture(scope="module")
def admin():
    return _login("admin@kinkvault.com", "AdminKink2026!")


@pytest.fixture(scope="module")
def u1():
    return _login("creator@kinkvault.com", "Creator2026!")


@pytest.fixture(scope="module")
def u2():
    return _login("tester2@kinkvault.com", "TestUser2026!")


@pytest.fixture(scope="module", autouse=True)
def cleanup(u1):
    yield
    for mid in CREATED:
        try:
            u1.delete(f"{API}/media/{mid}", timeout=30)
        except Exception:
            pass


def _png(color=(200, 30, 60)):
    b = io.BytesIO()
    Image.new("RGB", (640, 480), color).save(b, "PNG")
    return b.getvalue()


# --- Direct upload to R2 -------------------------------------------------------
class TestDirectUpload:
    mid = None
    path = None

    def test_direct_init_put_complete(self, u1):
        data = _png()
        r = u1.post(f"{API}/upload/direct/init", json={"filename": "TEST_direct.png", "size": len(data),
                    "title": "TEST_direct upload", "tags": "testtag", "content_type": "image/png"}, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["part_size"] > 0 and len(d["urls"]) == 1
        put = requests.put(d["urls"][0], data=data, timeout=60)
        assert put.status_code == 200, put.text[:200]
        etag = put.headers.get("ETag")
        assert etag
        c = u1.post(f"{API}/upload/direct/complete/{d['upload_id']}", json={"parts": [{"PartNumber": 1, "ETag": etag}]}, timeout=60)
        assert c.status_code == 200, c.text
        m = c.json()
        assert m["title"] == "TEST_direct upload" and m["media_type"] == "image"
        assert "testtag" in m["tags"]
        TestDirectUpload.mid = m["id"]
        CREATED.append(m["id"])

    def test_direct_media_get_and_file_redirect(self, u1):
        mid = TestDirectUpload.mid
        assert mid
        g = requests.get(f"{API}/media/{mid}", timeout=30)
        assert g.status_code == 200
        m = g.json()
        assert m["title"] == "TEST_direct upload"
        url = m.get("url") or ""
        assert "/api/files/" in url, url
        rel = url.split("/api/files/", 1)[1]
        TestDirectUpload.path = rel
        f = requests.get(f"{API}/files/{rel}", allow_redirects=False, timeout=30)
        assert f.status_code == 302, f.status_code
        loc = f.headers["Location"]
        assert loc.startswith("http")
        body = requests.get(loc, timeout=60)
        assert body.status_code == 200 and len(body.content) > 100

    def test_thumbnail_generated_webp(self, u1):
        mid = TestDirectUpload.mid
        thumb = None
        for _ in range(15):
            m = requests.get(f"{API}/media/{mid}", timeout=30).json()
            thumb = m.get("thumb_url")
            if thumb:
                break
            time.sleep(3)
        assert thumb, "no thumb_url after 45s"
        tr = requests.get(thumb if thumb.startswith("http") else f"{BASE_URL}{thumb}", timeout=60)
        assert tr.status_code == 200
        print("thumb", thumb, tr.headers.get("content-type"))
        assert tr.content[:4] == b"RIFF" and tr.content[8:12] == b"WEBP", f"thumb not webp: {tr.headers.get('content-type')}"

    def test_direct_complete_wrong_user_404(self, u2):
        r = u2.post(f"{API}/upload/direct/complete/doesnotexist", json={"parts": []}, timeout=30)
        assert r.status_code == 404

    def test_direct_init_validation(self, u1):
        r = u1.post(f"{API}/upload/direct/init", json={"filename": "a.png", "size": 0, "title": "x"}, timeout=30)
        assert r.status_code == 400
        r = u1.post(f"{API}/upload/direct/init", json={"filename": "a.png", "size": 10, "title": "  "}, timeout=30)
        assert r.status_code == 400

    def test_direct_init_unauth(self):
        r = requests.post(f"{API}/upload/direct/init", json={"filename": "a.png", "size": 10, "title": "x"}, timeout=30)
        assert r.status_code == 401

    def test_direct_abort(self, u1):
        r = u1.post(f"{API}/upload/direct/init", json={"filename": "TEST_abort.png", "size": 100, "title": "TEST_abort"}, timeout=30)
        assert r.status_code == 200
        a = u1.post(f"{API}/upload/direct/abort/{r.json()['upload_id']}", timeout=30)
        assert a.status_code == 200 and a.json()["ok"] is True


# --- Chunked fallback ----------------------------------------------------------
class TestChunkedFallback:
    def test_chunked_flow(self, u1):
        data = _png((10, 120, 200))
        r = u1.post(f"{API}/upload/init", json={"filename": "TEST_chunk.png", "size": len(data), "title": "TEST_chunk upload"}, timeout=30)
        assert r.status_code == 200
        uid = r.json()["upload_id"]
        half = len(data) // 2
        for i, part in enumerate([data[:half], data[half:]]):
            c = u1.post(f"{API}/upload/chunk/{uid}?index={i}", data=part,
                        headers={"Content-Type": "application/octet-stream"}, timeout=60)
            assert c.status_code == 200 and c.json()["size"] == len(part)
        f = u1.post(f"{API}/upload/complete/{uid}", timeout=120)
        assert f.status_code == 200, f.text
        m = f.json()
        assert m["title"] == "TEST_chunk upload"
        CREATED.append(m["id"])


# --- Private media gating ------------------------------------------------------
class TestPrivateFiles:
    def test_private_file_gating(self, u1, u2, admin):
        mid = TestDirectUpload.mid
        path = TestDirectUpload.path
        assert mid and path
        v = u1.post(f"{API}/media/{mid}/visibility", json={"is_private": True}, timeout=30)
        assert v.status_code == 200, v.text
        anon = requests.get(f"{API}/files/{path}", allow_redirects=False, timeout=30)
        assert anon.status_code == 404
        other = u2.get(f"{API}/files/{path}", allow_redirects=False, timeout=30)
        assert other.status_code == 404
        own = u1.get(f"{API}/files/{path}", allow_redirects=False, timeout=30)
        assert own.status_code == 302
        staff = admin.get(f"{API}/files/{path}", allow_redirects=False, timeout=30)
        assert staff.status_code == 302
        # anon media detail hidden
        assert requests.get(f"{API}/media/{mid}", timeout=30).status_code in (403, 404)
        u1.post(f"{API}/media/{mid}/visibility", json={"is_private": False}, timeout=30)

    def test_unknown_file_404(self):
        assert requests.get(f"{API}/files/nope/does-not-exist.jpg", allow_redirects=False, timeout=30).status_code == 404


# --- Social --------------------------------------------------------------------
class TestSocial:
    def test_reblog_toggle_and_notes(self, u2):
        mid = TestDirectUpload.mid
        a = u2.post(f"{API}/media/{mid}/reblog", json={"note": "TEST"}, timeout=30).json()
        assert a["reblogged"] is True and a["reblogs_count"] >= 1
        n = requests.get(f"{API}/media/{mid}/notes", timeout=30).json()
        assert any(x["username"] == u2.user["username"] for x in n["reblogs"])
        b = u2.post(f"{API}/media/{mid}/reblog", timeout=30).json()
        assert b["reblogged"] is False

    def test_like_save_comment(self, u2):
        mid = TestDirectUpload.mid
        l = u2.post(f"{API}/media/{mid}/like", timeout=30)
        assert l.status_code == 200
        s = u2.post(f"{API}/media/{mid}/save", timeout=30).json()
        assert s["saved"] is True
        saved = u2.get(f"{API}/saved", timeout=30).json()
        assert any(x["id"] == mid for x in saved)
        u2.post(f"{API}/media/{mid}/save", timeout=30)
        c = u2.post(f"{API}/media/{mid}/comments", json={"text": "TEST comment @creatorx"}, timeout=30)
        assert c.status_code == 200, c.text
        cl = requests.get(f"{API}/media/{mid}/comments", timeout=30).json()
        assert any("TEST comment" in (x.get("text") or "") for x in cl)

    def test_notifications_and_follow(self, u1, u2):
        n = u1.get(f"{API}/notifications", timeout=30)
        assert n.status_code == 200 and isinstance(n.json(), list)
        f1 = u2.post(f"{API}/users/{u1.user['id']}/follow", timeout=30).json()
        f2 = u2.post(f"{API}/users/{u1.user['id']}/follow", timeout=30).json()
        assert f1 != f2  # toggled

    def test_block_blocks_dm_then_unblock(self, u1, u2):
        b = u1.post(f"{API}/users/{u2.user['id']}/block", timeout=30).json()
        assert b["blocked"] is True
        r = u2.post(f"{API}/conversations", json={"type": "dm", "member_ids": [u1.user["id"]]}, timeout=30)
        assert r.status_code == 403 and "can't message" in r.json()["detail"]
        assert any(x["id"] == u2.user["id"] for x in u1.get(f"{API}/me/blocks", timeout=30).json())
        assert u1.post(f"{API}/users/{u2.user['id']}/block", timeout=30).json()["blocked"] is False
        r = u2.post(f"{API}/conversations", json={"type": "dm", "member_ids": [u1.user["id"]]}, timeout=30)
        assert r.status_code == 200


# --- Feeds / search ------------------------------------------------------------
class TestFeeds:
    @pytest.mark.parametrize("path", ["/feed?limit=8", "/media?limit=12", "/media?sort=foryou&limit=12",
                                      "/concepts", "/media?q=test&limit=5", "/spotlight/verified",
                                      "/search/suggest?q=te", "/health"])
    def test_public_endpoints(self, path):
        r = requests.get(f"{API}{path}", timeout=60)
        assert r.status_code == 200, f"{path} {r.status_code} {r.text[:200]}"

    def test_search_users_auth(self, u1):
        r = u1.get(f"{API}/search/users?q=test", timeout=30)
        assert r.status_code == 200 and isinstance(r.json(), list)

    def test_ai_chat_removed(self, u1):
        assert u1.post(f"{API}/ai/chat", json={"message": "hi"}, timeout=30).status_code == 404


# --- Admin ops -----------------------------------------------------------------
class TestAdminOps:
    def test_scan_twice_already_running(self, admin):
        a = admin.post(f"{API}/admin/broken-file-scan", timeout=30).json()
        b = admin.post(f"{API}/admin/broken-file-scan", timeout=30).json()
        assert a.get("ok") is True or a.get("reason") == "already running"
        assert b.get("ok") is False and b.get("reason") == "already running"
        s1 = admin.get(f"{API}/admin/broken-file-scan/status", timeout=30).json()
        s2 = admin.get(f"{API}/admin/broken-file-scan/status", timeout=30).json()
        assert s1["running"] == s2["running"] or s2["done"]

    @pytest.mark.parametrize("p", ["/admin/migrate-r2/status", "/admin/purge-old-store/status",
                                   "/admin/system-stats", "/admin/backfill-active", "/admin/ai-missing",
                                   "/admin/insights"])
    def test_admin_get(self, admin, p):
        r = admin.get(f"{API}{p}", timeout=60)
        assert r.status_code == 200, f"{p} {r.status_code}"
