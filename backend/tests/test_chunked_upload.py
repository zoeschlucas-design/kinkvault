"""
Regression tests for STATELESS chunked upload (Mongo-backed sessions + chunks).
Covers: multi-chunk upload integrity, OUT-OF-ORDER chunk assembly, ownership,
cleanup after complete, and large multi-chunk video upload with thumb/AI generation.
"""
import os
import hashlib
import time
import requests
import pytest

def _load_backend_url():
    v = os.environ.get("REACT_APP_BACKEND_URL")
    if v:
        return v.rstrip("/")
    # fallback: read /app/frontend/.env
    try:
        with open("/app/frontend/.env") as fh:
            for line in fh:
                if line.startswith("REACT_APP_BACKEND_URL="):
                    return line.split("=", 1)[1].strip().rstrip("/")
    except OSError:
        pass
    raise RuntimeError("REACT_APP_BACKEND_URL not found")


BASE_URL = _load_backend_url()
API = f"{BASE_URL}/api"

ADMIN_EMAIL = "admin@kinkvault.com"
ADMIN_PASSWORD = os.getenv("KV_ADMIN_PASSWORD", "AdminKink2026!")
CREATOR_EMAIL = "creator@kinkvault.com"
CREATOR_PASSWORD = os.getenv("KV_CREATOR_PASSWORD", "Creator2026!")

CHUNK_SIZE = 1 * 1024 * 1024  # 1MB per chunk for regular tests


# ---------- helpers ----------
def _login(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=30)
    assert r.status_code == 200, f"login failed {email}: {r.status_code} {r.text}"
    return r.json()["token"]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _upload_bytes(token, data: bytes, filename, content_type, title, tags="test,chunked", chunk_order=None):
    """Upload `data` as multiple chunks. chunk_order: list of chunk indices to send (default sequential).
    Returns the completed media object."""
    total = len(data)
    init = requests.post(
        f"{API}/upload/init",
        json={"filename": filename, "size": total, "title": title, "tags": tags, "content_type": content_type},
        headers=_auth(token), timeout=30,
    )
    assert init.status_code == 200, f"init failed: {init.status_code} {init.text}"
    upload_id = init.json()["upload_id"]

    # Slice into chunks
    chunks = []
    for i in range(0, total, CHUNK_SIZE):
        chunks.append(data[i:i + CHUNK_SIZE])
    n = len(chunks)
    order = chunk_order if chunk_order is not None else list(range(n))

    for idx in order:
        r = requests.post(
            f"{API}/upload/chunk/{upload_id}?index={idx}",
            data=chunks[idx],
            headers={**_auth(token), "Content-Type": "application/octet-stream"},
            timeout=60,
        )
        assert r.status_code == 200, f"chunk {idx} failed: {r.status_code} {r.text}"
        j = r.json()
        assert j["index"] == idx and j["size"] == len(chunks[idx])

    comp = requests.post(f"{API}/upload/complete/{upload_id}", headers=_auth(token), timeout=120)
    assert comp.status_code == 200, f"complete failed: {comp.status_code} {comp.text}"
    media = comp.json()
    assert "id" in media
    return upload_id, media, n


def _fetch_media_bytes(media):
    """Given a completed media dict, fetch its served bytes via the returned url."""
    url = media.get("url")
    assert url, f"no url in media: {media}"
    # url may be absolute or relative; make absolute
    if url.startswith("/"):
        url = BASE_URL + url
    r = requests.get(url, timeout=120)
    assert r.status_code in (200, 206), f"fetch failed: {r.status_code} {url}"
    return r.content


def _delete_media(token, media_id):
    try:
        requests.delete(f"{API}/media/{media_id}", headers=_auth(token), timeout=30)
    except Exception:
        pass


# ---------- fixtures ----------
@pytest.fixture(scope="module")
def admin_token():
    return _login(ADMIN_EMAIL, ADMIN_PASSWORD)


@pytest.fixture(scope="module")
def creator_token():
    # register if needed
    r = requests.post(f"{API}/auth/register", json={
        "email": CREATOR_EMAIL, "password": CREATOR_PASSWORD, "username": "creatorx",
    }, timeout=30)
    # 200 = created, 400/409 = already exists (fine)
    return _login(CREATOR_EMAIL, CREATOR_PASSWORD)


def _make_image_bytes(size_bytes):
    """Deterministic PNG-ish bytes (actually just a valid tiny PNG padded with random)."""
    # Real 1x1 PNG so image processing has a chance to succeed if server tries
    tiny_png = bytes.fromhex(
        "89504E470D0A1A0A0000000D49484452000000010000000108060000001F15C489"
        "0000000A49444154789C6300010000000500010D0A2DB40000000049454E44AE426082"
    )
    pad = os.urandom(max(0, size_bytes - len(tiny_png)))
    return (tiny_png + pad)[:size_bytes]


# ---------- tests ----------
class TestChunkedUploadRegression:
    """BUGFIX: multi-chunk upload should work end-to-end without 'upload session not found'."""

    def test_multi_chunk_upload_integrity(self, admin_token):
        # 3.5 chunks (~3.5MB) so we get at least 4 chunks
        data = _make_image_bytes(int(3.5 * CHUNK_SIZE))
        original_sha = hashlib.sha256(data).hexdigest()
        upload_id, media, n = _upload_bytes(
            admin_token, data, "TEST_chunked.png", "image/png", "TEST_chunked_upload"
        )
        assert n >= 3, f"expected >=3 chunks, got {n}"
        assert media["media_type"] == "image"
        served = _fetch_media_bytes(media)
        assert len(served) == len(data), f"byte length mismatch {len(served)} vs {len(data)}"
        assert hashlib.sha256(served).hexdigest() == original_sha
        _delete_media(admin_token, media["id"])

    def test_out_of_order_chunk_assembly(self, admin_token):
        """CRITICAL: send chunk 2, 0, 1 (out of order) and verify byte-identical reassembly."""
        # Exactly 3 chunks
        data = _make_image_bytes(int(2.5 * CHUNK_SIZE))  # -> 3 chunks
        original_sha = hashlib.sha256(data).hexdigest()
        upload_id, media, n = _upload_bytes(
            admin_token, data, "TEST_ooo.png", "image/png",
            "TEST_out_of_order", chunk_order=[2, 0, 1],
        )
        assert n == 3
        served = _fetch_media_bytes(media)
        assert len(served) == len(data), f"OOO length mismatch {len(served)} vs {len(data)}"
        assert hashlib.sha256(served).hexdigest() == original_sha, "OOO reassembly not byte-identical"
        _delete_media(admin_token, media["id"])

    def test_bogus_upload_id_returns_404(self, admin_token):
        r = requests.post(
            f"{API}/upload/chunk/does-not-exist-xyz?index=0",
            data=b"hello",
            headers={**_auth(admin_token), "Content-Type": "application/octet-stream"},
            timeout=30,
        )
        assert r.status_code == 404
        assert "not found" in r.text.lower()

    def test_malformed_complete_upload_id_returns_404(self, admin_token):
        r = requests.post(
            f"{API}/upload/complete/does-not-exist-xyz",
            headers=_auth(admin_token),
            timeout=30,
        )
        assert r.status_code == 404
        assert "not found" in r.text.lower()

    def test_cross_user_ownership_rejected(self, admin_token, creator_token):
        # admin inits an upload; creator tries to add a chunk -> 404
        init = requests.post(
            f"{API}/upload/init",
            json={"filename": "TEST_owner.png", "size": 1024, "title": "TEST_owner",
                  "tags": "test", "content_type": "image/png"},
            headers=_auth(admin_token), timeout=30,
        )
        assert init.status_code == 200
        upload_id = init.json()["upload_id"]
        # creator attempts
        r = requests.post(
            f"{API}/upload/chunk/{upload_id}?index=0",
            data=b"x" * 512,
            headers={**_auth(creator_token), "Content-Type": "application/octet-stream"},
            timeout=30,
        )
        assert r.status_code == 404, f"expected 404 for cross-user, got {r.status_code}"
        # cleanup: admin sends a real chunk + completes so session isn't orphaned
        requests.post(
            f"{API}/upload/chunk/{upload_id}?index=0",
            data=b"x" * 512,
            headers={**_auth(admin_token), "Content-Type": "application/octet-stream"},
            timeout=30,
        )
        comp = requests.post(f"{API}/upload/complete/{upload_id}", headers=_auth(admin_token), timeout=60)
        if comp.status_code == 200:
            _delete_media(admin_token, comp.json().get("id"))

    def test_complete_cleans_up_session_and_chunks(self, admin_token):
        data = _make_image_bytes(int(1.5 * CHUNK_SIZE))  # 2 chunks
        upload_id, media, n = _upload_bytes(
            admin_token, data, "TEST_cleanup.png", "image/png", "TEST_cleanup"
        )
        # second complete -> 404 because session is gone
        r = requests.post(f"{API}/upload/complete/{upload_id}", headers=_auth(admin_token), timeout=30)
        assert r.status_code == 404, f"expected 404 on second complete, got {r.status_code} {r.text}"
        _delete_media(admin_token, media["id"])

    def test_large_multi_chunk_video(self, admin_token):
        """Upload ~16MB fake video split into 8MB chunks (as frontend does).
        Verifies backend accepts many chunks & complete succeeds. Thumb/AI are async so we
        poll GET /media/{id} for thumb_url up to ~60s."""
        # Make ~16MB payload marked as video/mp4. Content isn't a real mp4 so AI/thumb may
        # fail gracefully — that's OK per the "graceful fallback" contract. What we test:
        # (a) many chunks assemble; (b) media_type == 'video'; (c) byte-identical served.
        VIDEO_CHUNK = 8 * 1024 * 1024
        total_size = int(2.1 * VIDEO_CHUNK)  # ~16.8MB -> 3 chunks of 8MB
        data = os.urandom(total_size)
        original_sha = hashlib.sha256(data).hexdigest()

        init = requests.post(
            f"{API}/upload/init",
            json={"filename": "TEST_large.mp4", "size": total_size, "title": "TEST_large_video",
                  "tags": "test,video", "content_type": "video/mp4"},
            headers=_auth(admin_token), timeout=30,
        )
        assert init.status_code == 200
        upload_id = init.json()["upload_id"]

        # Split into 8MB chunks (mimicking the frontend)
        chunks = [data[i:i + VIDEO_CHUNK] for i in range(0, total_size, VIDEO_CHUNK)]
        assert len(chunks) >= 3, f"expected >=3 chunks, got {len(chunks)}"

        for idx, ch in enumerate(chunks):
            r = requests.post(
                f"{API}/upload/chunk/{upload_id}?index={idx}",
                data=ch,
                headers={**_auth(admin_token), "Content-Type": "application/octet-stream"},
                timeout=180,
            )
            assert r.status_code == 200, f"chunk {idx} failed: {r.status_code}"

        comp = requests.post(f"{API}/upload/complete/{upload_id}", headers=_auth(admin_token), timeout=300)
        assert comp.status_code == 200, f"complete failed: {comp.status_code} {comp.text}"
        media = comp.json()
        assert media["media_type"] == "video", f"expected video, got {media.get('media_type')}"

        # Integrity check
        served = _fetch_media_bytes(media)
        assert len(served) == total_size, f"size mismatch {len(served)} vs {total_size}"
        assert hashlib.sha256(served).hexdigest() == original_sha, "large video not byte-identical"

        # Poll for thumb_url + ai_analyzed up to ~60s (best-effort; may fail if content isn't a real mp4)
        thumb_ok = False
        ai_ok = False
        for _ in range(12):
            time.sleep(5)
            g = requests.get(f"{API}/media/{media['id']}", timeout=30)
            if g.status_code == 200:
                m = g.json()
                if m.get("thumb_url"):
                    thumb_ok = True
                if m.get("ai_analyzed"):
                    ai_ok = True
                if thumb_ok and ai_ok:
                    break
        # NOTE: since our payload is random bytes with .mp4 ext, ffmpeg will likely fail to
        # extract a frame and AI will get nothing. We record but don't hard-fail.
        print(f"[large_video] thumb_generated={thumb_ok} ai_analyzed={ai_ok}")

        _delete_media(admin_token, media["id"])
