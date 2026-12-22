"""Isolated HTTP integration checks. Run after python cloudflare_build.py --prepare-mongo-only."""
import asyncio
from datetime import datetime, timedelta, timezone
import logging
import os
from pathlib import Path
import sys
from unittest.mock import patch, AsyncMock
import httpx
from mongomock_motor import AsyncMongoMockClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/".cloud-native"/"backend"))
mongo = AsyncMongoMockClient()
env = {"MONGO_URL": "mongodb://localhost", "DB_NAME": "testonly", "JWT_SECRET": "x" * 40,
       "SESSION_SECRET": "y" * 40}
with patch.dict(os.environ, env), patch("motor.motor_asyncio.AsyncIOMotorClient", return_value=mongo), patch("dotenv.load_dotenv"):
    import server as s
import mobile

logging.disable(logging.INFO)


async def run():
    db = mongo.testonly
    assert s.db.name == db.name
    s.push.push_to_users = AsyncMock()
    password = "local-test-only"
    password_hash = s.hash_password(password)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=s.app), base_url="https://test.invalid/api/") as c:
        async def request(path, token="", body=None, status=200, method=None, content=None):
            c.cookies.clear()
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            async with asyncio.timeout(6):
                result = await c.request(method or ("POST" if body is not None or content else "GET"), path,
                                     json=body, content=content, headers=headers)
            assert result.status_code == status, (path, result.status_code, result.text[:200])
            return result.json()

        async def account(name, role="user"):
            email = name+"@example.org"
            uid = (await db.users.insert_one(dict(email=email, username=name, password_hash=password_hash,
                                                   role=role))).inserted_id
            login = await request("auth/login", body={"email": email, "password": password})
            return str(uid), login["token"]

        a, alice = await account("alice")
        b, bob = await account("bob")
        root, admin = await account("owner", "admin")
        art = "mobile/profile-images/"+a
        await request(art, status=401)
        await db.users.update_one({"username":"alice"}, {"$set": {
            "avatar_url": "/api/files/demo/a.jpg", "cover_url": "/api/files/demo/b.jpg"}})
        for key in ("a", "b"):
            await db.avatars.insert_one(dict(user_id=a, storage_path="demo/"+key+".jpg"))
        assert await request(art, bob) == {"pending": True}
        with patch.object(mobile.mobile_scan, "scan", side_effect=lambda api, d:
                          "clear" if d["storage_path"].endswith("a.jpg") else "explicit"):
            for _ in range(2):
                assert await mobile.mobile_scan.process(s, False)
        assert await request(art, bob) == {"avatar": {"ios_state":"approved", "path":"/api/files/demo/a.jpg"}}
        print("PASS profile image queue and filtering")
        await request("mobile/me", status=401)
        await request("mobile/admin/users", alice, status=403)
        assert (await request("mobile/me", alice))["id"] == a
        legacy = s.jwt.encode({"sub": a, "email": "alice@example.org", "type": "access",
            "exp": datetime.now(timezone.utc) + timedelta(days=1)}, s.JWT_SECRET, algorithm=s.JWT_ALGORITHM)
        await request("mobile/me", legacy)
        await request("auth/logout", legacy, {})
        await request("mobile/me", legacy, status=401)
        from unittest.mock import MagicMock
        import apns
        with patch.object(apns, "configured", return_value=True), patch.object(apns, "authorization", return_value="test"):
            await request("mobile/action/push", alice, {"value": True, "text": "a"*64})
            with patch.object(apns.httpx, "AsyncClient") as client:
                send = client.return_value.__aenter__.return_value.post
                send.return_value = MagicMock(status_code=200)
                await apns.send(db, [a])
                assert send.await_args.kwargs["json"]["aps"]["alert"]["body"] == "New activity"
            await request("mobile/action/push", alice, {"value":False})
        print("PASS previous session migration and revocation, discreet APNs payload")
        await request("mobile/admin/users", alice, status=403)
        await request("mobile/admin/delete", admin, {"target": root, "confirm": "owner", "password": password}, 403)
        settings = dict(approve_messages=True, approve_followers=True, incognito=True, discreet=True, show_activity=True)
        await request("mobile/me", bob, settings, method="PUT")
        assert not (await request("mobile/me", bob))["show_activity"]
        assert (await request("users/"+b+"/follow", alice, {}))["pending"]
        assert (await request("conversations", alice, {"member_ids": [b]}))["pending"]
        assert not await request("mobile/list/inbox", bob)
        pending = await request("mobile/list/requests", bob)
        assert len(pending) == 2
        for item in pending:
            cmd = dict(target=item["id"], value=True)
            await request("mobile/action/respond", alice, cmd, 404)
            await request("mobile/action/respond", bob, cmd)
        assert len(await request("mobile/list/followers", bob)) == 1
        conv = (await request("mobile/list/inbox", alice))[0]["id"]
        await request(f"conversations/{conv}/messages", alice, {"text": "test"})
        assert (await request("mobile/list/messages?target="+conv, bob))[0]["detail"] == "test"
        channel = f"conversations/{conv}/"
        await request(channel+"typing", admin, {"active":True}, status=403)
        await request(channel+"typing", alice, {"active":True})
        seen = (await request(channel+"reads", bob))[0]
        assert seen["typing"] and seen["title"]=="alice"
        await request(channel+"typing", alice, {"active":False})
        assert not (await request(channel+"reads",bob))[0]["typing"]
        await request(channel+"read",bob,{})
        assert not await request(channel+"reads",alice)  # incognito
        assert (await request(channel+"reads",bob))[0]["last_read_at"]
        async def upload(name, data, status=200):
            with patch.object(s, "put_object_stream", side_effect=lambda path,*args:{"path":path}):
                result = await c.post(channel+"attachment", files={"file":(name,data)}, headers={"Authorization":"Bearer "+alice})
            assert result.status_code==status, result.text[:100]
            return result.json()
        await upload("bad.jpg",b"<script>",400)
        sent = await upload("note.txt",b"test")
        file_path = "mobile/attachment/"+sent["id"]
        await request(file_path,admin,status=403)
        with patch.object(s,"serve_cached_file",AsyncMock(return_value=s.Response(content=b"{}"))):
            await request(file_path,bob)
        sent = await upload("clip.mp4",b"\0\0\0\x18ftypisom")
        clip = "mobile/attachment/"+sent["id"]
        await request(clip,bob,status=404)
        with patch.object(mobile.mobile_scan,"scan",return_value="clear"):
            assert await mobile.mobile_scan.process(s, True)
        with patch.object(s,"serve_cached_file",AsyncMock(return_value=s.Response(content=b"{}"))):
            await request(clip,bob)
        assert (await request("mobile/list/messages?target="+conv,bob))[-1]["attachment_state"]=="approved"
        print("PASS typing, reads, file validation, on-demand chat screening and membership")
        await request("users/"+a+"/block", bob, {})
        await request(clip,bob,status=403)
        assert not await request(art, bob)
        assert not await request("mobile/list/inbox", alice)
        await request("mobile/list/messages?target="+conv, alice, status=403)
        await request("users/"+a+"/block", bob, {})
        print("PASS sessions, privacy, permissions, DM and follower requests, blocking")
        doc = dict(author_id=a, author_username="alice", title="Sample", media_type="image",
                   storage_path="test/1.jpg", is_deleted=False, created_at=mobile.now())
        ident = (await db.media.insert_one(doc)).inserted_id
        key = str(ident)
        path = "mobile/library?mode=explore"
        card = (await request(path, bob))[0]
        assert card["ios_state"] == "pending" and card["detail"] == "alice"
        assert "path" not in card and "Sample" not in str(card)
        import mobile_scan
        visual = "mobile/visual/"+key
        await request(visual, status=401)
        await request(visual, bob, status=404)
        assert (await request("mobile/screen", bob, {"ids":[key]}))[key] == "pending"
        scan_key = mobile_scan.revision(doc)
        await request("mobile/admin/scans", bob, status=403)
        await db.mobile_scans.update_one({"_id":scan_key}, {"$set":{"state":"clear"}})
        assert (await request(path, bob))[0]["path"] == "/api/files/test/1.jpg"
        assert (await request("mobile/screen", bob, {"ids":[key]}))[key] == "approved"
        await request(visual+"?index=0", bob, status=404)
        with patch.object(s, "serve_cached_file", AsyncMock(return_value=s.Response(content=b'{}'))) as served:
            await request(visual, bob)
            assert served.await_args.args[0] == "test/1.jpg"
            await request("mobile/visual/"+a+"?slot=avatar", bob)
            assert served.await_args.args[0] == "demo/a.jpg"
            await request("mobile/visual/"+a+"?slot=cover", bob, status=404)
        await db.mobile_scans.update_one({"_id":scan_key}, {"$set":{"state":"explicit"}})
        await request(visual, bob, status=404)
        assert (await request("mobile/screen", bob, {"ids":[key]}))[key] == "restricted"
        print("PASS web client image gate, session, invalid index and revoked approval")
        detected = (await request(path, bob))[0]
        assert detected["ios_state"] == "restricted" and "path" not in detected and "explicit" not in detected
        assert (await request("mobile/admin/media?q="+key, admin))[0]["explicit"]
        assert "explicit" not in s.serialize_media(doc)
        await db.mobile_scans.delete_one({"_id":scan_key})
        review = dict(target=key, text=mobile.digest(doc), confirm="media", value=True)
        await request("mobile/admin/review", admin, {**review, "value": False})
        restricted = (await request(path, bob))[0]
        assert restricted["ios_state"] == "restricted" and "path" not in restricted
        await request("mobile/admin/review", admin, review)
        assert (await request(path, bob))[0]["ios_state"] == "approved"
        assert len(await request("mobile/library?mode=home", bob)) == 1
        await db.users.update_one({"username": "alice"}, {"$set": {"privacy.discoverable": False}})
        s.member_privacy.invalidate()
        assert not await request(path, bob)
        assert not await request("mobile/library?mode=home", bob)
        await db.users.update_one({"username": "alice"}, {"$set": {"privacy.discoverable": True}})
        s.member_privacy.invalidate()
        assert len(await request("mobile/library?mode=archive&year="+doc["created_at"][:4], bob)) == 1
        assert not await request("mobile/library?mode=archive&year=1970", bob)
        with patch.object(s, "public_ksi_search", new=AsyncMock(return_value={"items": [{"id": key}]})):
            assert (await request("mobile/library?mode=ai&q=sample", bob))[0]["id"] == key
        await db.media.update_one({"_id":ident}, {"$set": {"tags": ["blue"]}})
        assert (await request(path, bob))[0]["path"] == "/api/files/test/1.jpg"
        assert (await request("mobile/screen", bob, {"ids":[key]}))[key] == "approved"
        for _ in range(2):
            await request("mobile/action/favourite", bob, {"target": key})
        assert len(await request("mobile/library?mode=saved", bob)) == 1
        assert (await request("mobile/list/smart", bob))[0]["title"] == "blue"
        await request("media/"+key+"/like", bob, {})
        await request("media/"+key+"/comments", bob, {"text": "Hello"})
        assert (await request("mobile/list/comments?target="+key, alice))[0]["detail"] == "Hello"
        story = dict(author_id=b, title="Short story", status="published", text_content="Story body")
        story["ios_revision"] = mobile.digest(story)
        await db.stories.insert_one(story)
        assert (await request("mobile/library?mode=stories&kind=story", alice))[0]["body"] == "Story body"
        await request("mobile/admin/warn", admin, {"target": b, "text":"Test warning"})
        assert (await request("mobile/list/notifications", bob))[0]["detail"] == "Test warning"
        print("PASS feed, story reader, archive, smart tags, AI projection, comments and warnings")
        await request("mobile/action/collect", bob, {"target": key, "text": "mine", "value": True})
        assert len(await request("mobile/library?mode=collection&tag=mine", bob)) == 1
        assert not await request("mobile/list/collections", alice)
        await db.media.update_one({"_id": ident}, {"$set": {"storage_path": "changed.jpg"}})
        assert "path" not in (await request(path, bob))[0]
        await request("mobile/admin/review", admin, review, 409)
        await request("mobile/admin/hide", admin, review)
        assert not await request(path, bob)
        print("PASS review, revocation on change, bookmarks, private collections, takedown")
        await request("mobile/action/search", bob, {"text": "test", "value": True})
        await db.media.insert_one(dict(author_id=a, title="Test", created_at=mobile.now()))
        await mobile.alerts(db)
        await mobile.alerts(db)
        assert await db.notifications.count_documents({"type": "search", "user_id": b}) == 1
        export = await request("mobile/export", alice)
        assert "password" not in str(export) and export["messages"][0]["text"] == "test"
        other = (await request("auth/login", body={"email":"bob@example.org","password":password}))["token"]
        sessions = await request("mobile/list/sessions", bob)
        sid = next(r["id"] for r in sessions if not r["current"])
        await request("mobile/action/revoke", bob, {"target": sid})
        await request("mobile/me", other, status=401)
        await request("mobile/admin/suspend", admin, {"target": b, "text": "1"})
        await request("mobile/me", bob, status=403)
        await request("auth/login", body={"email":"bob@example.org","password":password}, status=403)
        await request("mobile/admin/suspend", admin, {"target": b, "text": "0"})
        print("PASS search alerts, export, device revocation, suspension")
        when = (datetime.now(timezone.utc)+timedelta(days=1)).isoformat()
        init = await request("upload/init", alice, dict(filename="demo.jpg", size=6, title="Demo", publish_at=when))
        upload = init["upload_id"]
        for index in (0, 0, 1):
            await request(f"upload/chunk/{upload}?index={index}", alice, content=b"abc")
        with patch.object(s, "put_object_stream", side_effect=IOError("test retry")):
            await request("upload/complete/"+upload, alice, {}, 502)
            assert await db.upload_chunks.count_documents({"upload_id":upload}) == 2
        with patch.object(s, "put_object_stream", new=lambda *a: {"path": "test/demo.jpg"}), patch.object(s, "process_image_media", new=lambda *a: None), patch.object(s, "notify_new_post", new=AsyncMock()) as notify:
            await request("upload/complete/"+upload, alice, {})
            assert not notify.called
            scheduled = await db.media.find_one({"title": "Demo"})
            assert scheduled["is_private"]
            await db.media.update_one({"_id": scheduled["_id"]}, {"$set": {"publish_at": mobile.now()}})
            await s._publish_due_drafts()
            await s._publish_due_drafts()
            assert notify.await_count == 1
        print("PASS chunk retry, private scheduling and exactly one publication")
        await request("mobile/action/delete", alice, {"password": password, "confirm": "wrong"}, 403)
        await request("mobile/action/delete", alice, {"password": password, "confirm": "alice"})
        await request("mobile/me", alice, status=403)
        retiring = await db.users.find_one({"username":"alice"})
        await mobile.erase(db, retiring)
        await mobile.erase(db, retiring)
        assert not await db.users.find_one({"username":"alice"})
        assert not await db.messages.count_documents({"sender_id":a})
        assert not await db.media.count_documents({"author_id":a})
        assert await db.mobile_files.find_one({"_id":"changed.jpg"})
        assert await db.users.find_one({"username":"owner"})
        await request("mobile/admin/delete", admin, {"target": b, "confirm":"bob", "password": password})
        assert await db.users.find_one({"username":"bob", "deleting": True})
        assert await db.mobile_audit.find_one({"target": b, "actor":root, "action":"delete"})
        print("PASS deletion safeguards, invalidation, repeatable cleanup and storage queue")


if __name__ == "__main__":
    asyncio.run(run())
