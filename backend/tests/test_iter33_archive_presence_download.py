# Iteration 33: downloads, presence/activity status, read receipts, connections, archive
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "admin@kinkvault.com", "password": "AdminKink2026!"}
T2 = {"email": "tester2@kinkvault.com", "password": "TestUser2026!"}


def login(creds):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json=creds)
    if r.status_code != 200:
        pytest.skip(f"login failed {creds['email']}: {r.status_code}")
    s.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    s.me = r.json()["user"]
    return s


@pytest.fixture(scope="module")
def admin():
    return login(ADMIN)


@pytest.fixture(scope="module")
def t2():
    return login(T2)


@pytest.fixture(scope="module")
def media_id():
    r = requests.get(f"{BASE_URL}/api/archive/items?user=admin&limit=5")
    assert r.status_code == 200 and r.json()
    return r.json()[0]["id"]


# ---- Downloads ----
class TestDownloads:
    def test_anon_download_401(self, media_id):
        r = requests.get(f"{BASE_URL}/api/media/{media_id}/download")
        assert r.status_code == 401

    def test_download_presigned(self, t2, media_id):
        r = t2.get(f"{BASE_URL}/api/media/{media_id}/download")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["url"].startswith("http")
        assert "response-content-disposition=attachment" in d["url"].lower()
        assert d["filename"]
        h = requests.get(d["url"], stream=True, timeout=30)
        assert h.status_code == 200
        assert "attachment" in h.headers.get("content-disposition", "")
        h.close()

    def test_serialize_allow_download(self, media_id):
        r = requests.get(f"{BASE_URL}/api/media/{media_id}")
        assert r.status_code == 200
        assert r.json().get("allow_download") is True

    def test_toggle_off_blocks_nonowner(self, admin, t2, media_id):
        try:
            r = t2.put(f"{BASE_URL}/api/media/{media_id}/downloads", json={"value": False})
            assert r.status_code == 403
            r = admin.put(f"{BASE_URL}/api/media/{media_id}/downloads", json={"value": False})
            assert r.status_code == 200 and r.json()["allow_download"] is False
            assert requests.get(f"{BASE_URL}/api/media/{media_id}").json()["allow_download"] is False
            r = t2.get(f"{BASE_URL}/api/media/{media_id}/download")
            assert r.status_code == 403
            r = admin.get(f"{BASE_URL}/api/media/{media_id}/download")
            assert r.status_code == 200
        finally:
            admin.put(f"{BASE_URL}/api/media/{media_id}/downloads", json={"value": True})
        assert requests.get(f"{BASE_URL}/api/media/{media_id}").json()["allow_download"] is True

    def test_download_invalid_id(self, t2):
        assert t2.get(f"{BASE_URL}/api/media/badid/download").status_code == 404


# ---- Presence ----
class TestPresence:
    def test_presence_online(self, admin):
        admin.get(f"{BASE_URL}/api/auth/me")
        r = requests.get(f"{BASE_URL}/api/presence?u=admin")
        assert r.status_code == 200
        d = r.json()["admin"]
        assert d is not None and "online" in d and "last_active" in d

    def test_presence_empty(self):
        assert requests.get(f"{BASE_URL}/api/presence").json() == {}

    def test_hide_activity(self, t2):
        name = t2.me["username"]
        try:
            r = t2.put(f"{BASE_URL}/api/me/activity-status", json={"value": False})
            assert r.status_code == 200 and r.json()["show_activity"] is False
            assert requests.get(f"{BASE_URL}/api/presence?u={name}").json()[name] is None
            me = t2.get(f"{BASE_URL}/api/auth/me").json()
            print("me.show_activity:", me.get("show_activity"))
        finally:
            t2.put(f"{BASE_URL}/api/me/activity-status", json={"value": True})
        assert requests.get(f"{BASE_URL}/api/presence?u={name}").json()[name] is not None

    def test_activity_anon_401(self):
        assert requests.put(f"{BASE_URL}/api/me/activity-status", json={"value": False}).status_code == 401


# ---- Read receipts ----
class TestReads:
    def test_reads_flow(self, admin, t2):
        r = admin.post(f"{BASE_URL}/api/conversations", json={"type": "dm", "member_ids": [t2.me["id"]]})
        assert r.status_code == 200, r.text
        cid = r.json()["id"]
        assert admin.post(f"{BASE_URL}/api/conversations/{cid}/messages", json={"text": "TEST_ read receipt"}).status_code == 200
        assert t2.post(f"{BASE_URL}/api/conversations/{cid}/read").status_code == 200
        rows = admin.get(f"{BASE_URL}/api/conversations/{cid}/reads").json()
        assert any(x["user_id"] == t2.me["id"] and x["last_read_at"] for x in rows)
        assert all(x["user_id"] != admin.me["id"] for x in rows)

    def test_reads_anon(self):
        assert requests.get(f"{BASE_URL}/api/conversations/abc/reads").status_code == 401


# ---- Connections ----
class TestConnections:
    def test_followers_following(self, admin, t2):
        aid = admin.me["id"]
        before = [u["username"] for u in requests.get(f"{BASE_URL}/api/users/{aid}/connections?kind=followers").json()]
        was = t2.me["username"] in before
        if not was:
            assert t2.post(f"{BASE_URL}/api/users/{aid}/follow").json()["following"] is True
        try:
            fl = requests.get(f"{BASE_URL}/api/users/{aid}/connections?kind=followers").json()
            assert any(u["username"] == t2.me["username"] for u in fl)
            assert {"id", "username", "display_name", "avatar_url", "verified"} <= set(fl[0].keys())
            fw = requests.get(f"{BASE_URL}/api/users/{t2.me['id']}/connections?kind=following").json()
            assert any(u["username"] == "admin" for u in fw)
        finally:
            if not was:
                t2.post(f"{BASE_URL}/api/users/{aid}/follow")


# ---- Archive ----
class TestArchive:
    def test_months(self):
        r = requests.get(f"{BASE_URL}/api/archive/months")
        assert r.status_code == 200
        d = r.json()
        assert d and all({"year", "month", "count"} <= set(x) for x in d)
        assert d == sorted(d, key=lambda x: (x["year"], x["month"]), reverse=True)

    def test_months_user(self):
        d = requests.get(f"{BASE_URL}/api/archive/months?user=admin").json()
        assert sum(x["count"] for x in d) >= 1
        assert requests.get(f"{BASE_URL}/api/archive/months?user=nouser_zzz").json() == []

    def test_items_filters(self):
        months = requests.get(f"{BASE_URL}/api/archive/months").json()
        m = months[0]
        items = requests.get(f"{BASE_URL}/api/archive/items?year={m['year']}&month={m['month']}").json()
        assert len(items) == m["count"]
        pref = f"{m['year']:04d}-{m['month']:02d}"
        assert all(i["created_at"].startswith(pref) for i in items)
        yr = requests.get(f"{BASE_URL}/api/archive/items?year={m['year']}").json()
        assert all(i["created_at"].startswith(str(m["year"])) for i in yr)

    def test_items_sort_and_paging(self):
        desc = requests.get(f"{BASE_URL}/api/archive/items?sort=desc").json()
        asc = requests.get(f"{BASE_URL}/api/archive/items?sort=asc").json()
        assert [i["id"] for i in desc] == [i["id"] for i in reversed(asc)]
        p2 = requests.get(f"{BASE_URL}/api/archive/items?skip=1&limit=1").json()
        assert len(p2) <= 1 and (not p2 or p2[0]["id"] == desc[1]["id"])

    def test_items_search(self):
        items = requests.get(f"{BASE_URL}/api/archive/items").json()
        word = items[0]["title"].split()[0]
        res = requests.get(f"{BASE_URL}/api/archive/items?q={word}").json()
        assert any(i["id"] == items[0]["id"] for i in res)
        assert requests.get(f"{BASE_URL}/api/archive/items?q=zzqqxx_nothing").json() == []
