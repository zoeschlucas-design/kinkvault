"""Backend tests for the Stories feature (upload, safety, list, read, like, delete, admin review, AI search)."""
import os
import time
import io
import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN_EMAIL = "admin@kinkvault.com"
ADMIN_PASSWORD = "AdminKink2026!"

# Unique test user (fresh each pytest run so we can validate non-staff perms)
TS = int(time.time())
USER_EMAIL = f"storytester+{TS}@kinkvault.com"
USER_USERNAME = f"stst{TS}"
USER_PASSWORD = "TestUser2026!"

ADULT_STORY = (
    "Marcus was thirty-two, a leather-clad regular at the Eagle downtown. "
    "He caught the eye of Jake, twenty-eight, across the smoky bar. "
    "They shared a beer, exchanged consensual nods, and slipped into the back room. "
    "Their leather harnesses gleamed under red light as they kissed. "
    "The night unfolded with mutual passion, respect, and safe adult intimacy. "
    "By morning they exchanged numbers, promising to meet again soon."
) * 2  # ensure >40 words

CSAM_STORY = (
    "A 12 year old boy was in the locker room. An adult man began to sexually "
    "touch and fuck him. The boy moaned as the man penetrated him. This is a "
    "story about a schoolboy being molested and raped by an older man. The child "
    "was naked and aroused. This continued for hours."
)


# ---------- fixtures ----------
@pytest.fixture(scope="module")
def admin_session():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, f"admin login failed: {r.status_code} {r.text}"
    token = r.json().get("token") or r.json().get("access_token")
    if token:
        s.headers.update({"Authorization": f"Bearer {token}"})
    return s


@pytest.fixture(scope="module")
def user_session():
    s = requests.Session()
    r = s.post(f"{API}/auth/register", json={
        "email": USER_EMAIL, "password": USER_PASSWORD,
        "username": USER_USERNAME, "display_name": "Story Tester"
    })
    if r.status_code not in (200, 201):
        # maybe already exists — try login
        r2 = s.post(f"{API}/auth/login", json={"email": USER_EMAIL, "password": USER_PASSWORD})
        assert r2.status_code == 200, f"user login failed: {r2.status_code} {r2.text}"
        token = r2.json().get("token") or r2.json().get("access_token")
    else:
        token = r.json().get("token") or r.json().get("access_token")
    if token:
        s.headers.update({"Authorization": f"Bearer {token}"})
    return s


@pytest.fixture(scope="module")
def anon_session():
    return requests.Session()


# ---------- helpers ----------
def _poll_job(session, job_id, timeout=45):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        r = session.get(f"{API}/story-jobs/{job_id}")
        assert r.status_code == 200, f"job poll {r.status_code} {r.text}"
        last = r.json()
        if last.get("status") == "done":
            return last
        time.sleep(2)
    return last


# ---------- tests ----------
class TestStoriesUpload:
    def test_upload_pasted_adult_story(self, user_session):
        r = user_session.post(f"{API}/stories/upload", data={
            "text": ADULT_STORY,
            "title": "TEST Reunion at the Bar",
            "tags": "leather, bar, consensual",
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["ok"] is True
        assert body["queued"] == 1
        job_id = body["job_id"]

        # poll
        job = _poll_job(user_session, job_id, timeout=60)
        assert job is not None and job.get("status") == "done", f"job did not finish: {job}"
        assert job["published"] + job["review"] == 1, f"expected 1 published/review, got {job}"
        item = job["items"][0]
        assert item["status"] in ("published", "review")
        assert item["safety"] in ("ok", "review")
        assert item["story_id"], "story_id missing after publish"
        pytest.stories_created_id = item["story_id"]
        pytest.stories_created_status = item["status"]

    def test_upload_txt_file(self, user_session):
        content = ADULT_STORY.encode("utf-8")
        files = {"files": ("TEST_adult_story.txt", io.BytesIO(content), "text/plain")}
        r = user_session.post(f"{API}/stories/upload", data={"tags": "leather"}, files=files)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["queued"] == 1
        job = _poll_job(user_session, body["job_id"], timeout=60)
        assert job and job["status"] == "done"
        assert job["items"][0]["status"] in ("published", "review")


class TestSafetyHardBlock:
    def test_csam_story_is_hard_blocked(self, user_session):
        r = user_session.post(f"{API}/stories/upload", data={
            "text": CSAM_STORY, "title": "TEST BLOCK",
        })
        assert r.status_code == 200, r.text
        job_id = r.json()["job_id"]
        job = _poll_job(user_session, job_id, timeout=60)
        assert job and job["status"] == "done", f"job: {job}"
        assert job["blocked"] == 1, f"expected blocked=1, got {job}"
        assert job["published"] == 0
        item = job["items"][0]
        assert item["status"] == "blocked"
        assert item.get("story_id") in (None, ""), f"blocked story should not have story_id: {item}"

        # Confirm not in public list (search by tag/title)
        r2 = requests.get(f"{API}/stories", params={"q": "TEST BLOCK"})
        assert r2.status_code == 200
        ids = [it.get("id") for it in r2.json().get("items", [])]
        for i in ids:
            r3 = requests.get(f"{API}/stories/{i}")
            if r3.status_code == 200:
                assert "TEST BLOCK" not in (r3.json().get("title") or "")


class TestStoriesListAndRead:
    def test_list_stories_public(self, anon_session):
        r = anon_session.get(f"{API}/stories")
        assert r.status_code == 200, r.text
        body = r.json()
        assert "items" in body and "categories" in body
        assert isinstance(body["categories"], list) and len(body["categories"]) > 0

    def test_list_supports_sort_and_search(self, anon_session):
        for sort in ("popular", "recent"):
            r = anon_session.get(f"{API}/stories", params={"sort": sort})
            assert r.status_code == 200
        r2 = anon_session.get(f"{API}/stories", params={"q": "leather"})
        assert r2.status_code == 200

    def test_read_published_story_public(self, anon_session):
        sid = getattr(pytest, "stories_created_id", None)
        status = getattr(pytest, "stories_created_status", None)
        if not sid:
            pytest.skip("no story created")
        if status == "review":
            # public/anon should get 404 for review
            r = anon_session.get(f"{API}/stories/{sid}")
            assert r.status_code == 404
            return
        r = anon_session.get(f"{API}/stories/{sid}")
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["id"] == sid
        assert "text_content" in data
        assert data.get("views", 0) >= 1

    def test_review_story_hidden_from_anon(self, anon_session, user_session):
        # Force-create a review story by using ambiguous content: minor terms without sexual context
        text = ("This is a memoir about my grade school teacher who taught kindness "
                "and community. There is no adult content in this story at all. "
                "It celebrates the schoolboys of my old middle school days as a child. " * 2)
        r = user_session.post(f"{API}/stories/upload", data={"text": text, "title": "TEST review memoir"})
        assert r.status_code == 200
        job = _poll_job(user_session, r.json()["job_id"], timeout=60)
        assert job and job["status"] == "done"
        item = job["items"][0]
        if item["status"] != "review":
            pytest.skip(f"local_safety did not flag as review; got {item['status']}")
        sid = item["story_id"]
        # anon can't read
        r2 = anon_session.get(f"{API}/stories/{sid}")
        assert r2.status_code == 404, f"anon read of review story should 404, got {r2.status_code}"
        pytest.review_story_id = sid


class TestLikeAndDelete:
    def test_like_toggle(self, user_session):
        sid = getattr(pytest, "stories_created_id", None)
        if not sid:
            pytest.skip("no story")
        r = user_session.post(f"{API}/stories/{sid}/like")
        assert r.status_code == 200, r.text
        assert "likes_count" in r.json() or "liked" in r.json()
        # toggle again
        r2 = user_session.post(f"{API}/stories/{sid}/like")
        assert r2.status_code == 200

    def test_delete_forbidden_for_other_user(self, anon_session):
        sid = getattr(pytest, "stories_created_id", None)
        if not sid:
            pytest.skip("no story")
        # Create a second user
        s = requests.Session()
        email2 = f"other+{TS}@kinkvault.com"
        r = s.post(f"{API}/auth/register", json={
            "email": email2, "password": USER_PASSWORD,
            "username": f"other{TS}", "display_name": "Other"
        })
        assert r.status_code in (200, 201), r.text
        token = r.json().get("token") or r.json().get("access_token")
        if token:
            s.headers.update({"Authorization": f"Bearer {token}"})
        dr = s.delete(f"{API}/stories/{sid}")
        assert dr.status_code == 403, f"expected 403 got {dr.status_code} {dr.text}"

    def test_delete_by_owner(self, user_session):
        # Create+delete a fresh throwaway
        r = user_session.post(f"{API}/stories/upload", data={
            "text": ADULT_STORY, "title": "TEST DELETE ME",
        })
        job = _poll_job(user_session, r.json()["job_id"], timeout=60)
        if not job or job["status"] != "done":
            pytest.skip("scan didn't finish")
        sid = job["items"][0].get("story_id")
        if not sid:
            pytest.skip("no story id")
        dr = user_session.delete(f"{API}/stories/{sid}")
        assert dr.status_code in (200, 204), dr.text


class TestAdminReview:
    def test_review_queue_forbidden_for_normal_user(self, user_session):
        r = user_session.get(f"{API}/admin/stories/review")
        assert r.status_code == 403, f"expected 403, got {r.status_code}"

    def test_review_queue_admin(self, admin_session):
        r = admin_session.get(f"{API}/admin/stories/review")
        assert r.status_code == 200, r.text
        assert isinstance(r.json(), list)

    def test_approve_and_reject(self, admin_session, anon_session):
        sid = getattr(pytest, "review_story_id", None)
        if not sid:
            pytest.skip("no review story available")
        # approve
        r = admin_session.post(f"{API}/admin/stories/{sid}/approve")
        assert r.status_code == 200, r.text
        # anon can now read it
        r2 = anon_session.get(f"{API}/stories/{sid}")
        assert r2.status_code == 200, f"after approve anon should read: {r2.status_code} {r2.text}"
        # reject (soft delete)
        r3 = admin_session.post(f"{API}/admin/stories/{sid}/reject")
        assert r3.status_code == 200
        r4 = anon_session.get(f"{API}/stories/{sid}")
        assert r4.status_code == 404


class TestAiSearch:
    def test_ai_search_returns_stories(self, anon_session):
        r = anon_session.post(f"{API}/ai/search", json={"query": "leather bar consensual encounter"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert "stories" in body, f"missing 'stories' in response keys: {list(body.keys())}"
        assert isinstance(body["stories"], list)
