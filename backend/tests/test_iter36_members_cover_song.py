# Iteration 36: members directory, follow toggle, cover photo, profile song, profile fields
import io
import os
import pytest
import requests
from PIL import Image

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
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


def _png():
    b = io.BytesIO()
    Image.new("RGB", (64, 32), (200, 20, 20)).save(b, "PNG")
    return b.getvalue()


# ---- Members directory ----
class TestMembers:
    @pytest.mark.parametrize("sort", ["active", "popular", "newest"])
    def test_sorts(self, sort):
        r = requests.get(f"{BASE_URL}/api/members?sort={sort}")
        assert r.status_code == 200
        d = r.json()
        assert isinstance(d["items"], list) and "has_more" in d
        assert len(d["items"]) >= 3
        for k in ("id", "username", "followers", "posts", "is_following", "online"):
            assert k in d["items"][0]
        if sort == "popular":
            f = [i["followers"] for i in d["items"]]
            assert f == sorted(f, reverse=True)
        if sort == "newest":
            j = [i["joined"] or "" for i in d["items"]]
            assert j == sorted(j, reverse=True)

    def test_search(self):
        d = requests.get(f"{BASE_URL}/api/members?q=creator").json()
        assert any(i["username"] == "creatorx" for i in d["items"])
        assert all("creator" in (i["username"] + i["display_name"]).lower() for i in d["items"])
        assert requests.get(f"{BASE_URL}/api/members?q=zzznomatch999").json()["items"] == []

    def test_pagination(self):
        a = requests.get(f"{BASE_URL}/api/members?sort=newest&limit=2&skip=0").json()
        b = requests.get(f"{BASE_URL}/api/members?sort=newest&limit=2&skip=2").json()
        assert len(a["items"]) == 2 and a["has_more"] is True
        assert not {i["id"] for i in a["items"]} & {i["id"] for i in b["items"]}

    def test_follow_toggle_flag(self, t2, cr):
        cid = cr.me["id"]
        def flag():
            items = t2.get(f"{BASE_URL}/api/members?q=creatorx").json()["items"]
            return next(i for i in items if i["username"] == "creatorx")["is_following"]
        before = flag()
        r = t2.post(f"{BASE_URL}/api/users/{cid}/follow")
        assert r.status_code == 200
        try:
            assert flag() is (not before)
        finally:
            r2 = t2.post(f"{BASE_URL}/api/users/{cid}/follow")
            assert r2.status_code == 200
        assert flag() is before

    def test_is_me(self, t2):
        items = t2.get(f"{BASE_URL}/api/members?q=tester2").json()["items"]
        assert next(i for i in items if i["username"] == "tester2")["is_me"] is True


# ---- Cover photo ----
class TestCover:
    def test_cover_anon_401(self):
        r = requests.post(f"{BASE_URL}/api/auth/cover", files={"file": ("c.png", _png(), "image/png")})
        assert r.status_code == 401

    def test_cover_non_image_400(self, t2):
        r = t2.post(f"{BASE_URL}/api/auth/cover", files={"file": ("c.txt", b"hello", "text/plain")})
        assert r.status_code == 400

    def test_cover_upload_and_remove(self, t2):
        orig = requests.get(f"{BASE_URL}/api/users/tester2").json().get("cover_url")
        r = t2.post(f"{BASE_URL}/api/auth/cover", files={"file": ("c.png", _png(), "image/png")})
        assert r.status_code == 200, r.text
        url = r.json()["cover_url"]
        try:
            assert url and r.json()["user"]["cover_url"] == url
            p = requests.get(f"{BASE_URL}/api/users/tester2").json()
            assert p["cover_url"] == url
            img = requests.get(url if url.startswith("http") else BASE_URL + url)
            assert img.status_code == 200
        finally:
            d = t2.delete(f"{BASE_URL}/api/auth/cover")
            assert d.status_code == 200
        assert not requests.get(f"{BASE_URL}/api/users/tester2").json().get("cover_url")
        assert orig is None  # tester2 had no cover before


# ---- Profile song ----
class TestSong:
    @pytest.mark.parametrize("url,provider,sid", [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube", "dQw4w9WgXcQ"),
        ("https://youtu.be/dQw4w9WgXcQ", "youtube", "dQw4w9WgXcQ"),
        ("https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT", "spotify", "track/4cOdK2wGLETKBW3PvgPWqT"),
        ("https://soundcloud.com/artist/track-name", "soundcloud", None),
    ])
    def test_valid_links(self, t2, url, provider, sid):
        r = t2.put(f"{BASE_URL}/api/auth/profile-song", json={"url": url, "title": "TEST_song"})
        try:
            assert r.status_code == 200, r.text
            s = r.json()["profile_song"]
            assert s["provider"] == provider and s["id"] == sid and s["title"] == "TEST_song"
            p = requests.get(f"{BASE_URL}/api/users/tester2").json()
            assert p["profile_song"]["provider"] == provider
        finally:
            t2.delete(f"{BASE_URL}/api/auth/profile-song")

    @pytest.mark.parametrize("url", [
        "https://example.com/song",
        "not a url",
        "https://open.spotify.com/user/x",
        "https://evilyoutube.com/watch?v=dQw4w9WgXcQ",
    ])
    def test_invalid_400(self, t2, url):
        assert t2.put(f"{BASE_URL}/api/auth/profile-song", json={"url": url}).status_code == 400

    def test_remove(self, t2):
        t2.put(f"{BASE_URL}/api/auth/profile-song", json={"url": "https://youtu.be/dQw4w9WgXcQ"})
        assert t2.delete(f"{BASE_URL}/api/auth/profile-song").status_code == 200
        assert not requests.get(f"{BASE_URL}/api/users/tester2").json().get("profile_song")

    def test_song_anon_401(self):
        assert requests.put(f"{BASE_URL}/api/auth/profile-song", json={"url": "https://youtu.be/dQw4w9WgXcQ"}).status_code == 401
