# Iteration 33: AI backfill retry/stop, storage ops status (DB-backed), clear-cache,
# DM block checks, reblog/notes/report, AI chat removal, regression basics.
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN = ("admin@kinkvault.com", "AdminKink2026!")
U1 = ("creator@kinkvault.com", "Creator2026!")
U2 = ("tester2@kinkvault.com", "TestUser2026!")


def _login(email, pw):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed for {email}: {r.status_code}")
    d = r.json()
    s.headers.update({"Authorization": f"Bearer {d['token']}"})
    s.user = d["user"]
    return s


@pytest.fixture(scope="module")
def admin():
    return _login(*ADMIN)


@pytest.fixture(scope="module")
def u1():
    return _login(*U1)


@pytest.fixture(scope="module")
def u2():
    return _login(*U2)


# --- AI backfill: retry + stop -------------------------------------------------
class TestBackfill:
    job_id = None

    def test_start_ai_job(self, admin):
        r = admin.post(f"{API}/admin/backfill-ai?force=1&limit=2", timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok"] is True and isinstance(d["job_id"], str)
        assert d["queued"] <= 2
        TestBackfill.job_id = d["job_id"]

    def test_job_goes_retrying_with_reason(self, admin):
        jid = TestBackfill.job_id
        assert jid
        seen = []
        data = None
        for _ in range(40):  # up to ~120s
            data = admin.get(f"{API}/admin/backfill-status/{jid}", timeout=30).json()
            seen.append(data.get("status"))
            if data.get("status") in ("retrying", "done"):
                break
            time.sleep(3)
        print("statuses seen:", seen)
        print("job:", {k: data.get(k) for k in ("status", "total", "processed", "failed", "retry_round", "retry_pending", "next_retry_at")})
        print("skipped:", data.get("skipped"))
        assert data["status"] in ("retrying", "done")
        if data["status"] == "retrying":
            assert data.get("next_retry_at")
            assert data.get("skipped"), "retrying job should list skipped items"
            for it in data["skipped"]:
                assert {"id", "reason", "attempts", "permanent"} <= set(it)
                assert isinstance(it["attempts"], int)

    def test_active_lists_job(self, admin):
        rows = admin.get(f"{API}/admin/backfill-active", timeout=30).json()
        assert isinstance(rows, list)
        print("active:", rows)
        st = admin.get(f"{API}/admin/backfill-status/{TestBackfill.job_id}", timeout=30).json()["status"]
        if st in ("running", "retrying"):
            assert any(r["job_id"] == TestBackfill.job_id for r in rows)

    def test_stop_job(self, admin):
        jid = TestBackfill.job_id
        r = admin.post(f"{API}/admin/backfill-stop/{jid}", timeout=30)
        assert r.status_code == 200 and r.json()["ok"] is True
        final = None
        for _ in range(10):
            final = admin.get(f"{API}/admin/backfill-status/{jid}", timeout=30).json()
            if final["status"] in ("stopped", "done"):
                break
            time.sleep(2)
        print("final status:", final["status"])
        assert final["status"] in ("stopped", "done")
        rows = admin.get(f"{API}/admin/backfill-active", timeout=30).json()
        assert not any(r["job_id"] == jid for r in rows)

    def test_stop_unknown_404(self, admin):
        r = admin.post(f"{API}/admin/backfill-stop/nonexistent-job-xyz", timeout=30)
        assert r.status_code == 404

    def test_status_unknown_404(self, admin):
        r = admin.get(f"{API}/admin/backfill-status/nonexistent-job-xyz", timeout=30)
        assert r.status_code == 404

    def test_non_staff_forbidden(self, u1):
        assert u1.get(f"{API}/admin/backfill-active", timeout=30).status_code in (401, 403)


# --- Storage ops (status only; never POST migrate/purge) -----------------------
class TestStorageOps:
    def test_migrate_status_shape(self, admin):
        d = admin.get(f"{API}/admin/migrate-r2/status", timeout=30).json()
        for k in ("running", "done", "total", "migrated", "skipped", "failed"):
            assert k in d
        assert "_id" not in d and "heartbeat" not in d

    def test_purge_status_shape(self, admin):
        d = admin.get(f"{API}/admin/purge-old-store/status", timeout=30).json()
        for k in ("running", "done", "total", "deleted", "kept", "failed"):
            assert k in d

    def test_broken_scan_consistent(self, admin):
        r = admin.post(f"{API}/admin/broken-file-scan", timeout=30)
        assert r.status_code == 200
        print("scan start:", r.json())
        r2 = admin.post(f"{API}/admin/broken-file-scan", timeout=30).json()
        print("second start:", r2)
        st = admin.get(f"{API}/admin/broken-file-scan/status", timeout=30).json()
        if st["running"]:
            assert r2.get("ok") is False and r2.get("reason") == "already running"
        # consistency across several calls (multi-instance safe)
        snaps = []
        for _ in range(5):
            s = admin.get(f"{API}/admin/broken-file-scan/status", timeout=30).json()
            snaps.append((s["total"], s["checked"], s["running"]))
            time.sleep(0.5)
        print("scan snaps:", snaps)
        totals = {t for t, _, _ in snaps if t}
        assert len(totals) <= 1
        checked = [c for _, c, _ in snaps]
        assert checked == sorted(checked), "checked must be monotonic, no flipping"
        assert {"running", "done", "total", "checked", "missing"} <= set(s)


# --- System / cache ------------------------------------------------------------
class TestSystem:
    def test_system_stats_host(self, admin):
        d = admin.get(f"{API}/admin/system-stats", timeout=30).json()
        assert "host" in d and "app_cache_mb" in d

    def test_clear_cache(self, admin):
        r = admin.post(f"{API}/admin/clear-cache", timeout=60)
        assert r.status_code == 200
        d = r.json()
        assert d["ok"] is True and isinstance(d["freed_mb"], (int, float)) and d["host"]

    def test_clear_cache_non_admin(self, u1):
        assert u1.post(f"{API}/admin/clear-cache", timeout=30).status_code in (401, 403)


# --- DMs & blocking -------------------------------------------------------------
class TestDMBlock:
    def test_dm_create_send_and_block(self, u1, u2):
        # ensure not blocked to start
        for a, b in ((u1, u2), (u2, u1)):
            blocks = a.get(f"{API}/me/blocks", timeout=30).json()
            if any(x["id"] == b.user["id"] for x in blocks):
                a.post(f"{API}/users/{b.user['id']}/block", timeout=30)
        r = u1.post(f"{API}/conversations", json={"type": "dm", "member_ids": [u2.user["id"]]}, timeout=30)
        assert r.status_code == 200, r.text
        cid = r.json()["id"]
        # dedupe
        r2 = u1.post(f"{API}/conversations", json={"type": "dm", "member_ids": [u2.user["id"]]}, timeout=30)
        assert r2.json()["id"] == cid
        m = u1.post(f"{API}/conversations/{cid}/messages", json={"text": "TEST_hello"}, timeout=30)
        assert m.status_code == 200 and m.json()["text"] == "TEST_hello"
        msgs = u2.get(f"{API}/conversations/{cid}/messages", timeout=30).json()
        assert any(x["text"] == "TEST_hello" for x in msgs)

        # u2 blocks u1 -> u1 cannot create or send
        b = u2.post(f"{API}/users/{u1.user['id']}/block", timeout=30)
        assert b.json()["blocked"] is True
        try:
            assert u1.post(f"{API}/conversations", json={"type": "dm", "member_ids": [u2.user["id"]]}, timeout=30).status_code == 403
            assert u1.post(f"{API}/conversations/{cid}/messages", json={"text": "TEST_blocked"}, timeout=30).status_code == 403
            # blocker also cannot send
            assert u2.post(f"{API}/conversations/{cid}/messages", json={"text": "TEST_blocked2"}, timeout=30).status_code == 403
            # attachment path
            files = {"file": ("t.png", b"\x89PNG\r\n\x1a\n" + b"0" * 64, "image/png")}
            ra = u1.post(f"{API}/conversations/{cid}/attachment", files=files, data={"text": ""}, timeout=30)
            print("attachment while blocked:", ra.status_code, ra.text[:150])
        finally:
            u2.post(f"{API}/users/{u1.user['id']}/block", timeout=30)  # unblock
        assert u1.post(f"{API}/conversations/{cid}/messages", json={"text": "TEST_after_unblock"}, timeout=30).status_code == 200


# --- Tumblr features --------------------------------------------------------------
class TestTumblr:
    def test_reblog_notes_report(self, u1, admin):
        feed = u1.get(f"{API}/feed?limit=8", timeout=30).json()
        items = feed if isinstance(feed, list) else feed.get("items", [])
        target = next((i for i in items if i.get("author_id") != u1.user["id"]), None)
        if not target:
            pytest.skip("no media in feed")
        mid = target["id"]
        r = u1.post(f"{API}/media/{mid}/reblog", json={}, timeout=30).json()
        try:
            notes = u1.get(f"{API}/media/{mid}/notes", timeout=30).json()
            names = [x["username"] for x in notes["reblogs"]]
            if r["reblogged"]:
                assert u1.user["username"] in names
            else:
                assert u1.user["username"] not in names
        finally:
            r2 = u1.post(f"{API}/media/{mid}/reblog", json={}, timeout=30).json()
            assert r2["reblogged"] != r["reblogged"]
        rep = u1.post(f"{API}/report", json={"target_type": "media", "target_id": mid, "reason": "TEST_report please ignore"}, timeout=30)
        assert rep.status_code == 200
        assert u1.post(f"{API}/report", json={"target_type": "media", "target_id": mid, "reason": "x"}, timeout=30).status_code == 422

    def test_spotlight(self):
        r = requests.get(f"{API}/spotlight/verified", timeout=30)
        assert r.status_code == 200
        print("spotlight count:", len(r.json()) if isinstance(r.json(), list) else r.json())

    def test_ai_chat_removed(self, u1):
        assert u1.post(f"{API}/ai/chat", json={"message": "hi"}, timeout=30).status_code == 404


# --- Regression ---------------------------------------------------------------------
def test_health_and_feed():
    assert requests.get(f"{API}/health", timeout=30).json().get("ok") is True
    assert requests.get(f"{API}/feed?limit=4", timeout=30).status_code == 200
