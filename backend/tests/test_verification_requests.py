# Iteration 31: Verification requests, verified filter on /api/media, comment display_name/verified
import os
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "admin@kinkvault.com", "password": "AdminKink2026!"}


def _session(token=None):
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    if token:
        s.headers.update({"Authorization": f"Bearer {token}"})
    return s


def _login(email, pw):
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _register():
    name = f"test_v{uuid.uuid4().hex[:8]}"
    r = requests.post(f"{BASE_URL}/api/auth/register",
                      json={"email": f"{name}@example.com", "password": "TestUser2026!", "username": name})
    assert r.status_code in (200, 201), r.text
    d = r.json()
    return name, d["token"], d["user"]["id"]


@pytest.fixture(scope="module")
def admin():
    return _session(_login(ADMIN['email'], ADMIN['password']))


@pytest.fixture(scope="module")
def user_a():
    name, tok, uid = _register()
    return {"name": name, "s": _session(tok), "id": uid}


@pytest.fixture(scope="module")
def user_b():
    name, tok, uid = _register()
    return {"name": name, "s": _session(tok), "id": uid}


def _find_req(admin, username):
    rows = admin.get(f"{BASE_URL}/api/admin/verification-requests").json()
    return next((r for r in rows if r["username"] == username), None)


# --- Verification request create/validation ---
class TestVerificationRequest:
    def test_me_initial(self, user_a):
        r = user_a["s"].get(f"{BASE_URL}/api/verification/me")
        assert r.status_code == 200
        assert r.json() == {"verified": False, "request": None}

    def test_unauth_request(self):
        r = requests.post(f"{BASE_URL}/api/verification/request", json={"reason": "a" * 20})
        assert r.status_code == 401

    def test_short_reason(self, user_a):
        r = user_a["s"].post(f"{BASE_URL}/api/verification/request", json={"reason": "short"})
        assert r.status_code == 422

    def test_create_and_duplicate(self, user_a):
        r = user_a["s"].post(f"{BASE_URL}/api/verification/request",
                             json={"reason": "I am a real archivist creator", "links": "https://x.com/me"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "pending" and d["username"] == user_a["name"] and d["links"] == "https://x.com/me"
        me = user_a["s"].get(f"{BASE_URL}/api/verification/me").json()
        assert me["request"]["status"] == "pending"
        dup = user_a["s"].post(f"{BASE_URL}/api/verification/request", json={"reason": "I am a real archivist creator"})
        assert dup.status_code == 400

    def test_admin_already_verified(self, admin):
        r = admin.post(f"{BASE_URL}/api/verification/request", json={"reason": "admin wants verify"})
        assert r.status_code == 400


# --- Admin queue + decisions ---
class TestAdminDecision:
    def test_non_admin_403(self, user_a):
        assert user_a["s"].get(f"{BASE_URL}/api/admin/verification-requests").status_code == 403

    def test_non_admin_decision_403(self, user_a):
        r = user_a["s"].post(f"{BASE_URL}/api/admin/verification-requests/000000000000000000000000/decision",
                             json={"approve": True})
        assert r.status_code == 403

    def test_decision_404(self, admin):
        r = admin.post(f"{BASE_URL}/api/admin/verification-requests/000000000000000000000000/decision", json={"approve": True})
        assert r.status_code == 404
        r = admin.post(f"{BASE_URL}/api/admin/verification-requests/bad/decision", json={"approve": True})
        assert r.status_code == 404

    def test_deny_then_reapply(self, admin, user_b):
        r = user_b["s"].post(f"{BASE_URL}/api/verification/request", json={"reason": "please verify me thanks"})
        assert r.status_code == 200
        row = _find_req(admin, user_b["name"])
        assert row and row["reason"] == "please verify me thanks" and "media_count" in row
        d = admin.post(f"{BASE_URL}/api/admin/verification-requests/{row['id']}/decision",
                       json={"approve": False, "note": "need more links"})
        assert d.status_code == 200 and d.json()["status"] == "denied"
        again = admin.post(f"{BASE_URL}/api/admin/verification-requests/{row['id']}/decision", json={"approve": True})
        assert again.status_code == 400
        me = user_b["s"].get(f"{BASE_URL}/api/verification/me").json()
        assert me["verified"] is False and me["request"]["status"] == "denied" and me["request"]["note"] == "need more links"
        assert _find_req(admin, user_b["name"]) is None
        n = user_b["s"].get(f"{BASE_URL}/api/notifications").json()
        items = n if isinstance(n, list) else n.get("items", n.get("notifications", []))
        assert any(x.get("type") == "verification" for x in items)
        re_ = user_b["s"].post(f"{BASE_URL}/api/verification/request", json={"reason": "second try with more links"})
        assert re_.status_code == 200

    def test_approve(self, admin, user_a):
        row = _find_req(admin, user_a["name"])
        assert row
        d = admin.post(f"{BASE_URL}/api/admin/verification-requests/{row['id']}/decision", json={"approve": True})
        assert d.status_code == 200 and d.json()["status"] == "approved"
        me = user_a["s"].get(f"{BASE_URL}/api/verification/me").json()
        assert me["verified"] is True
        prof = requests.get(f"{BASE_URL}/api/users/{user_a['name']}")
        if prof.status_code == 200:
            assert prof.json().get("verified") is True
        r = user_a["s"].post(f"{BASE_URL}/api/verification/request", json={"reason": "again again again"})
        assert r.status_code == 400


# --- Verified filter on /api/media ---
class TestVerifiedFilter:
    def test_verified_only(self):
        r = requests.get(f"{BASE_URL}/api/media?verified=true")
        assert r.status_code == 200
        items = r.json()
        assert all(m.get("author_verified") is True for m in items)

    def test_verified_following_intersect(self, user_b):
        r = user_b["s"].get(f"{BASE_URL}/api/media?verified=true&following=true")
        assert r.status_code == 200
        assert r.json() == []

    def test_verified_following_with_admin(self, user_b):
        admin_items = requests.get(f"{BASE_URL}/api/media?verified=true").json()
        if not admin_items:
            pytest.skip("no media")
        target = admin_items[0]["author_username"]
        tid = admin_items[0]["author_id"]
        fr = user_b["s"].post(f"{BASE_URL}/api/users/{tid}/follow")
        assert fr.status_code in (200, 201), fr.text
        r = user_b["s"].get(f"{BASE_URL}/api/media?verified=true&following=true").json()
        assert len(r) > 0 and all(m["author_username"] == target for m in r)
        user_b["s"].post(f"{BASE_URL}/api/users/{tid}/follow")  # toggle back (if toggle)


# --- Comments: display_name + verified ---
class TestCommentDisplay:
    def test_comment_fields(self, admin, user_b):
        items = requests.get(f"{BASE_URL}/api/media").json()
        if not items:
            pytest.skip("no media")
        mid = items[0]["id"]
        r = admin.post(f"{BASE_URL}/api/media/{mid}/comments", json={"text": "TEST_ admin comment"})
        assert r.status_code == 200
        c = r.json()
        assert c["verified"] is True and c["display_name"]
        r2 = user_b["s"].post(f"{BASE_URL}/api/media/{mid}/comments", json={"text": "TEST_ user comment"})
        assert r2.status_code == 200 and r2.json()["verified"] is False
        lst = requests.get(f"{BASE_URL}/api/media/{mid}/comments").json()
        flat = []
        for x in lst:
            flat.append(x)
            flat.extend(x.get("replies", []))
        mine = {x["id"]: x for x in flat}
        assert mine[c["id"]]["verified"] is True and mine[c["id"]]["display_name"] == c["display_name"]
        assert mine[r2.json()["id"]]["verified"] is False
        assert mine[r2.json()["id"]]["username"] == user_b["name"]
        # cleanup
        for cid in (c["id"], r2.json()["id"]):
            admin.delete(f"{BASE_URL}/api/comments/{cid}")
