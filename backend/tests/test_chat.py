"""Tests for the chat/messaging feature (DMs, groups, attachments, access control, unread)."""
import io
import os
import time
import uuid
import requests
import pytest
from PIL import Image

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL",
    "https://passion-archive-2.preview.emergentagent.com").rstrip("/")
ADMIN = ("admin@kinkvault.com", os.getenv("KV_ADMIN_PASSWORD", "AdminKink2026!"))
TUSER = ("testuser@kinkvault.com", os.getenv("KV_TESTUSER_PASSWORD", "TestUser2026!"))


def _login(email, password):
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": email, "password": password}, timeout=20)
    assert r.status_code == 200, f"login failed for {email}: {r.status_code} {r.text}"
    data = r.json()
    return data["token"], data["user"]


def _register(email, password, username):
    r = requests.post(f"{BASE_URL}/api/auth/register",
                      json={"email": email, "password": password, "username": username}, timeout=20)
    return r


def _hdr(tok):
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="module")
def admin_tok():
    tok, u = _login(*ADMIN)
    return tok, u


@pytest.fixture(scope="module")
def tuser_tok():
    tok, u = _login(*TUSER)
    return tok, u


@pytest.fixture(scope="module")
def third_user():
    """Register a 3rd user we'll use to test non-member access control."""
    suffix = uuid.uuid4().hex[:8]
    email = f"chatouter_{suffix}@kinkvault.com"
    password = os.getenv("KV_CHATOUTER_PASSWORD", "ChatOuter2026!")
    username = f"chatouter_{suffix}"
    r = _register(email, password, username)
    # 200/201 fresh, 400 if already exists (unlikely with uuid)
    assert r.status_code in (200, 201), f"register: {r.status_code} {r.text}"
    tok, u = _login(email, password)
    return tok, u


# ---------- user search ----------
class TestUserSearch:
    def test_search_users_finds_testuser(self, admin_tok):
        tok, _ = admin_tok
        r = requests.get(f"{BASE_URL}/api/search/users", params={"q": "testuser"},
                         headers=_hdr(tok), timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        assert any(u["username"] == "testuser" for u in data)

    def test_search_users_empty_query(self, admin_tok):
        tok, _ = admin_tok
        r = requests.get(f"{BASE_URL}/api/search/users", params={"q": ""},
                         headers=_hdr(tok), timeout=15)
        assert r.status_code == 200
        assert r.json() == []

    def test_search_users_requires_auth(self):
        r = requests.get(f"{BASE_URL}/api/search/users", params={"q": "x"}, timeout=15)
        assert r.status_code in (401, 403)


# ---------- DM create + messaging ----------
class TestDM:
    def test_create_dm(self, admin_tok, tuser_tok):
        atok, au = admin_tok
        _, tu = tuser_tok
        r = requests.post(f"{BASE_URL}/api/conversations",
                          json={"type": "dm", "member_ids": [tu["id"]]},
                          headers=_hdr(atok), timeout=15)
        assert r.status_code == 200, r.text
        c = r.json()
        assert c["type"] == "dm"
        assert c["member_count"] == 2
        pytest.dm_id = c["id"]

    def test_create_dm_idempotent(self, admin_tok, tuser_tok):
        atok, _ = admin_tok
        _, tu = tuser_tok
        r = requests.post(f"{BASE_URL}/api/conversations",
                          json={"type": "dm", "member_ids": [tu["id"]]},
                          headers=_hdr(atok), timeout=15)
        assert r.status_code == 200
        assert r.json()["id"] == pytest.dm_id

    def test_dm_requires_exactly_one_other(self, admin_tok):
        atok, _ = admin_tok
        r = requests.post(f"{BASE_URL}/api/conversations",
                          json={"type": "dm", "member_ids": []},
                          headers=_hdr(atok), timeout=15)
        assert r.status_code == 400

    def test_send_text_message(self, admin_tok):
        atok, _ = admin_tok
        r = requests.post(f"{BASE_URL}/api/conversations/{pytest.dm_id}/messages",
                          json={"text": "Hello from admin TEST_chat"},
                          headers=_hdr(atok), timeout=15)
        assert r.status_code == 200, r.text
        m = r.json()
        assert m["text"] == "Hello from admin TEST_chat"
        assert m["conversation_id"] == pytest.dm_id
        pytest.first_msg_id = m["id"]

    def test_other_user_receives_message(self, tuser_tok):
        ttok, _ = tuser_tok
        r = requests.get(f"{BASE_URL}/api/conversations/{pytest.dm_id}/messages",
                         headers=_hdr(ttok), timeout=15)
        assert r.status_code == 200
        msgs = r.json()
        assert any(m["text"] == "Hello from admin TEST_chat" for m in msgs)

    def test_messages_after_polling(self, admin_tok, tuser_tok):
        ttok, _ = tuser_tok
        atok, _ = admin_tok
        # admin sends another
        r = requests.post(f"{BASE_URL}/api/conversations/{pytest.dm_id}/messages",
                          json={"text": "TEST_after_poll"},
                          headers=_hdr(atok), timeout=15)
        last_at = r.json()["created_at"]
        # tuser polls with after=created_at-epsilon: pass the previous message's created_at
        prev = requests.get(f"{BASE_URL}/api/conversations/{pytest.dm_id}/messages",
                            headers=_hdr(ttok), timeout=15).json()
        # use the second-to-last message's created_at as the cursor
        cursor = prev[-2]["created_at"] if len(prev) >= 2 else "1970-01-01T00:00:00+00:00"
        r2 = requests.get(f"{BASE_URL}/api/conversations/{pytest.dm_id}/messages",
                          params={"after": cursor}, headers=_hdr(ttok), timeout=15)
        assert r2.status_code == 200
        new_msgs = r2.json()
        assert any(m["text"] == "TEST_after_poll" for m in new_msgs)


# ---------- Unread badge ----------
class TestUnread:
    def test_unread_count_increases(self, admin_tok, tuser_tok):
        atok, _ = admin_tok
        ttok, _ = tuser_tok
        # mark all read first (tuser opens)
        requests.post(f"{BASE_URL}/api/conversations/{pytest.dm_id}/read",
                      headers=_hdr(ttok), timeout=15)
        base = requests.get(f"{BASE_URL}/api/conversations-unread/count",
                            headers=_hdr(ttok), timeout=15).json()["unread"]
        # admin sends
        requests.post(f"{BASE_URL}/api/conversations/{pytest.dm_id}/messages",
                      json={"text": "TEST_unread_ping"}, headers=_hdr(atok), timeout=15)
        time.sleep(0.5)
        after = requests.get(f"{BASE_URL}/api/conversations-unread/count",
                             headers=_hdr(ttok), timeout=15).json()["unread"]
        assert after >= base + 1, f"unread did not increase: {base} -> {after}"

    def test_mark_read_clears_unread(self, admin_tok, tuser_tok):
        atok, _ = admin_tok
        ttok, _ = tuser_tok
        # tuser reads
        r = requests.post(f"{BASE_URL}/api/conversations/{pytest.dm_id}/read",
                         headers=_hdr(ttok), timeout=15)
        assert r.status_code == 200
        # confirm at conversation level
        convs = requests.get(f"{BASE_URL}/api/conversations",
                             headers=_hdr(ttok), timeout=15).json()
        this = next((c for c in convs if c["id"] == pytest.dm_id), None)
        assert this is not None
        assert this["unread"] == 0


# ---------- Group ----------
class TestGroup:
    def test_create_group(self, admin_tok, tuser_tok, third_user):
        atok, _ = admin_tok
        _, tu = tuser_tok
        _, ou = third_user
        r = requests.post(f"{BASE_URL}/api/conversations",
                          json={"type": "group", "name": "TEST_group", "member_ids": [tu["id"], ou["id"]]},
                          headers=_hdr(atok), timeout=15)
        assert r.status_code == 200, r.text
        c = r.json()
        assert c["type"] == "group"
        assert c["title"] == "TEST_group"
        assert c["member_count"] == 3
        pytest.group_id = c["id"]

    def test_group_requires_name(self, admin_tok, tuser_tok):
        atok, _ = admin_tok
        _, tu = tuser_tok
        r = requests.post(f"{BASE_URL}/api/conversations",
                          json={"type": "group", "name": "", "member_ids": [tu["id"]]},
                          headers=_hdr(atok), timeout=15)
        assert r.status_code == 400

    def test_group_message_visible_to_all(self, admin_tok, tuser_tok, third_user):
        atok, _ = admin_tok
        ttok, _ = tuser_tok
        otok, _ = third_user
        r = requests.post(f"{BASE_URL}/api/conversations/{pytest.group_id}/messages",
                          json={"text": "TEST_group_hi"}, headers=_hdr(atok), timeout=15)
        assert r.status_code == 200
        for tok in (ttok, otok):
            msgs = requests.get(f"{BASE_URL}/api/conversations/{pytest.group_id}/messages",
                                headers=_hdr(tok), timeout=15).json()
            assert any(m["text"] == "TEST_group_hi" for m in msgs)


# ---------- Attachment ----------
class TestAttachment:
    def test_send_image_attachment(self, admin_tok):
        atok, _ = admin_tok
        buf = io.BytesIO()
        Image.new("RGB", (8, 8), color=(200, 30, 30)).save(buf, "PNG")
        buf.seek(0)
        files = {"file": ("TEST_chat.png", buf, "image/png")}
        r = requests.post(f"{BASE_URL}/api/conversations/{pytest.dm_id}/attachment",
                          files=files, data={"text": "TEST_pic"},
                          headers=_hdr(atok), timeout=30)
        assert r.status_code == 200, r.text
        m = r.json()
        assert m["attachment_url"].startswith("/api/chat-files/")
        assert m["attachment_type"].startswith("image")
        pytest.att_url = m["attachment_url"]

    def test_member_can_fetch_attachment(self, tuser_tok):
        ttok, _ = tuser_tok
        url = f"{BASE_URL}{pytest.att_url}"
        r = requests.get(url, headers=_hdr(ttok), timeout=30)
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("image")

    def test_non_member_cannot_fetch_attachment(self, third_user):
        otok, _ = third_user
        url = f"{BASE_URL}{pytest.att_url}"
        r = requests.get(url, headers=_hdr(otok), timeout=30)
        assert r.status_code in (401, 403)

    def test_unauth_cannot_fetch_attachment(self):
        url = f"{BASE_URL}{pytest.att_url}"
        r = requests.get(url, timeout=30)
        assert r.status_code in (401, 403)

    def test_non_image_attachment_rejected(self, admin_tok):
        atok, _ = admin_tok
        files = {"file": ("TEST.txt", io.BytesIO(b"hello"), "text/plain")}
        r = requests.post(f"{BASE_URL}/api/conversations/{pytest.dm_id}/attachment",
                          files=files, headers=_hdr(atok), timeout=15)
        assert r.status_code == 400


# ---------- Access control ----------
class TestAccessControl:
    def test_non_member_cannot_read_messages(self, third_user):
        otok, _ = third_user
        r = requests.get(f"{BASE_URL}/api/conversations/{pytest.dm_id}/messages",
                         headers=_hdr(otok), timeout=15)
        assert r.status_code == 403

    def test_non_member_cannot_send(self, third_user):
        otok, _ = third_user
        r = requests.post(f"{BASE_URL}/api/conversations/{pytest.dm_id}/messages",
                          json={"text": "intruder"}, headers=_hdr(otok), timeout=15)
        assert r.status_code == 403

    def test_non_member_cannot_view_conversation(self, third_user):
        otok, _ = third_user
        r = requests.get(f"{BASE_URL}/api/conversations/{pytest.dm_id}",
                         headers=_hdr(otok), timeout=15)
        assert r.status_code == 403

    def test_messages_require_auth(self):
        r = requests.get(f"{BASE_URL}/api/conversations/{pytest.dm_id}/messages", timeout=15)
        assert r.status_code in (401, 403)


# ---------- Group member ops ----------
class TestGroupMembers:
    def test_remove_self(self, third_user):
        otok, ou = third_user
        r = requests.delete(f"{BASE_URL}/api/conversations/{pytest.group_id}/members/{ou['id']}",
                            headers=_hdr(otok), timeout=15)
        assert r.status_code == 200
        # now group should have 2
        c = requests.get(f"{BASE_URL}/api/conversations/{pytest.group_id}",
                         headers=_hdr(_login(*ADMIN)[0]), timeout=15).json()
        assert c["member_count"] == 2

    def test_add_member(self, admin_tok, third_user):
        atok, _ = admin_tok
        _, ou = third_user
        r = requests.post(f"{BASE_URL}/api/conversations/{pytest.group_id}/members",
                          json={"user_ids": [ou["id"]]}, headers=_hdr(atok), timeout=15)
        assert r.status_code == 200
        assert r.json()["member_count"] == 3


# ---------- Teardown ----------
@pytest.fixture(scope="module", autouse=True)
def _cleanup_at_end(request):
    yield
    # Best-effort cleanup of conversations created during the run.
    # The current API has no delete-conversation endpoint, so we just leave them;
    # they're all flagged with "TEST_" preview/name and have no PII.
    pass
