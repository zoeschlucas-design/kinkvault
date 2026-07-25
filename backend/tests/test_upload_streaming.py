"""
Tests for the streamed-upload bug fix (large videos previously errored on 100%).

Covers:
- Image upload: progress reaches success, thumb is generated within a few seconds.
- Video upload (small mp4 via imageio-ffmpeg): media_type=video, poster thumb is generated.
- Large video (~80-150MB mp4) upload via the streaming path: succeeds (no 502/timeout),
  exercises put_object_stream + run_in_threadpool (validates memory-streaming fix).
- /api/files Range support: returns 206 Partial Content with correct Content-Range.
- Regression: PATCH edit (title/description/tags), like toggle, comment create/list.
"""
import io
import os
import time
import uuid
import subprocess
import tempfile
from pathlib import Path

import pytest
import requests
import imageio_ffmpeg

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL",
    "https://passion-archive-2.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN_EMAIL = "admin@kinkvault.com"
ADMIN_PASSWORD = os.getenv("KV_ADMIN_PASSWORD", "AdminKink2026!")

# 4x4 red PNG (validated, decodes cleanly through Pillow including thumbnail())
PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000004000000040802000000269309290000001049444154789c63fccf80004c0c44710033d101073a843eb80000000049454e44ae426082"
)

MEDIA_IDS_TO_CLEANUP: list[str] = []


# --------------------- Fixtures ---------------------
@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{API}/auth/login",
                      json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, f"Admin login failed: {r.status_code} {r.text}"
    return r.json()["token"]


@pytest.fixture(scope="module")
def auth_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# --------------------- Helpers ---------------------
def _ffmpeg() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def _make_test_video(target_mb: int = 1, duration: int = 2) -> bytes:
    """Generate a tiny testsrc mp4. Returns mp4 bytes."""
    out = Path(tempfile.gettempdir()) / f"kv_test_{uuid.uuid4().hex}.mp4"
    try:
        subprocess.run(
            [_ffmpeg(), "-y", "-f", "lavfi", "-i", f"testsrc=duration={duration}:size=320x240:rate=15",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
             "-t", str(duration), str(out)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
        )
        data = out.read_bytes()
        return data
    finally:
        try:
            out.unlink()
        except OSError:
            pass


def _make_large_video(target_mb: int = 90) -> Path:
    """Create a ~target_mb file used to validate the streaming upload path.

    Note: The backend's POST /api/media streams whatever bytes it receives to
    object storage without validating mp4 structure. So a 90MB random-ish blob
    with .mp4 extension exercises the put_object_stream + run_in_threadpool
    path exactly the same as a real video for the purposes of validating the
    'no full in-memory read' fix. (Poster generation may fail on a junk mp4,
    but that is a background task and is covered by the small-video test.)"""
    out = Path(tempfile.gettempdir()) / f"kv_big_{uuid.uuid4().hex}.mp4"
    # Prepend a small real mp4 header (~1KB) so ffmpeg has at least a chance
    # if a probe occurs upstream. The body is random bytes.
    real_mp4 = _make_test_video(duration=1)
    with open(out, "wb") as f:
        f.write(real_mp4)
        remaining = target_mb * 1024 * 1024 - len(real_mp4)
        chunk = os.urandom(1024 * 1024)  # 1MB random reused
        while remaining > 0:
            f.write(chunk[: min(len(chunk), remaining)])
            remaining -= len(chunk)
    return out


def _wait_for_thumb(media_id: str, timeout: float = 25.0) -> str | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = requests.get(f"{API}/media/{media_id}")
        if r.status_code == 200:
            url = r.json().get("thumb_url")
            if url:
                return url
        time.sleep(1.0)
    return None


# --------------------- Tests ---------------------
class TestImageUpload:
    def test_image_upload_and_thumb(self, auth_headers):
        files = {"file": ("test.png", io.BytesIO(PNG_BYTES), "image/png")}
        data = {"title": "TEST_img_" + uuid.uuid4().hex[:6],
                "description": "streaming test", "tags": "test,leather"}
        r = requests.post(f"{API}/media", files=files, data=data, headers=auth_headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["media_type"] == "image"
        assert body["id"]
        assert "leather" in body["tags"]
        MEDIA_IDS_TO_CLEANUP.append(body["id"])
        # Thumb (background task) should appear within ~25s
        thumb = _wait_for_thumb(body["id"], timeout=25)
        assert thumb, "Image thumbnail (thumb_url) was not generated in time"
        assert thumb.startswith("/api/files/")


class TestVideoUpload:
    def test_small_video_upload_and_poster(self, auth_headers):
        mp4 = _make_test_video(duration=2)
        assert len(mp4) > 1000, "ffmpeg did not produce a video"
        files = {"file": ("clip.mp4", io.BytesIO(mp4), "video/mp4")}
        data = {"title": "TEST_vid_" + uuid.uuid4().hex[:6],
                "description": "small video", "tags": "test,video"}
        r = requests.post(f"{API}/media", files=files, data=data, headers=auth_headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["media_type"] == "video"
        # content_type is stored but not in serialize_media; verify storage path indicates mp4
        assert body["storage_path"].endswith(".mp4"), body["storage_path"]
        MEDIA_IDS_TO_CLEANUP.append(body["id"])
        # Poster thumb via ffmpeg should appear within ~45s
        thumb = _wait_for_thumb(body["id"], timeout=45)
        assert thumb, "Video poster (thumb_url) was not generated in time"
        assert thumb.startswith("/api/files/")

    def test_range_request_returns_206(self, auth_headers):
        # Use a fresh small video to validate Range
        mp4 = _make_test_video(duration=2)
        files = {"file": ("range.mp4", io.BytesIO(mp4), "video/mp4")}
        data = {"title": "TEST_range_" + uuid.uuid4().hex[:6], "description": "", "tags": ""}
        r = requests.post(f"{API}/media", files=files, data=data, headers=auth_headers)
        assert r.status_code == 200
        body = r.json()
        MEDIA_IDS_TO_CLEANUP.append(body["id"])
        path = body["storage_path"]
        # First request to warm cache
        full = requests.get(f"{API}/files/{path}")
        assert full.status_code == 200
        assert full.headers.get("Accept-Ranges") == "bytes"
        total = int(full.headers.get("Content-Length", "0"))
        assert total > 0
        # Now perform a Range request for the first 1024 bytes
        rng = requests.get(f"{API}/files/{path}", headers={"Range": "bytes=0-1023"})
        assert rng.status_code == 206, f"Expected 206, got {rng.status_code}"
        cr = rng.headers.get("Content-Range", "")
        assert cr.startswith("bytes 0-1023/"), cr
        assert int(rng.headers.get("Content-Length", "0")) == 1024
        assert len(rng.content) == 1024
        # And a mid-file range to confirm seekability
        if total > 4096:
            mid_start = total // 2
            mid_end = mid_start + 1023
            rng2 = requests.get(f"{API}/files/{path}",
                                headers={"Range": f"bytes={mid_start}-{mid_end}"})
            assert rng2.status_code == 206
            assert rng2.headers.get("Content-Range") == f"bytes {mid_start}-{mid_end}/{total}"


class TestLargeUploadStreaming:
    """Validates the streaming put_object_stream + run_in_threadpool path with ~80-100MB file."""
    def test_large_video_upload(self, auth_headers):
        # ~90MB target
        big = _make_large_video(target_mb=90)
        try:
            size = big.stat().st_size
            assert size > 50 * 1024 * 1024, f"Expected >50MB file, got {size}"
            # Stream from disk so the test client itself does not buffer
            with open(big, "rb") as f:
                files = {"file": ("big.mp4", f, "video/mp4")}
                data = {"title": "TEST_big_" + uuid.uuid4().hex[:6],
                        "description": "streaming-large", "tags": "test,big"}
                r = requests.post(f"{API}/media", files=files, data=data,
                                  headers=auth_headers, timeout=600)
            assert r.status_code == 200, f"Large upload failed: {r.status_code} {r.text[:500]}"
            body = r.json()
            assert body["media_type"] == "video"
            assert body["id"]
            MEDIA_IDS_TO_CLEANUP.append(body["id"])
            # Verify file is actually readable via /api/files (warms cache; may be slow)
            head = requests.get(f"{API}/files/{body['storage_path']}",
                                headers={"Range": "bytes=0-1023"}, timeout=120)
            assert head.status_code == 206
            assert int(head.headers.get("Content-Length", "0")) == 1024
        finally:
            try:
                big.unlink()
            except OSError:
                pass


class TestRegressionAfterFix:
    def test_edit_and_like_and_comment(self, auth_headers):
        # create a small image
        files = {"file": ("e.png", io.BytesIO(PNG_BYTES), "image/png")}
        data = {"title": "TEST_edit_" + uuid.uuid4().hex[:6], "description": "d", "tags": "a,b"}
        r = requests.post(f"{API}/media", files=files, data=data, headers=auth_headers)
        assert r.status_code == 200
        mid = r.json()["id"]
        MEDIA_IDS_TO_CLEANUP.append(mid)

        # PUT edit (server uses PUT /api/media/{id} via MediaEditReq)
        new_title = "TEST_edit_renamed_" + uuid.uuid4().hex[:4]
        pr = requests.put(f"{API}/media/{mid}",
                          json={"title": new_title, "description": "new desc",
                                "tags": "x,y,z"},
                          headers=auth_headers)
        assert pr.status_code == 200, pr.text
        assert pr.json()["title"] == new_title
        assert "x" in pr.json()["tags"]

        # Like toggle
        lr = requests.post(f"{API}/media/{mid}/like", headers=auth_headers)
        assert lr.status_code == 200
        assert lr.json().get("liked") in (True, False)

        # Comment create + list
        cr = requests.post(f"{API}/media/{mid}/comments",
                           json={"text": "TEST_comment " + uuid.uuid4().hex[:5]},
                           headers=auth_headers)
        assert cr.status_code == 200, cr.text
        cl = requests.get(f"{API}/media/{mid}/comments")
        assert cl.status_code == 200
        assert any("TEST_comment" in (c.get("text") or c.get("content") or "")
                   for c in cl.json())

    def test_explore_and_search(self):
        r = requests.get(f"{API}/media?limit=20")
        assert r.status_code == 200
        assert isinstance(r.json(), list)
        # Search by tag (we tagged uploads with 'test')
        rt = requests.get(f"{API}/media?tag=test")
        assert rt.status_code == 200
        # Search by query
        rq = requests.get(f"{API}/media?q=TEST_")
        assert rq.status_code == 200


# --------------------- Teardown ---------------------
@pytest.fixture(scope="module", autouse=True)
def _cleanup(admin_token):
    yield
    headers = {"Authorization": f"Bearer {admin_token}"}
    for mid in MEDIA_IDS_TO_CLEANUP:
        try:
            requests.delete(f"{API}/media/{mid}", headers=headers, timeout=30)
        except Exception:
            pass
