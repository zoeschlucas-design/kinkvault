"""Tests for iteration 3 NEW features: media edit, admin/mod suite, ban, lock-comments, comment delete."""
import os
import io
import uuid
import pytest
import requests

BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or "https://passion-archive-2.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN_EMAIL = "admin@kinkvault.com"
ADMIN_PASSWORD = os.getenv("KV_ADMIN_PASSWORD", "AdminKink2026!")
TESTUSER_EMAIL = "testuser@kinkvault.com"
TESTUSER_PASSWORD = os.getenv("KV_TESTUSER_PASSWORD", "TestUser2026!")

PNG_BYTES = bytes.fromhex(
    "89504E470D0A1A0A0000000D49484452000000010000000108060000001F15C489"
    "0000000D49444154789C63F8CFC0F00F000301010050D9F4530000000049454E44AE426082"
)


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def testuser():
    """Existing seeded testuser. Ensure unbanned and role=user at start (cleanup-safe)."""
    r = requests.post(f"{API}/auth/login", json={"email": TESTUSER_EMAIL, "password": TESTUSER_PASSWORD})
    assert r.status_code == 200, f"Cannot login testuser: {r.status_code} {r.text}"
    d = r.json()
    return {"id": d["user"]["id"], "username": d["user"]["username"], "token": d["token"]}


@pytest.fixture(scope="module")
def secondary_user():
    """Throwaway secondary user we can promote to moderator and use for mod-view tests."""
    uname = "TESTmod" + uuid.uuid4().hex[:6]
    email = f"{uname}@kinkvault.com"
    pwd = "ModPass2026!"
    r = requests.post(f"{API}/auth/register", json={"email": email, "password": pwd, "username": uname})
    assert r.status_code == 200, r.text
    d = r.json()
    return {"id": d["user"]["id"], "username": d["user"]["username"],
            "email": email, "password": pwd, "token": d["token"]}


@pytest.fixture(scope="module")
def owned_media(testuser):
    """Media owned by testuser, used for edit + comment-delete tests."""
    files = {"file": ("t.png", io.BytesIO(PNG_BYTES), "image/png")}
    data = {"title": f"TEST_owned_{uuid.uuid4().hex[:6]}", "description": "orig", "tags": "owned,edit"}
    r = requests.post(f"{API}/media", files=files, data=data, headers=_auth(testuser["token"]))
    assert r.status_code == 200, r.text
    return r.json()


# ---------------- PUT /api/media/{id} - edit after upload ----------------
class TestMediaEdit:
    def test_owner_can_edit(self, testuser, owned_media):
        mid = owned_media["id"]
        payload = {"title": "TEST_edited_title", "description": "new desc", "tags": "a,b,c"}
        r = requests.put(f"{API}/media/{mid}", json=payload, headers=_auth(testuser["token"]))
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["title"] == "TEST_edited_title"
        assert d["description"] == "new desc"
        assert sorted(d["tags"]) == ["a", "b", "c"]
        # GET to verify persistence
        g = requests.get(f"{API}/media/{mid}")
        assert g.status_code == 200
        assert g.json()["title"] == "TEST_edited_title"

    def test_non_owner_cannot_edit(self, secondary_user, owned_media):
        mid = owned_media["id"]
        r = requests.put(f"{API}/media/{mid}", json={"title": "hack"},
                         headers=_auth(secondary_user["token"]))
        assert r.status_code == 403

    def test_admin_can_edit_any(self, admin_token, owned_media):
        mid = owned_media["id"]
        r = requests.put(f"{API}/media/{mid}", json={"description": "by admin"},
                         headers=_auth(admin_token))
        assert r.status_code == 200
        assert r.json()["description"] == "by admin"

    def test_edit_requires_auth(self, owned_media):
        r = requests.put(f"{API}/media/{owned_media['id']}", json={"title": "x"})
        assert r.status_code == 401


# ---------------- Admin stats + role enforcement ----------------
class TestAdminStats:
    def test_admin_stats_ok(self, admin_token):
        r = requests.get(f"{API}/admin/stats", headers=_auth(admin_token))
        assert r.status_code == 200
        d = r.json()
        for k in ("users", "admins", "moderators", "banned", "media",
                  "videos", "images", "featured", "hidden", "comments"):
            assert k in d, f"missing key {k}"
            assert isinstance(d[k], int)
        assert d["admins"] >= 1

    def test_user_forbidden(self, testuser):
        r = requests.get(f"{API}/admin/stats", headers=_auth(testuser["token"]))
        assert r.status_code == 403

    def test_unauth_forbidden(self):
        r = requests.get(f"{API}/admin/stats")
        assert r.status_code == 401


# ---------------- Admin content moderation ----------------
class TestContentModeration:
    def test_feature_then_unfeature_and_sort(self, admin_token, owned_media):
        mid = owned_media["id"]
        r = requests.post(f"{API}/admin/media/{mid}/feature", json={"value": True},
                          headers=_auth(admin_token))
        assert r.status_code == 200 and r.json()["featured"] is True
        # listing should sort featured first
        lr = requests.get(f"{API}/media", params={"limit": 5})
        assert lr.status_code == 200
        ids = [m["id"] for m in lr.json()]
        assert mid in ids and lr.json()[0]["featured"] is True
        # unfeature
        r2 = requests.post(f"{API}/admin/media/{mid}/feature", json={"value": False},
                           headers=_auth(admin_token))
        assert r2.status_code == 200 and r2.json()["featured"] is False

    def test_hide_excludes_from_public_feed(self, admin_token, owned_media):
        mid = owned_media["id"]
        rh = requests.post(f"{API}/admin/media/{mid}/hide", json={"value": True},
                           headers=_auth(admin_token))
        assert rh.status_code == 200
        # public listing must NOT contain hidden id
        lr = requests.get(f"{API}/media", params={"limit": 100})
        ids = [m["id"] for m in lr.json()]
        assert mid not in ids, "Hidden media still in public feed!"
        # But admin/media listing still shows it with filter=hidden
        ar = requests.get(f"{API}/admin/media", params={"filter": "hidden"},
                          headers=_auth(admin_token))
        assert ar.status_code == 200
        assert mid in [m["id"] for m in ar.json()]
        # unhide
        ru = requests.post(f"{API}/admin/media/{mid}/hide", json={"value": False},
                           headers=_auth(admin_token))
        assert ru.status_code == 200

    def test_lock_comments_blocks_user_comment(self, admin_token, testuser, owned_media):
        mid = owned_media["id"]
        rl = requests.post(f"{API}/admin/media/{mid}/lock-comments", json={"value": True},
                           headers=_auth(admin_token))
        assert rl.status_code == 200
        # testuser (owner but role=user) should be blocked
        rc = requests.post(f"{API}/media/{mid}/comments", json={"text": "hi"},
                           headers=_auth(testuser["token"]))
        assert rc.status_code == 403
        # GET media shows comments_locked true
        gm = requests.get(f"{API}/media/{mid}")
        assert gm.json()["comments_locked"] is True
        # unlock
        ru = requests.post(f"{API}/admin/media/{mid}/lock-comments", json={"value": False},
                           headers=_auth(admin_token))
        assert ru.status_code == 200
        # comment now succeeds
        rc2 = requests.post(f"{API}/media/{mid}/comments", json={"text": "TEST_comment_unlocked"},
                            headers=_auth(testuser["token"]))
        assert rc2.status_code == 200

    def test_admin_media_search_and_filter(self, admin_token, owned_media):
        # search by title fragment
        r = requests.get(f"{API}/admin/media", params={"q": "TEST_edited_title"},
                         headers=_auth(admin_token))
        assert r.status_code == 200
        assert any(m["id"] == owned_media["id"] for m in r.json())


# ---------------- Comment delete ----------------
class TestCommentDelete:
    def test_author_can_delete_own_comment(self, testuser, owned_media):
        # ensure comments unlocked first
        mid = owned_media["id"]
        rc = requests.post(f"{API}/media/{mid}/comments", json={"text": "TEST_delete_me"},
                           headers=_auth(testuser["token"]))
        assert rc.status_code == 200, rc.text
        cid = rc.json()["id"]
        rd = requests.delete(f"{API}/comments/{cid}", headers=_auth(testuser["token"]))
        assert rd.status_code == 200
        # GET comments shouldn't include it
        rl = requests.get(f"{API}/media/{mid}/comments")
        assert cid not in [c["id"] for c in rl.json()]

    def test_non_author_cannot_delete(self, testuser, secondary_user, owned_media):
        mid = owned_media["id"]
        rc = requests.post(f"{API}/media/{mid}/comments", json={"text": "TEST_other"},
                           headers=_auth(testuser["token"]))
        cid = rc.json()["id"]
        rd = requests.delete(f"{API}/comments/{cid}", headers=_auth(secondary_user["token"]))
        assert rd.status_code == 403
        # admin cleanup
        requests.delete(f"{API}/comments/{cid}", headers=_auth(testuser["token"]))

    def test_admin_can_delete_any_comment(self, admin_token, testuser, owned_media):
        mid = owned_media["id"]
        rc = requests.post(f"{API}/media/{mid}/comments", json={"text": "TEST_admin_will_delete"},
                           headers=_auth(testuser["token"]))
        cid = rc.json()["id"]
        rd = requests.delete(f"{API}/comments/{cid}", headers=_auth(admin_token))
        assert rd.status_code == 200


# ---------------- Members management (admin only) ----------------
class TestMembersManagement:
    def test_list_users(self, admin_token):
        r = requests.get(f"{API}/admin/users", headers=_auth(admin_token))
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list) and len(data) >= 1
        sample = data[0]
        assert "username" in sample and "role" in sample
        assert "media_count" in sample

    def test_search_and_role_filter(self, admin_token):
        r = requests.get(f"{API}/admin/users", params={"q": "admin"}, headers=_auth(admin_token))
        assert r.status_code == 200
        assert any(u["username"] == "admin" for u in r.json())

        r2 = requests.get(f"{API}/admin/users", params={"role": "admin"}, headers=_auth(admin_token))
        assert r2.status_code == 200
        assert all(u["role"] == "admin" for u in r2.json())

    def test_promote_demote_user(self, admin_token, secondary_user):
        uid = secondary_user["id"]
        # promote to moderator
        r = requests.put(f"{API}/admin/users/{uid}/role", json={"role": "moderator"},
                         headers=_auth(admin_token))
        assert r.status_code == 200
        assert r.json()["role"] == "moderator"
        # promote to admin
        r2 = requests.put(f"{API}/admin/users/{uid}/role", json={"role": "admin"},
                          headers=_auth(admin_token))
        assert r2.status_code == 200 and r2.json()["role"] == "admin"
        # demote back to user
        r3 = requests.put(f"{API}/admin/users/{uid}/role", json={"role": "user"},
                          headers=_auth(admin_token))
        assert r3.status_code == 200 and r3.json()["role"] == "user"

    def test_role_change_requires_admin(self, testuser, secondary_user):
        # testuser (role=user) trying to change roles
        r = requests.put(f"{API}/admin/users/{secondary_user['id']}/role",
                         json={"role": "admin"}, headers=_auth(testuser["token"]))
        assert r.status_code == 403

    def test_ban_unban_blocks_login(self, admin_token, secondary_user):
        uid = secondary_user["id"]
        # ban
        rb = requests.post(f"{API}/admin/users/{uid}/ban", json={"value": True},
                           headers=_auth(admin_token))
        assert rb.status_code == 200 and rb.json()["banned"] is True
        # banned user cannot login
        rl = requests.post(f"{API}/auth/login",
                           json={"email": secondary_user["email"], "password": secondary_user["password"]})
        assert rl.status_code == 403
        assert "banned" in rl.json().get("detail", "").lower()
        # unban
        ru = requests.post(f"{API}/admin/users/{uid}/ban", json={"value": False},
                           headers=_auth(admin_token))
        assert ru.status_code == 200 and ru.json()["banned"] is False
        # login works again
        rl2 = requests.post(f"{API}/auth/login",
                            json={"email": secondary_user["email"], "password": secondary_user["password"]})
        assert rl2.status_code == 200

    def test_purge_user_media(self, admin_token, secondary_user):
        # secondary uploads a media
        files = {"file": ("p.png", io.BytesIO(PNG_BYTES), "image/png")}
        data = {"title": f"TEST_purge_{uuid.uuid4().hex[:6]}", "tags": "purge"}
        r = requests.post(f"{API}/media", files=files, data=data,
                          headers=_auth(secondary_user["token"]))
        assert r.status_code == 200
        mid = r.json()["id"]
        # admin purges all of secondary's media
        rp = requests.delete(f"{API}/admin/users/{secondary_user['id']}/media",
                             headers=_auth(admin_token))
        assert rp.status_code == 200
        assert rp.json()["removed"] >= 1
        # media should be 404 now
        gm = requests.get(f"{API}/media/{mid}")
        assert gm.status_code == 404


# ---------------- Moderator role enforcement ----------------
class TestModeratorRole:
    def test_mod_can_access_content_but_not_members_role_endpoint(self, admin_token, secondary_user):
        uid = secondary_user["id"]
        # promote to moderator
        rp = requests.put(f"{API}/admin/users/{uid}/role", json={"role": "moderator"},
                          headers=_auth(admin_token))
        assert rp.status_code == 200
        # mod logs in
        rl = requests.post(f"{API}/auth/login",
                           json={"email": secondary_user["email"], "password": secondary_user["password"]})
        assert rl.status_code == 200
        mod_token = rl.json()["token"]
        # mod can access admin/stats and admin/media
        rs = requests.get(f"{API}/admin/stats", headers=_auth(mod_token))
        assert rs.status_code == 200
        rm = requests.get(f"{API}/admin/media", headers=_auth(mod_token))
        assert rm.status_code == 200
        # mod CANNOT change roles
        rr = requests.put(f"{API}/admin/users/{uid}/role", json={"role": "admin"},
                          headers=_auth(mod_token))
        assert rr.status_code == 403
        # mod CANNOT ban
        rb = requests.post(f"{API}/admin/users/{uid}/ban", json={"value": True},
                           headers=_auth(mod_token))
        assert rb.status_code == 403
        # mod CANNOT purge user media
        rpu = requests.delete(f"{API}/admin/users/{uid}/media", headers=_auth(mod_token))
        assert rpu.status_code == 403
        # cleanup: demote secondary back to user
        requests.put(f"{API}/admin/users/{uid}/role", json={"role": "user"},
                     headers=_auth(admin_token))


# ---------------- Cleanup: ensure testuser stays role=user & unbanned ----------------
def test_zz_final_cleanup(admin_token, testuser):
    # ensure unbanned
    requests.post(f"{API}/admin/users/{testuser['id']}/ban", json={"value": False},
                  headers=_auth(admin_token))
    # ensure role=user
    requests.put(f"{API}/admin/users/{testuser['id']}/role", json={"role": "user"},
                 headers=_auth(admin_token))
    # confirm login still works
    r = requests.post(f"{API}/auth/login", json={"email": TESTUSER_EMAIL, "password": TESTUSER_PASSWORD})
    assert r.status_code == 200
    assert r.json()["user"]["role"] == "user"
    assert r.json()["user"].get("banned", False) is False
