# Iteration 35: bookmarks (save), web push endpoints, presence multi-user, archive per-user/paging extras
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "admin@kinkvault.com", "password": "AdminKink2026!"}
T2 = {"email": "tester2@kinkvault.com", "password": "TestUser2026!"}
CR = {"email": "creator@kinkvault.com", "password": "Creator2026!"}


def login(creds):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json=creds)
    if r.status_code != 200:
        pytest.skip(f"login failed {creds['email']}")
    s.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    s.me = r.json()["user"]
    return s


@pytest.fixture(scope="module")
def t2():
    return login(T2)


@pytest.fixture(scope="module")
def cr():
    return login(CR)


@pytest.fixture(scope="module")
def media_id():
    r = requests.get(f"{BASE_URL}/api/archive/items?limit=5")
    assert r.status_code == 200 and r.json()
    return r.json()[0]["id"]


# ---- Save / bookmarks ----
class TestSave:
    def test_save_toggle_and_list(self, t2, media_id):
        was = any(m["id"] == media_id for m in t2.get(f"{BASE_URL}/api/saved").json())
        r1 = t2.post(f"{BASE_URL}/api/media/{media_id}/save")
        assert r1.status_code == 200 and r1.json()["saved"] is (not was)
        lst = t2.get(f"{BASE_URL}/api/saved").json()
        assert any(m["id"] == media_id for m in lst) is (not was)
        # per-user saved flag on media detail
        d = t2.get(f"{BASE_URL}/api/media/{media_id}").json()
        assert d.get("saved") is (not was)
        r2 = t2.post(f"{BASE_URL}/api/media/{media_id}/save")
        assert r2.json()["saved"] is was
        assert any(m["id"] == media_id for m in t2.get(f"{BASE_URL}/api/saved").json()) is was

    def test_saved_flag_on_archive_items(self, t2, media_id):
        was = any(m["id"] == media_id for m in t2.get(f"{BASE_URL}/api/saved").json())
        t2.post(f"{BASE_URL}/api/media/{media_id}/save")
        try:
            items = t2.get(f"{BASE_URL}/api/archive/items").json()
            it = next(i for i in items if i["id"] == media_id)
            assert it.get("saved") is (not was), f"archive item saved flag={it.get('saved')}"
        finally:
            t2.post(f"{BASE_URL}/api/media/{media_id}/save")

    def test_save_anon_401(self, media_id):
        assert requests.post(f"{BASE_URL}/api/media/{media_id}/save").status_code == 401
        assert requests.get(f"{BASE_URL}/api/saved").status_code == 401

    def test_save_invalid_404(self, t2):
        assert t2.post(f"{BASE_URL}/api/media/badid/save").status_code == 404


# ---- Push ----
class TestPush:
    def test_public_key(self):
        r = requests.get(f"{BASE_URL}/api/push/public-key")
        assert r.status_code == 200 and len(r.json()["key"]) > 60

    def test_subscribe_invalid(self, t2):
        r = t2.put(f"{BASE_URL}/api/push/subscriptions", json={"endpoint": "http://evil", "keys": {"p256dh": "a", "auth": "b"}})
        assert r.status_code == 400
        r = t2.put(f"{BASE_URL}/api/push/subscriptions", json={"endpoint": "https://x.example/abc", "keys": {}})
        assert r.status_code == 400
        assert t2.put(f"{BASE_URL}/api/push/subscriptions", json={"endpoint": "https://x"}).status_code == 422

    def test_subscribe_anon_401(self):
        r = requests.put(f"{BASE_URL}/api/push/subscriptions", json={"endpoint": "https://x.example/a", "keys": {"p256dh": "a", "auth": "b"}})
        assert r.status_code == 401
        assert requests.post(f"{BASE_URL}/api/push/test").status_code == 401

    def test_subscribe_test_unsubscribe(self, t2):
        ep = "https://fcm.googleapis.com/fcm/send/TEST_iter35_fake_endpoint"
        base = t2.post(f"{BASE_URL}/api/push/test").json()["devices"]
        r = t2.put(f"{BASE_URL}/api/push/subscriptions", json={"endpoint": ep, "keys": {"p256dh": "TESTkey", "auth": "TESTauth"}})
        assert r.status_code == 200
        try:
            r = t2.post(f"{BASE_URL}/api/push/test")
            assert r.status_code == 200 and r.json()["devices"] == base + 1
        finally:
            u = t2.post(f"{BASE_URL}/api/push/unsubscribe", json={"endpoint": ep, "keys": {}})
            assert u.status_code == 200
        assert t2.post(f"{BASE_URL}/api/push/test").json()["devices"] <= base


# ---- Presence multi / connections kinds / archive user ----
class TestMisc:
    def test_presence_multi(self, cr):
        cr.get(f"{BASE_URL}/api/auth/me")
        d = requests.get(f"{BASE_URL}/api/presence?u=admin,creatorx").json()
        assert set(d.keys()) == {"admin", "creatorx"}
        print("presence:", d)

    def test_creator_activity_toggle(self, cr):
        try:
            assert cr.put(f"{BASE_URL}/api/me/activity-status", json={"value": False}).status_code == 200
            assert requests.get(f"{BASE_URL}/api/presence?u=creatorx").json()["creatorx"] is None
        finally:
            cr.put(f"{BASE_URL}/api/me/activity-status", json={"value": True})
        assert requests.get(f"{BASE_URL}/api/presence?u=creatorx").json()["creatorx"] is not None

    def test_connections_following_kind(self, t2):
        r = requests.get(f"{BASE_URL}/api/users/{t2.me['id']}/connections?kind=following")
        assert r.status_code == 200 and isinstance(r.json(), list)

    def test_archive_items_user_scoped(self):
        items = requests.get(f"{BASE_URL}/api/archive/items?user=admin").json()
        assert all(i["author_username"] == "admin" for i in items)
        assert requests.get(f"{BASE_URL}/api/archive/items?user=nouser_zzz").json() == []

    def test_archive_limit_cap(self):
        r = requests.get(f"{BASE_URL}/api/archive/items?limit=1000&skip=-5")
        assert r.status_code == 200 and len(r.json()) <= 100
