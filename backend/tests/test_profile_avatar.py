"""Tests for username change + avatar upload (iteration 4)."""
import io
import os
import pytest
import requests
from PIL import Image

BASE_URL = os.environ['REACT_APP_BACKEND_URL'].rstrip('/') if os.environ.get('REACT_APP_BACKEND_URL') else None
# Read from frontend .env if env not set
if not BASE_URL:
    with open('/app/frontend/.env') as f:
        for line in f:
            if line.startswith('REACT_APP_BACKEND_URL='):
                BASE_URL = line.split('=', 1)[1].strip().rstrip('/')

ADMIN = {"email": "admin@kinkvault.com", "password": os.getenv("KV_ADMIN_PASSWORD", "AdminKink2026!")}
USER = {"email": "testuser@kinkvault.com", "password": os.getenv("KV_TESTUSER_PASSWORD", "TestUser2026!")}


def _login(creds):
    r = requests.post(f"{BASE_URL}/api/auth/login", json=creds, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _png_bytes():
    img = Image.new("RGB", (32, 32), (200, 30, 30))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture(scope="module")
def user_token():
    return _login(USER)


@pytest.fixture(scope="module")
def admin_token():
    return _login(ADMIN)


@pytest.fixture(scope="module")
def user_headers(user_token):
    return {"Authorization": f"Bearer {user_token}"}


@pytest.fixture(scope="module")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


class TestUsernameChange:
    def test_get_me_initially(self, user_headers):
        r = requests.get(f"{BASE_URL}/api/auth/me", headers=user_headers, timeout=30)
        assert r.status_code == 200
        assert r.json()["user"]["username"] == "testuser"

    def test_change_username_success_and_revert(self, user_headers):
        new_uname = "testuser_renamed"
        # change
        r = requests.put(f"{BASE_URL}/api/auth/profile", json={"username": new_uname}, headers=user_headers, timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["user"]["username"] == new_uname

        # GET profile by new username
        r2 = requests.get(f"{BASE_URL}/api/users/{new_uname}", timeout=30)
        assert r2.status_code == 200
        assert r2.json()["username"] == new_uname

        # revert
        r3 = requests.put(f"{BASE_URL}/api/auth/profile", json={"username": "testuser"}, headers=user_headers, timeout=30)
        assert r3.status_code == 200
        assert r3.json()["user"]["username"] == "testuser"

    def test_username_already_taken(self, user_headers):
        r = requests.put(f"{BASE_URL}/api/auth/profile", json={"username": "admin"}, headers=user_headers, timeout=30)
        assert r.status_code == 400
        body = r.json()
        assert "taken" in str(body).lower()

    def test_username_too_short(self, user_headers):
        r = requests.put(f"{BASE_URL}/api/auth/profile", json={"username": "ab"}, headers=user_headers, timeout=30)
        assert r.status_code == 400

    def test_username_normalized_chars(self, user_headers):
        # spaces->underscore, special chars stripped, lowercased
        r = requests.put(f"{BASE_URL}/api/auth/profile", json={"username": "Test User!!"}, headers=user_headers, timeout=30)
        assert r.status_code == 200
        new_u = r.json()["user"]["username"]
        assert new_u == "test_user"
        # revert
        rr = requests.put(f"{BASE_URL}/api/auth/profile", json={"username": "testuser"}, headers=user_headers, timeout=30)
        assert rr.status_code == 200

    def test_displayname_bio_still_work(self, user_headers):
        r = requests.put(f"{BASE_URL}/api/auth/profile",
                         json={"display_name": "TEST_DN", "bio": "TEST_BIO"}, headers=user_headers, timeout=30)
        assert r.status_code == 200
        u = r.json()["user"]
        assert u["display_name"] == "TEST_DN"
        assert u["bio"] == "TEST_BIO"


class TestAvatarUpload:
    avatar_url_holder = {}

    def test_avatar_upload_image(self, user_token):
        files = {"file": ("avatar.png", _png_bytes(), "image/png")}
        r = requests.post(f"{BASE_URL}/api/auth/avatar", files=files,
                          headers={"Authorization": f"Bearer {user_token}"}, timeout=120)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["avatar_url"].startswith("/api/files/")
        assert body["user"]["avatar_url"] == body["avatar_url"]
        TestAvatarUpload.avatar_url_holder["url"] = body["avatar_url"]

    def test_avatar_served_via_files_endpoint(self):
        url = TestAvatarUpload.avatar_url_holder.get("url")
        assert url, "previous upload test must have set this"
        r = requests.get(f"{BASE_URL}{url}", timeout=60)
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("image")
        assert len(r.content) >= 50

    def test_avatar_reflected_on_profile(self):
        r = requests.get(f"{BASE_URL}/api/users/testuser", timeout=30)
        assert r.status_code == 200
        assert r.json()["avatar_url"] == TestAvatarUpload.avatar_url_holder.get("url")

    def test_avatar_rejects_non_image(self, user_headers):
        files = {"file": ("bad.txt", b"hello world", "text/plain")}
        r = requests.post(f"{BASE_URL}/api/auth/avatar", files=files, headers=user_headers, timeout=30)
        assert r.status_code == 400


class TestBannedBlocked:
    """Verifies banned user is blocked at get_current_user (403)."""

    def test_banned_user_blocked(self, admin_headers, user_headers):
        # find testuser id
        r = requests.get(f"{BASE_URL}/api/admin/users", headers=admin_headers, params={"q": "testuser"}, timeout=30)
        assert r.status_code == 200
        users = r.json()
        tu = next((u for u in users if u["username"] == "testuser"), None)
        assert tu, "testuser must exist"
        uid = tu["id"]

        # ban
        rb = requests.post(f"{BASE_URL}/api/admin/users/{uid}/ban", json={"value": True},
                           headers=admin_headers, timeout=30)
        assert rb.status_code == 200

        # banned user's existing token should now be 403 on protected endpoint
        rme = requests.get(f"{BASE_URL}/api/auth/me", headers=user_headers, timeout=30)
        assert rme.status_code == 403

        # unban
        ru = requests.post(f"{BASE_URL}/api/admin/users/{uid}/ban", json={"value": False},
                           headers=admin_headers, timeout=30)
        assert ru.status_code == 200

        # token works again
        rme2 = requests.get(f"{BASE_URL}/api/auth/me", headers=user_headers, timeout=30)
        assert rme2.status_code == 200
