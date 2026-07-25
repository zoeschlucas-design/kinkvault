"""Backend tests for KinkVault API"""
import os
import io
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://passion-archive-2.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN_EMAIL = "admin@kinkvault.com"
ADMIN_PASSWORD = os.getenv("KV_ADMIN_PASSWORD", "AdminKink2026!")
TEST_USER_EMAIL = "testuser@kinkvault.com"
TEST_USER_PASSWORD = os.getenv("KV_TESTUSER_PASSWORD", "TestUser2026!")

# 1x1 PNG
PNG_BYTES = bytes.fromhex(
    "89504E470D0A1A0A0000000D49484452000000010000000108060000001F15C489"
    "0000000D49444154789C63F8CFC0F00F000301010050D9F4530000000049454E44AE426082"
)


@pytest.fixture(scope="session")
def session():
    return requests.Session()


@pytest.fixture(scope="session")
def admin_token(session):
    r = session.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, f"Admin login failed: {r.status_code} {r.text}"
    return r.json()["token"]


@pytest.fixture(scope="session")
def user_creds():
    # Use registered testuser or create fresh
    return {"email": TEST_USER_EMAIL, "password": TEST_USER_PASSWORD}


@pytest.fixture(scope="session")
def user_token(user_creds):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=user_creds)
    if r.status_code != 200:
        # try register
        uname = "testuser" + uuid.uuid4().hex[:6]
        rr = s.post(f"{API}/auth/register", json={
            "email": f"TEST_{uname}@kinkvault.com",
            "password": os.getenv("KV_TESTUSER_PASSWORD", "TestUser2026!"),
            "username": uname,
        })
        assert rr.status_code == 200, rr.text
        return rr.json()["token"]
    return r.json()["token"]


# ------- Auth -------
class TestAuth:
    def test_register_new_user(self):
        uname = "TEST_u" + uuid.uuid4().hex[:8]
        r = requests.post(f"{API}/auth/register", json={
            "email": f"{uname}@kinkvault.com",
            "password": "Passw0rd!",
            "username": uname,
        })
        assert r.status_code == 200, r.text
        data = r.json()
        assert "token" in data and "user" in data
        assert data["user"]["email"] == f"{uname}@kinkvault.com".lower()
        assert data["user"]["username"] == uname.lower()

    def test_register_duplicate_email(self):
        uname = "TEST_dup" + uuid.uuid4().hex[:6]
        payload = {"email": f"{uname}@kinkvault.com", "password": "Passw0rd!", "username": uname}
        r1 = requests.post(f"{API}/auth/register", json=payload)
        assert r1.status_code == 200
        r2 = requests.post(f"{API}/auth/register", json=payload)
        assert r2.status_code == 400

    def test_login_admin(self, admin_token):
        assert isinstance(admin_token, str) and len(admin_token) > 10

    def test_login_invalid(self):
        r = requests.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": "wrong"})
        assert r.status_code == 401

    def test_me_with_bearer(self, admin_token):
        r = requests.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {admin_token}"})
        assert r.status_code == 200
        assert r.json()["user"]["role"] == "admin"

    def test_me_unauthenticated(self):
        r = requests.get(f"{API}/auth/me")
        assert r.status_code == 401


# ------- Media -------
class TestMedia:
    media_id = None

    def test_list_media_public(self):
        r = requests.get(f"{API}/media")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_upload_image(self, user_token):
        files = {"file": ("test.png", io.BytesIO(PNG_BYTES), "image/png")}
        data = {"title": "TEST_image_" + uuid.uuid4().hex[:6], "description": "test desc", "tags": "test,leather"}
        r = requests.post(f"{API}/media", files=files, data=data,
                          headers={"Authorization": f"Bearer {user_token}"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["media_type"] == "image"
        assert "leather" in body["tags"]
        assert body["id"]
        TestMedia.media_id = body["id"]

    def test_get_media_detail(self):
        assert TestMedia.media_id
        r = requests.get(f"{API}/media/{TestMedia.media_id}")
        assert r.status_code == 200
        d = r.json()
        assert d["id"] == TestMedia.media_id
        assert d["views"] >= 1

    def test_file_serving(self):
        r = requests.get(f"{API}/media/{TestMedia.media_id}")
        path = r.json()["storage_path"]
        rr = requests.get(f"{API}/files/{path}")
        assert rr.status_code == 200
        assert rr.headers.get("Content-Type", "").startswith("image/")

    def test_search_filter(self):
        r = requests.get(f"{API}/media", params={"tag": "leather"})
        assert r.status_code == 200
        assert any(m["id"] == TestMedia.media_id for m in r.json())

    def test_media_type_filter(self):
        r = requests.get(f"{API}/media", params={"media_type": "image"})
        assert r.status_code == 200
        assert all(m["media_type"] == "image" for m in r.json())

    def test_search_query(self):
        r = requests.get(f"{API}/media", params={"q": "TEST_image"})
        assert r.status_code == 200
        assert len(r.json()) >= 1

    def test_popular_tags(self):
        r = requests.get(f"{API}/tags/popular")
        assert r.status_code == 200
        assert isinstance(r.json(), list)


# ------- Likes & Comments -------
class TestEngagement:
    def test_like_requires_auth(self):
        r = requests.post(f"{API}/media/{TestMedia.media_id}/like")
        assert r.status_code == 401

    def test_toggle_like(self, user_token):
        h = {"Authorization": f"Bearer {user_token}"}
        r1 = requests.post(f"{API}/media/{TestMedia.media_id}/like", headers=h)
        assert r1.status_code == 200
        liked1 = r1.json()["liked"]
        r2 = requests.post(f"{API}/media/{TestMedia.media_id}/like", headers=h)
        assert r2.status_code == 200
        assert r2.json()["liked"] != liked1

    def test_add_comment(self, user_token):
        h = {"Authorization": f"Bearer {user_token}"}
        r = requests.post(f"{API}/media/{TestMedia.media_id}/comments",
                          json={"text": "TEST_comment_" + uuid.uuid4().hex[:6]}, headers=h)
        assert r.status_code == 200
        assert r.json()["id"]

    def test_list_comments(self):
        r = requests.get(f"{API}/media/{TestMedia.media_id}/comments")
        assert r.status_code == 200
        assert len(r.json()) >= 1


# ------- Profiles & follow -------
class TestProfiles:
    def test_get_admin_profile(self):
        r = requests.get(f"{API}/users/admin")
        assert r.status_code == 200
        d = r.json()
        assert d["username"] == "admin"
        assert "followers" in d and "media_count" in d

    def test_profile_update(self, user_token):
        h = {"Authorization": f"Bearer {user_token}"}
        new_bio = "TEST_bio_" + uuid.uuid4().hex[:6]
        r = requests.put(f"{API}/auth/profile", json={"bio": new_bio}, headers=h)
        assert r.status_code == 200
        assert r.json()["user"]["bio"] == new_bio

    def test_follow_admin(self, user_token):
        # Get admin user_id via profile (need id) - profile returns id
        prof = requests.get(f"{API}/users/admin").json()
        admin_id = prof["id"]
        h = {"Authorization": f"Bearer {user_token}"}
        r = requests.post(f"{API}/users/{admin_id}/follow", headers=h)
        assert r.status_code == 200
        # toggle off
        r2 = requests.post(f"{API}/users/{admin_id}/follow", headers=h)
        assert r2.status_code == 200
        assert r.json()["following"] != r2.json()["following"]


# ------- Admin -------
class TestAdmin:
    def test_admin_stats(self, admin_token):
        r = requests.get(f"{API}/admin/stats", headers={"Authorization": f"Bearer {admin_token}"})
        assert r.status_code == 200
        d = r.json()
        for k in ("users", "media", "videos", "images", "comments"):
            assert k in d

    def test_admin_stats_forbidden_for_user(self, user_token):
        r = requests.get(f"{API}/admin/stats", headers={"Authorization": f"Bearer {user_token}"})
        assert r.status_code == 403

    def test_admin_list_media(self, admin_token):
        r = requests.get(f"{API}/admin/media", headers={"Authorization": f"Bearer {admin_token}"})
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_admin_delete_media(self, admin_token, user_token):
        # Upload a new one as user, delete as admin
        files = {"file": ("d.png", io.BytesIO(PNG_BYTES), "image/png")}
        data = {"title": "TEST_del_" + uuid.uuid4().hex[:6], "tags": "delete"}
        ru = requests.post(f"{API}/media", files=files, data=data,
                           headers={"Authorization": f"Bearer {user_token}"})
        assert ru.status_code == 200
        mid = ru.json()["id"]
        rd = requests.delete(f"{API}/media/{mid}", headers={"Authorization": f"Bearer {admin_token}"})
        assert rd.status_code == 200
        rg = requests.get(f"{API}/media/{mid}")
        assert rg.status_code == 404
