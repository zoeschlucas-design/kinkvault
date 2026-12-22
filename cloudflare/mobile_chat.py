"""Shared chat upload validation and authenticated iPhone attachment access."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, StrictBool
import member_privacy
import mobile_scan

FORMATS = {"jpg":"image/jpeg", "jpeg":"image/jpeg", "png":"image/png", "gif":"image/gif",
           "webp":"image/webp", "mp4":"video/mp4", "mov":"video/quicktime",
           "m4v":"video/mp4", "pdf":"application/pdf", "txt":"text/plain", "zip":"application/zip"}
DOCUMENTS = {"application/pdf", "text/plain", "application/zip"}


def validate(file, text):
    ext = Path(file.filename or "").suffix[1:].lower()
    data = file.file.read(4096)
    file.file.seek(0)
    valid = {"image/jpeg": data.startswith(b"\xff\xd8\xff"),
             "image/png": data.startswith(b"\x89PNG\r\n\x1a\n"),
             "image/webp": data.startswith(b"RIFF") and data[8:12] == b"WEBP",
             "image/gif": data.startswith((b"GIF89a", b"GIF87a")),
             "video/mp4": data[4:8] == b"ftyp", "video/quicktime": data[4:8] == b"ftyp",
             "application/pdf": data.startswith(b"%PDF-"), "text/plain": b"\x00" not in data,
             "application/zip": data.startswith((b"PK\x03\x04", b"PK\x05\x06"))}
    mime = FORMATS.get(ext)
    if not data or not valid.get(mime) or len(text) > 4000:
        raise HTTPException(400, "Choose a valid image, MP4, MOV, PDF, TXT or ZIP and up to 4,000 characters.")
    return mime, ext


def visible(person):
    settings = member_privacy.settings_of(person)
    return settings["show_activity"] and not settings["incognito"]


async def receipts(api, conv_id, user, conv):
    ids = set(conv["member_ids"]) - {str(user["_id"])} - await api._blocked_pair_ids(str(user["_id"]))
    people = {str(p["_id"]): p for p in await api.db.users.find(
        {"_id":{"$in":[api.ObjectId(i) for i in ids if api.ObjectId.is_valid(i)]}},
        {"username":1, "privacy":1, "show_activity":1}).to_list(100) if visible(p)}
    rows = []
    now = datetime.now(timezone.utc).isoformat()
    async for row in api.db.conv_reads.find({"conversation_id":conv_id, "user_id":{"$in":list(people)}}):
        uid = row["user_id"]
        rows.append({"user_id":uid, "last_read_at":row.get("last_read_at"),
                     "typing":row.get("typing_until", "") > now, "title":people[uid]["username"]})
    return rows


async def attachments(db, conv_id, messages):
    paths = [m["attachment_path"] for m in messages if m.get("attachment_path")]
    if not paths:
        return {}
    docs = await db.chat_files.find({"conversation_id":conv_id, "storage_path":{"$in":paths},
                                     **mobile_scan.PUBLIC}).to_list(100)
    media = [d for d in docs if d.get("content_type") in FORMATS.values()
             and d["content_type"] not in DOCUMENTS]
    states = await mobile_scan.decisions(db, media, priority=2, chat=True)
    result = {}
    for d in docs:
        kind = d.get("content_type")
        state = states.get(mobile_scan.revision(d))
        if kind in DOCUMENTS:
            state = "clear" if d.get("validated") else "review"
        result[d["storage_path"]] = {"attachment_state": {"clear":"approved","explicit":"restricted"}.get(state,"pending"),
                                      "mime":kind, "size":d.get("size",0)}
    return result


class Typing(BaseModel):
    active: StrictBool


def install(api):
    router, db = api.api_router, api.db
    member = Depends(api.get_current_user)

    @router.post("/conversations/{conv_id}/typing")
    async def typing(conv_id: str, body: Typing, user: dict = member):
        await api.get_member_conv(conv_id, user)
        active = body.active and visible(user)
        until = (datetime.now(timezone.utc)+timedelta(seconds=6)).isoformat() if active else ""
        await db.conv_reads.update_one({"conversation_id":conv_id,"user_id":str(user["_id"])},
            {"$set":{"typing_until":until},"$setOnInsert":{"last_read_at":"1970-01-01T00:00:00+00:00"}}, upsert=True)
        return {"ok":True}

    @router.get("/mobile/attachment/{message_id}")
    async def attachment(message_id: str, request: Request, user: dict = member):
        missing = HTTPException(404, "Attachment unavailable")
        if not api.ObjectId.is_valid(message_id):
            raise missing
        msg = await db.messages.find_one({"_id":api.ObjectId(message_id)})
        if not msg or not msg.get("attachment_path"):
            raise missing
        cid = msg["conversation_id"]
        await api.get_member_conv(cid, user)
        if msg.get("sender_id") in await api._blocked_pair_ids(str(user["_id"])):
            raise missing
        path = msg["attachment_path"]
        info = (await attachments(db,cid,[msg])).get(path,{})
        if info.get("attachment_state") != "approved":
            raise missing
        if info.get("size",0) > 25*1024*1024:
            raise HTTPException(413, "Open large attachments on the website.")
        result = await api.serve_cached_file(path, info["mime"], request)
        result.headers["Cache-Control"] = "private, no-store"
        result.headers["Content-Disposition"] = "attachment"
        result.headers["X-Content-Type-Options"] = "nosniff"
        return result
