"""Member-only iOS projections and account operations. No unreviewed media URLs."""
import asyncio
import hashlib
import logging
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

import member_privacy
import mobile_scan
import mobile_chat


def now():
    return datetime.now(timezone.utc).isoformat()


def oid(key):
    if not ObjectId.is_valid(key):
        raise HTTPException(404, "Unknown item")
    return ObjectId(key)


def row(doc, title="", detail="", **extra):
    return dict(id=str(doc["_id"]), title=title or "", detail=detail or "", **extra)


def digest(doc):
    # Separate approval for the exact video, still image or story revision.
    fields = ("media_type", "storage_path", "title", "text_content", "thumb_path")
    return hashlib.sha256(repr([doc.get(k) for k in fields]).encode()).hexdigest()


def eligible(doc):
    return (not any(doc.get(k) for k in ("hidden", "is_private", "is_deleted", "moderation_removed"))
            and doc.get("safety_flag", "ok") == "ok" and doc.get("status", "published") == "published")


def project(doc, story=False, decisions=None):
    manual = digest(doc)
    status = None if story else (decisions or {}).get(mobile_scan.revision(doc))
    restricted = status == "explicit" or doc.get("ios_restricted_revision") == manual
    approved = eligible(doc) and not restricted and (
        doc.get("ios_revision") == manual or status == "clear")
    kind = "story" if story else doc.get("media_type", "image")
    item = row(doc, doc.get("title") if approved else "Web only", kind=kind,
               author=doc.get("author_id"), likes=doc.get("likes_count", 0))
    item.update(ios_state="approved" if approved else (
        "restricted" if restricted else "pending"),
        comments=doc.get("comments_count", 0), views=doc.get("views", 0), created_at=doc.get("created_at"))
    if approved:
        if story:
            item["body"] = doc.get("text_content", "")
        elif doc.get("storage_path"):
            item["path"] = "/api/files/" + doc["storage_path"]
    return item


async def request_access(db, sender, recipient, kind):
    key = f"{sender}:{recipient}:{kind}"
    await db.mobile_requests.update_one({"_id": key}, {"$setOnInsert": {
        "sender": sender, "recipient": recipient, "kind": kind, "created": now()}}, upsert=True)
    return {"pending": True, "following": False}


class Screen(BaseModel):
    ids: list[str] = Field(max_length=100)


class Preferences(BaseModel):
    approve_messages: bool
    approve_followers: bool
    incognito: bool
    discreet: bool
    show_activity: bool


class Command(BaseModel):
    target: str = Field(default="", max_length=160)
    text: str = Field(default="", max_length=500)
    confirm: str = ""
    password: str = ""
    value: bool = False


PUBLIC = {key: {"$ne": True} for key in ("is_deleted", "hidden", "is_private", "moderation_removed")}


async def revoke(db, uid, sid=None):
    where = {"user_id": uid}
    if sid:
        where["_id"] = sid
    await db.device_sessions.update_many(where, {"$set": {"revoked": True}, "$unset": {"apns": ""}})


async def audit(db, actor, action, target):
    await db.mobile_audit.insert_one(dict(actor=actor, action=action, target=target, created=now()))


async def enqueue_erasure(db, actor, target, cmd, verify):
    if target.get("role") == "admin":
        raise HTTPException(409, "Transfer administrator privileges before deletion")
    bucket = f"{actor['_id']}:{int(datetime.now(timezone.utc).timestamp()) // 300}"
    attempt = await db.mobile_delete_limits.find_one_and_update({"_id": bucket},
        {"$inc": {"count": 1}, "$setOnInsert": {"created": datetime.now(timezone.utc)}},
        upsert=True, return_document=True)
    if attempt["count"] > 5:
        raise HTTPException(429, "Please wait before trying again")
    if cmd.confirm != target["username"] or not cmd.password or not verify(cmd.password, actor.get("password_hash", "")):
        raise HTTPException(403, "Check username and your password")
    uid = str(target["_id"])
    changed = await db.users.update_one({"_id": target["_id"], "role": {"$ne": "admin"},
        "username": cmd.confirm, "deleting": {"$ne": True}}, {"$set": {"deleting": True, "mobile_erasure": True, "banned": True}})
    if not changed.modified_count:
        raise HTTPException(409, "Account changed. Refresh and try again")
    await db.device_sessions.delete_many({"user_id": uid})
    await db.media.update_many({"author_id": uid}, {"$set": {"hidden": True, "is_private": True},
                                                       "$unset": {"publish_at": ""}})
    await db.stories.update_many({"author_id": uid}, {"$set": {"is_deleted": True}})
    await audit(db, str(actor["_id"]), "delete", uid)


async def erase(db, user):
    """Idempotent database pass. Queue storage removal before removing references."""
    if not user.get("deleting") or user.get("role") == "admin":
        return
    uid = str(user["_id"])

    async def retire(path):
        if path:
            await db.mobile_files.update_one({"_id": path}, {"$setOnInsert": {"created": now()}}, upsert=True)
            await db.thumbs.delete_many({"storage_path": path})
            chat = await db.chat_files.find_one({"storage_path": path})
            if chat:
                await db.mobile_scans.delete_many({"media": chat["_id"], "chat": True})
                await db.chat_files.delete_one({"_id": chat["_id"]})

    async for item in db.media.find({"author_id": uid}):
        for asset in [item, *(item.get("assets") or [])]:
            for key in ("storage_path", "thumb_path"):
                await retire(asset.get(key))
        for table in ("likes", "comments", "saved", "watch_events", "mobile_collection"):
            await db[table].delete_many({"media_id": str(item["_id"])})
        await db.mobile_scans.delete_many({"media": item["_id"]})
        await db.media.delete_one({"_id": item["_id"]})
    async for avatar in db.avatars.find({"user_id": uid}):
        await db.mobile_scans.delete_many({"media":avatar["_id"], "profile":True})
        await retire(avatar.get("storage_path"))
    async for message in db.messages.find({"sender_id": uid}):
        await retire(message.get("attachment_path"))
    async for upload in db.upload_sessions.find({"user_id": uid}):
        await db.upload_chunks.delete_many({"upload_id": upload["upload_id"]})
    await db.conversations.update_many({"member_ids": uid}, {"$pull": {"member_ids": uid},
        "$set": {"last_message_preview": ""}})
    await db.comments.update_many({"likes": uid}, {"$pull": {"likes": uid}})
    await db.story_likes.delete_many({"story_id": {"$in": [str(x) for x in await db.stories.distinct("_id", {"author_id": uid})]}})
    await db.conversations.update_many({"created_by": uid}, {"$unset": {"created_by": ""}})
    for table in ("email_verifications", "likes", "story_likes", "saved", "comments", "avatars", "password_resets", "conv_reads",
                  "verification_requests", "story_jobs", "upload_sessions", "device_sessions", "push_subscriptions", "mobile_collection",
                  "mobile_searches", "concept_follows", "notifications"):
        await db[table].delete_many({"user_id": uid})
    for table, field in (("stories", "author_id"), ("messages", "sender_id"), ("watch_events", "viewer_id"),
                         ("follows", "follower_id"), ("follows", "following_id"), ("notifications", "actor_id"),
                         ("blocks", "user_id"), ("blocks", "blocked_id"), ("mobile_requests", "sender"),
                         ("mobile_requests", "recipient")):
        await db[table].delete_many({field: uid})
    await db.reports.update_many({"reporter_id": uid}, {"$unset": {"reporter_id": "", "reporter_username": ""}})
    await db.users.delete_one({"_id": user["_id"], "deleting": True})


async def alerts(db):
    async for search in db.mobile_searches.find({}):
        stamp = now()
        query = {**PUBLIC, "title": {"$regex": re.escape(search["query"]), "$options": "i"},
                 "created_at": {"$gt": search["checked"], "$lte": stamp}}
        owner = search["user_id"]
        blocked = await db.blocks.find({"$or": [{"user_id": owner}, {"blocked_id": owner}]}).to_list(5000)
        query["author_id"] = {"$nin": [r["blocked_id"] if r["user_id"] == owner else r["user_id"] for r in blocked]}
        viewer = await db.users.find_one({"_id": oid(owner)})
        query["author_id"]["$nin"].extend(await member_privacy.discovery_excluded(db, viewer))
        found = await db.media.find_one(query)
        claim = await db.mobile_searches.update_one({"_id": search["_id"], "checked": search["checked"]},
                                                    {"$set": {"checked": stamp}})
        if found and claim.modified_count:
            await db.notifications.insert_one({"user_id": search["user_id"], "type": "search",
                "text": "New matches for a saved search", "read": False, "created_at": stamp,
                "actor_username": "KinkVault", "actor_id": "system"})
            import apns
            await apns.send(db, [search["user_id"]])


async def worker(api):
    db = api.db
    while True:
        try:
            async for user in db.users.find({"deleting": True, "mobile_erasure": True}):
                await erase(db, user)
            await alerts(db)
            # Scheduled publishing runs in the existing Cloudflare cron job.
            async for task in db.mobile_files.find({}).limit(100):
                path = task["_id"]
                if await db.media.find_one({"$or": [{k: path} for k in
                        ("storage_path", "thumb_path", "assets.storage_path", "assets.thumb_path")]}):
                    continue
                await asyncio.to_thread(api.delete_object, path, strict=True)
                api._invalidate_cache(path)
                await db.mobile_files.delete_one({"_id": path})
        except Exception:
            logging.exception("Mobile maintenance will retry")
        await asyncio.sleep(60)


async def profile_art(db, owner):
    prefix = "/api/files/"
    paths = {}
    for slot in ("avatar", "cover"):
        url = owner.get(slot + "_url") or ""
        if url.startswith(prefix) and re.fullmatch(r"[A-Za-z0-9_./-]+", url[len(prefix):]) and ".." not in url:
            paths[url[len(prefix):]] = slot
    if not paths:
        return {}
    docs = await db.avatars.find({"user_id": str(owner["_id"]), "storage_path": {"$in": list(paths)},
                                  "is_deleted": {"$ne": True}}).to_list(2)
    states = await mobile_scan.decisions(db, docs, priority=2, profile=True)
    result = {}
    for doc in docs:
        state = states.get(mobile_scan.revision(doc))
        path = doc["storage_path"]
        if state == "clear":
            result[paths[path]] = {"ios_state": "approved", "path": prefix + path}
        elif state in (None, "queued", "running"):
            result["pending"] = True
    return result


def install(api):
    mobile_chat.install(api)
    router, db = api.api_router, api.db
    member, admin = Depends(api.get_current_user), Depends(api.require_admin)

    @router.get("/mobile/profile-images/{target}")
    async def profile_images(target: str, response: Response, user: dict = member):
        response.headers["Cache-Control"] = "private, no-store"
        owner = await db.users.find_one({"_id": oid(target), "banned": {"$ne": True}})
        if not owner or (owner["_id"] != user["_id"] and (
                str(owner["_id"]) in await api._blocked_pair_ids(str(user["_id"])) or
                not await member_privacy.can_view_profile(db, user, owner))):
            return {}
        return await profile_art(db, owner)

    @router.post("/mobile/screen")
    async def screen(body: Screen, response: Response, user: dict = member):
        response.headers["Cache-Control"] = "private, no-store"
        hidden = await api._blocked_pair_ids(str(user["_id"])) | await member_privacy.hidden_authors(db, user)
        query = {**PUBLIC, "_id": {"$in": [oid(i) for i in body.ids]}, "author_id": {"$nin": list(hidden)}}
        docs = await db.media.find(query).to_list(100)
        states = await mobile_scan.decisions(db, docs, priority=2)
        result = {str(d["_id"]): project(d, decisions=states)["ios_state"] for d in docs}
        async for story in db.stories.find({**query, "status": "published"}):
            result[str(story["_id"])] = project(story, story=True)["ios_state"]
        return result

    @router.get("/mobile/visual/{target}")
    async def visual(target: str, request: Request, slot: str = "media", index: int = -1,
                     user: dict = member):
        missing = HTTPException(404, "Unavailable")
        if slot in ("avatar", "cover"):
            art = await profile_images(target, Response(), user)
            for delay in (0.4, 0.9):
                if slot in art or not art.get("pending"):
                    break
                await asyncio.sleep(delay)
                art = await profile_images(target, Response(), user)
            if slot not in art:
                raise missing
            path = art[slot]["path"].removeprefix("/api/files/")
            asset = await db.avatars.find_one({"storage_path": path, "user_id": target, **PUBLIC})
            if not asset:
                raise missing
        else:
            doc = await db.media.find_one({"_id": oid(target), **PUBLIC})
            if (not doc or doc.get("author_id") in await api._blocked_pair_ids(str(user["_id"]))
                    or not await member_privacy.can_view_author(db, user, doc.get("author_id"))):
                raise missing
            states = await mobile_scan.decisions(db, [doc])
            if project(doc, decisions=states)["ios_state"] != "approved":
                raise missing
            assets = doc.get("assets") or []
            if index < -1 or index >= len(assets):
                raise missing
            asset = doc if index == -1 else assets[index]
            path = asset.get("storage_path")
            if slot == "thumb" and asset.get("thumb_path"):
                thumb = await db.thumbs.find_one({"storage_path": asset["thumb_path"], **PUBLIC})
                if not thumb:
                    raise missing
                asset, path = thumb, thumb["storage_path"]
        if not path:
            raise missing
        mime = asset.get("content_type") or api.MIME.get(path.rsplit(".", 1)[-1].lower(), "")
        if mime not in ("image/jpeg", "image/jpg", "image/png", "image/gif", "image/webp",
                        "image/avif", "image/heic", "video/mp4", "video/webm", "video/quicktime"):
            raise missing
        served = await api.serve_cached_file(path, mime, request)
        served.headers["Cache-Control"] = "private, no-store"
        served.headers["X-Content-Type-Options"] = "nosniff"
        served.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return served

    @router.get("/mobile/me")
    async def me(user: dict = member):
        return {**{k: user.get(k, False) for k in ("approve_messages", "approve_followers")},
                "incognito": member_privacy.settings_of(user)["incognito"],
                "discreet": user.get("discreet", True),
                "id": str(user["_id"]), "username": user["username"], "role": user.get("role", "user"),
                "show_activity": user.get("show_activity", True), "bio": user.get("bio") or "",
                "display_name": user.get("display_name") or ""}

    @router.put("/mobile/me")
    async def prefs(data: Preferences, user: dict = member):
        settings = data.model_dump()
        if settings["incognito"]:
            settings["show_activity"] = False
        settings["privacy.incognito"] = settings.pop("incognito")
        await db.users.update_one({"_id": user["_id"]}, {"$set": settings})
        return {"ok": True}

    @router.get("/mobile/library")
    async def library(request: Request, year: str = "", month: str = "", mode: str = "home", q: str = "", kind: str = "", tag: str = "", author: str = "",
                      sort: str = "new", skip: int = 0, user: dict = member):
        uid = str(user["_id"])
        blocked = await api._blocked_pair_ids(uid)
        blocked = set(blocked) | await member_privacy.discovery_excluded(db, user)
        query = dict(PUBLIC)
        story = kind == "story"
        table = db.stories if story else db.media
        if story:
            query["status"] = "published"
        elif kind in ("video", "image"):
            query["media_type"] = kind
        if mode == "archive" and re.fullmatch(r"[0-9]{4}", year):
            prefix = year + ("-" + month if re.fullmatch(r"(0[1-9]|1[0-2])", month) else "")
            query["created_at"] = {"$regex": "^" + prefix}
        if q.strip() and mode != "ai":
            query["title"] = {"$regex": re.escape(q.strip()[:100]), "$options": "i"}
        if tag.strip():
            query["tags"] = tag.strip().lower()
        if author:
            query["author_id"] = author
        if mode in ("saved", "liked", "collection", "history"):
            name = {"saved": "saved", "liked": "likes", "collection": "mobile_collection", "history": "watch_events"}[mode]
            cond = {"viewer_id" if mode == "history" else "user_id": uid}
            if mode == "collection":
                cond["name"] = tag
                query.pop("tags", None)
            links = await db[name].find(cond).sort("_id", -1).skip(max(skip, 0)).to_list(30)
            query["_id"] = {"$in": [oid(x["media_id"]) for x in links if ObjectId.is_valid(x.get("media_id"))]}
            skip = 0
        if mode == "following":
            query["author_id"] = {"$in": await db.follows.distinct("following_id", {"follower_id": uid})}
        if mode == "scheduled":
            query.update(author_id=uid, is_private=True, publish_at={"$exists": True})
        query["$and"] = [{"author_id": {"$nin": list(blocked)}}]
        if mode == "ai":
            matches = await api.public_ksi_search(api.AiSearchReq(query=q[:1800]), request, Response())
            ids = [oid(m["id"]) for m in matches["items"] if ObjectId.is_valid(m.get("id"))]
            docs = await db.media.find({**query, "_id": {"$in": ids}}).to_list(60)
            docs.sort(key=lambda d: ids.index(d["_id"]))
        elif mode == "home" and not story:
            docs = await api._feed_rank(None if member_privacy.settings_of(user)["incognito"] else user, [], 20, query)
        else:
            order = "likes_count" if sort == "popular" else "created_at"
            direction = 1 if sort == "asc" else -1
            docs = await table.find(query).sort([(order, direction), ("_id", direction)]).skip(max(skip, 0)).to_list(30)
        if mode in ("saved", "liked", "collection", "history"):
            order = {d["media_id"]: i for i, d in enumerate(links)}
            docs.sort(key=lambda doc: order[str(doc["_id"])])
        keys = [str(doc["_id"]) for doc in docs]
        field = "story_id" if story else "media_id"
        likes = db.story_likes if story else db.likes
        liked = set(await likes.distinct(field, {"user_id": uid, field: {"$in": keys}}))
        saved = set(await db.saved.distinct("media_id", {"user_id": uid, "media_id": {"$in": keys}}))
        decisions = {} if story else await mobile_scan.decisions(db, docs, priority=2)
        result = []
        for doc in docs:
            item = project(doc, story, decisions)
            item.update(detail=doc.get("author_username", ""), scheduled=doc.get("publish_at"),
                        liked=item["id"] in liked, saved=item["id"] in saved)
            result.append(item)
        return result

    @router.get("/mobile/list/{section}")
    async def listing(section: str, request: Request, target: str = "", q: str = "", user: dict = member):
        uid = str(user["_id"])
        mine = {"user_id": uid}
        blocked = await api._blocked_pair_ids(uid)
        if section in ("smart", "people", "profile", "followers", "following", "comments"):
            blocked = set(blocked) | await member_privacy.discovery_excluded(db, user)
        out = []
        if section == "sessions":
            async for d in db.device_sessions.find({**mine, "revoked": {"$ne": True}}):
                out.append(row(d, d["device"], d["issued"], current=d["_id"] == request.state.sid))
        elif section == "smart":
            ids = [oid(i) for i in await db.saved.distinct("media_id", mine) if ObjectId.is_valid(i)]
            scores = Counter()
            docs = await db.media.find({**PUBLIC, "_id": {"$in": ids}, "author_id": {"$nin": list(blocked)}}).to_list(None)
            decisions = await mobile_scan.decisions(db, docs)
            for d in docs:
                if "path" in project(d, decisions=decisions):
                    scores.update(t for t in d.get("tags", []) if isinstance(t, str) and t)
            return [dict(id=t, title=t) for t, _ in scores.most_common(20)]
        elif section == "collections":
            return [dict(id=n, title=n) for n in await db.mobile_collection.distinct("name", mine)]
        elif section == "searches":
            async for d in db.mobile_searches.find(mine):
                out.append(row(d, d["query"]))
        elif section == "requests":
            async for d in db.mobile_requests.find({"recipient": uid, "accepted": {"$ne": True}}):
                sender = await db.users.find_one({"_id": oid(d["sender"])})
                if sender and d["sender"] not in blocked:
                    out.append(row(d, sender["username"], d["kind"], author=d["sender"]))
        elif section in ("people", "profile", "followers", "following", "blocked"):
            cond = {"banned": {"$ne": True}, "_id": {"$nin": [oid(i) for i in blocked if ObjectId.is_valid(i)]}}
            if section == "profile":
                cond["_id"]["$eq"] = oid(target)
            elif section == "blocked":
                ids = await db.blocks.distinct("blocked_id", mine)
                cond["_id"] = {"$in": [oid(i) for i in ids if ObjectId.is_valid(i)]}
            elif section in ("followers", "following"):
                a, b = ("following_id", "follower_id") if section == "followers" else ("follower_id", "following_id")
                ids = await db.follows.distinct(b, {a: uid})
                cond["_id"]["$in"] = [oid(i) for i in ids if ObjectId.is_valid(i)]
            else:
                cond["username"] = {"$regex": re.escape(q[:50]), "$options": "i"}
            async for d in db.users.find(cond).limit(60):
                key = str(d["_id"])
                count = await db.media.count_documents({**PUBLIC, "author_id": key})
                follows = await db.follows.find_one({"follower_id": uid, "following_id": key})
                out.append(row(d, d["username"], d.get("bio"), following=bool(follows),
                               badge="Contributor" if count else "", likes=count))
        elif section == "comments":
            if not await db.media.find_one({**PUBLIC, "_id": oid(target), "author_id": {"$nin": list(blocked)}}):
                raise HTTPException(404, "Unavailable")
            async for d in db.comments.find({"media_id": target, "user_id": {"$nin": list(blocked)}}).sort("_id", -1).limit(100):
                out.append(row(d, d.get("username"), d.get("text"), author=d.get("user_id")))
        elif section == "inbox":
            async for d in db.conversations.find({"member_ids": uid}).sort("last_message_at", -1).limit(100):
                if d.get("type") == "group":
                    out.append(row(d, d.get("name") or "Group", d.get("last_message_at"), group=True))
                    continue
                other = next((x for x in d["member_ids"] if x != uid), None)
                if other and other not in blocked:
                    person = await db.users.find_one({"_id": oid(other)})
                    if person:
                        out.append(row(d, person["username"], d.get("last_message_at"), author=other))
        elif section == "messages":
            conv = await api.get_member_conv(target, user)
            messages = await db.messages.find({"conversation_id": target, "sender_id":{"$nin":list(blocked)}}).sort("_id", -1).to_list(100)
            files = await mobile_chat.attachments(db, target, messages)
            for d in reversed(messages):
                path = d.get("attachment_path")
                out.append(row(d, d.get("sender_username"), d.get("text"), author=d["sender_id"],
                               created_at=d.get("created_at"), restricted=bool(path),
                               filename=d.get("attachment_name") or "Attachment",
                               **files.get(path, {})))
        elif section == "notifications":
            async for d in db.notifications.find(mine).sort("_id", -1).limit(60):
                if d.get("actor_id") not in blocked:
                    out.append(row(d, d["type"].capitalize(), d.get("text"), current=not d.get("read")))
        else:
            raise HTTPException(404, "Unknown section")
        return out

    @router.post("/mobile/action/{action}")
    async def command(action: str, cmd: Command, request: Request, user: dict = member):
        uid = str(user["_id"])
        key, text = cmd.target, cmd.text.strip()
        mine = {"user_id": uid}
        if action == "push":
            update = {"$unset": {"apns": ""}}
            if cmd.value:
                import apns
                if not apns.configured():
                    raise HTTPException(503, "Apple push is not configured on this server")
                if not re.fullmatch(r"[0-9a-f]{32,256}", text):
                    raise HTTPException(400, "Invalid device token")
                await db.device_sessions.update_many({"apns": text}, {"$unset": {"apns": ""}})
                update = {"$set": {"apns": text}}
            await db.device_sessions.update_one({"_id": request.state.sid, **mine, "revoked": {"$ne": True}}, update)
        elif action == "favourite":
            doc = await db.media.find_one({"_id": oid(key), **PUBLIC})
            if not doc or doc["author_id"] in await api._blocked_pair_ids(uid) or not await member_privacy.can_view_author(db, user, doc["author_id"]):
                raise HTTPException(404, "Unavailable")
            states = await mobile_scan.decisions(db, [doc])
            if "path" not in project(doc, decisions=states):
                raise HTTPException(404, "Unavailable")
            await db.saved.update_one({**mine, "media_id": key}, {"$setOnInsert": {"created_at": now()}}, upsert=True)
        elif action == "delete":
            await enqueue_erasure(db, user, user, cmd, api.verify_password)
        elif action == "revoke":
            if key == request.state.sid:
                raise HTTPException(400, "Sign out on this device instead")
            await revoke(db, uid, key)
        elif action == "collect":
            if not text or not await db.media.find_one({**PUBLIC, "_id": oid(key)}):
                raise HTTPException(400, "Enter a collection name and choose an available post")
            entry = {**mine, "media_id": key, "name": text}
            if cmd.value:
                await db.mobile_collection.update_one(entry, {"$set": entry}, upsert=True)
            else:
                await db.mobile_collection.delete_many(entry)
        elif action == "search":
            if cmd.value and text:
                await db.mobile_searches.update_one({**mine, "query": text[:100]},
                    {"$setOnInsert": {"checked": now()}}, upsert=True)
            else:
                await db.mobile_searches.delete_one({**mine, "_id": oid(key)})
        elif action == "respond":
            doc = await db.mobile_requests.find_one({"_id": key, "recipient": uid, "accepted": {"$ne": True}})
            if not doc or doc["sender"] in await api._blocked_pair_ids(uid):
                raise HTTPException(404, "Request unavailable")
            if cmd.value and doc["kind"] == "message":
                await db.mobile_requests.update_one({"_id": key}, {"$set": {"accepted": True}})
                await api.create_conversation(api.CreateConvReq(member_ids=[doc["sender"]]), user)
            else:
                if cmd.value:
                    await db.follows.update_one({"follower_id": doc["sender"], "following_id": uid},
                                                {"$setOnInsert": {"created_at": now()}}, upsert=True)
                await db.mobile_requests.delete_one({"_id": key})
        elif action == "report":
            if not text or cmd.confirm not in ("story", "message"):
                raise HTTPException(400, "Choose a reason")
            await db.reports.insert_one({"reporter_id": uid, "reporter_username": user["username"],
                "target_type": cmd.confirm, "target_id": str(oid(key)), "reason": text,
                "status": "open", "created_at": now()})
        else:
            raise HTTPException(404, "Unknown command")
        return {"ok": True}

    @router.get("/mobile/export")
    async def export(user: dict = member):
        uid = str(user["_id"])
        data = {"account": {k: user.get(k) for k in ("username", "email", "display_name", "bio", "created_at")}}
        for name, field, keys in [
            ("media", "author_id", "title description tags created_at"),
            ("stories", "author_id", "title text_content created_at"),
            ("messages", "sender_id", "text conversation_id created_at"),
            ("follows", "follower_id", "following_id created_at"),
            ("watch_events", "viewer_id", "media_id dwell_ms updated_at"),
            ("saved", "user_id", "media_id created_at"), ("likes", "user_id", "media_id created_at"),
            ("mobile_searches", "user_id", "query"), ("mobile_collection", "user_id", "media_id name"),
            ("comments", "user_id", "media_id text created_at")]:
            data[name] = [{k: d.get(k) for k in keys.split()} async for d in db[name].find({field: uid})]
        return data

    @router.get("/mobile/admin/{section}")
    async def dashboard(section: str, q: str = "", user: dict = admin):
        if section == "scans":
            return [dict(id=state, title=state, count=await db.mobile_scans.count_documents({"state": state}))
                    for state in ("queued", "running", "clear", "explicit", "review")]
        if section == "audit":
            return [row(d, d["action"], f'{d["actor"]} → {d["target"]} · {d["created"]}')
                    async for d in db.mobile_audit.find().sort("_id", -1).limit(100)]
        if section == "reports":
            return [row(d, d["target_type"], d.get("reason"), author=d["target_id"])
                    async for d in db.reports.find({"status": "open"}).sort("_id", -1).limit(100)]
        if section == "users":
            return [row(d, d["username"], d.get("suspended_until") or d.get("role"))
                    async for d in db.users.find({"username": {"$regex": re.escape(q[:50]), "$options": "i"}}).limit(50)]
        if section in ("media", "stories"):
            cond = {"is_deleted": {"$ne": True}, "title": {"$regex": re.escape(q[:80]), "$options": "i"}}
            if ObjectId.is_valid(q):
                cond = {"_id": oid(q)}
            docs = await db[section].find(cond).sort("_id", -1).limit(60).to_list(60)
            states = await mobile_scan.decisions(db, docs) if section == "media" else {}
            result = []
            for d in docs:
                state = project(d, section == "stories", states)["ios_state"]
                detected = states.get(mobile_scan.revision(d)) == "explicit"
                result.append(row(d, d.get("title"), str(d["_id"]), revision=digest(d),
                                  current=state == "approved", web_only=state == "restricted",
                                  restricted=bool(d.get("hidden")), explicit=detected))
            return result
        raise HTTPException(404, "Unknown section")

    @router.post("/mobile/admin/{action}")
    async def moderate(action: str, cmd: Command, user: dict = admin):
        key, actor = cmd.target, str(user["_id"])
        query = {"_id": oid(key)}
        if action in ("delete", "warn", "suspend"):
            target = await db.users.find_one(query)
            if not target or target.get("role") == "admin" or key == actor:
                raise HTTPException(403, "Protected or unknown account")
            if action == "delete":
                await enqueue_erasure(db, user, target, cmd, api.verify_password)
                return {"ok": True}
            if action == "warn":
                if not cmd.text.strip():
                    raise HTTPException(400, "Enter a warning")
                await api.create_notification(key, "warning", user, text=cmd.text)
            else:
                if cmd.text not in ("0", "1", "7", "30"):
                    raise HTTPException(400, "Choose a supported duration")
                until = datetime.now(timezone.utc) + timedelta(days=int(cmd.text))
                await db.users.update_one(query, {"$set": {"suspended_until": until.isoformat()}})
                await revoke(db, key)
        elif action == "resolve":
            await db.reports.update_one(query, {"$set": {"status": "resolved", "resolved_by": actor}})
        elif action in ("review", "hide") and cmd.confirm in ("media", "stories"):
            table = db[cmd.confirm]
            doc = await table.find_one(query)
            if not doc:
                raise HTTPException(404, "No such item")
            if action == "review" and cmd.value:
                if not eligible(doc) or digest(doc) != cmd.text:
                    raise HTTPException(409, "Item changed or unavailable")
                if cmd.confirm == "media" and await db.mobile_scans.find_one(
                        {"_id": mobile_scan.revision(doc), "state": "explicit"}):
                    raise HTTPException(409, "Detected exposed genitals. This revision is web only.")
                update = {"$set": {"ios_revision": cmd.text}, "$unset": {"ios_restricted_revision": ""}}
            else:
                update = {"$unset": {"ios_revision": "", "ios_reviewed_thumb": ""}}
                if action == "review":
                    if cmd.text and cmd.text != digest(doc):
                        raise HTTPException(409, "Item changed")
                    update["$set"] = {"ios_restricted_revision": digest(doc)}
                if action == "hide":
                    update["$set"] = {"hidden": cmd.value}
                    if cmd.confirm == "stories" and cmd.value:
                        update["$set"]["status"] = "rejected"
            await table.update_one(query, update)
        else:
            raise HTTPException(400, "Unknown action")
        await audit(db, actor, action + (" " + cmd.text if action == "suspend" else " " + str(cmd.value)), key)
        return {"ok": True}
