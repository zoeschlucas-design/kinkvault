"""Persistent metadata locks for titles and studio names (Dec 12 2026).

title_locked and studio_locked are optional booleans on a media document. A missing, null or
false value means unlocked, so records written before this feature behave as before.

- A manual edit that changes the title or studio sets the matching lock in the same update.
- The owner or staff can lock and unlock either field explicitly (PUT /api/media/{id}/locks).
- Automated metadata (the AI analysis job and every processor that runs it) writes each locked
  field with its own guarded update_one whose FILTER contains the lock condition. MongoDB checks
  the filter and applies the write as one atomic single-document operation, so a lock set after
  the job read the record still wins: that write matches nothing and the manual value stays.
"""

import re

try:  # backend container: modules are top level
    from ai_metadata import watermark_studio
except ImportError:  # tests and tooling: package import
    from cloudflare.ai_metadata import watermark_studio

STUDIO_FIELDS = ("studio_watermark", "studio_key")
_MISSING = object()


class LockError(Exception):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def is_locked(doc, field):
    """Only a real boolean true locks; missing, null and false are unlocked (legacy records)."""
    return (doc or {}).get(field) is True


def authorize_edit(media, user):
    """Same rule as editing a post: its owner, an admin or a moderator."""
    if not user:
        raise LockError(401, "Not authenticated")
    staff = user.get("role") in ("admin", "moderator")
    owner = bool(media) and media.get("author_id") == str(user.get("_id"))
    if not media or (not staff and (media.get("is_deleted") or ((media.get("is_private") or media.get("hidden")) and not owner))):
        raise LockError(404, "Not found")
    if not (owner or staff):
        raise LockError(403, "Not allowed")


def studio_key(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def manual_lock_ops(media, new_title=None, studio=None, title_locked=None, studio_locked=None):
    """Fields to set and unset for a manual edit. A changed title or studio locks itself;
    an explicit boolean always wins over that automatic lock."""
    sets, unsets = {}, {}
    if new_title is not None and new_title != media.get("title"):
        sets["title_locked"] = True
    if studio is not None:
        raw = studio.strip() if isinstance(studio, str) else ""
        current = media.get("studio_watermark") or ""
        if raw:
            name = watermark_studio({"watermark": raw})
            if not name:
                raise LockError(400, "Invalid studio name")
            if name != current:
                sets.update(studio_watermark=name, studio_key=studio_key(name), studio_locked=True)
        elif current:
            unsets.update(studio_watermark="", studio_key="")
            sets["studio_locked"] = True
    if title_locked is not None:
        sets["title_locked"] = bool(title_locked)
    if studio_locked is not None:
        sets["studio_locked"] = bool(studio_locked)
    return sets, unsets


def apply_metadata_update(coll, eligible, doc, update, skipped=None):
    """Write an automated metadata_update() result without ever overwriting a locked field.

    doc is the record the job read before it ran. Each guarded write re-checks the lock inside
    the filter at write time, so it holds even if the lock was set after doc was read.
    Returns True when the main update matched. skipped, if given, collects fields left alone."""
    skipped = skipped if skipped is not None else []
    values = dict(update["$set"])
    update = {**update, "$set": values}
    title = values.pop("title", _MISSING)
    source_name = values.pop("original_filename", _MISSING)
    description = values.pop("description", _MISSING)
    studio = {f: values.pop(f) for f in STUDIO_FIELDS if f in values}
    studio_was_locked = is_locked(doc, "studio_locked")
    if title is not _MISSING:
        title_update = {"title": title}
        if source_name is not _MISSING:
            title_update["original_filename"] = source_name
        if is_locked(doc, "title_locked") or not coll.update_one(
                {**eligible, "title": doc.get("title"), "title_locked": {"$ne": True}},
                {"$set": title_update}).matched_count:
            skipped.append("title")
    if description is not _MISSING:
        # The description carries the studio watermark line, so it follows the studio lock.
        guard = ({"studio_locked": True, "studio_watermark": doc.get("studio_watermark")}
                 if studio_was_locked else {"studio_locked": {"$ne": True}})
        if not coll.update_one({**eligible, "description": doc.get("description"), **guard},
                               {"$set": {"description": description}}).matched_count:
            skipped.append("description")
    if studio:
        if studio_was_locked or not coll.update_one(
                {**eligible, "studio_locked": {"$ne": True}}, {"$set": studio}).matched_count:
            skipped.append("studio")
    if "tags" in values:
        guard = {**eligible, "tags": doc.get("tags"), "ai_added_tags": doc.get("ai_added_tags")}
        if coll.update_one(guard, update).matched_count:
            return True
        # A newer edit owns the public tags and their provenance.
        values.pop("tags")
        values.pop("ai_added_tags", None)
        skipped.append("tags")
    return bool(coll.update_one(eligible, update).matched_count)


# ---- build-time patch of the generated backend/server.py -------------------------------------

def _once(text, old, new, label):
    if text.count(old) != 1:
        raise RuntimeError(f"metadata locks anchor not unique: {label} ({text.count(old)})")
    return text.replace(old, new)


ROUTES = '''
class MediaLocksReq(BaseModel):
    title_locked: Optional[bool] = None
    studio_locked: Optional[bool] = None


@api_router.put("/media/{media_id}/locks")
async def set_media_locks(media_id: str, req: MediaLocksReq, user: dict = Depends(get_current_user)):
    """Lock or unlock the title and/or studio against automated metadata. Owner or staff only."""
    m = await db.media.find_one({"_id": ObjectId(media_id)}) if ObjectId.is_valid(media_id) else None
    try:
        metadata_locks.authorize_edit(m, user)
    except metadata_locks.LockError as error:
        raise HTTPException(status_code=error.status, detail=error.detail)
    changes = {k: v for k, v in (("title_locked", req.title_locked), ("studio_locked", req.studio_locked)) if v is not None}
    if not changes:
        raise HTTPException(status_code=400, detail="No lock change given")
    await db.media.update_one({"_id": m["_id"]}, {"$set": changes})
    now = {**m, **changes}
    return {"id": str(m["_id"]), "title_locked": metadata_locks.is_locked(now, "title_locked"),
            "studio_locked": metadata_locks.is_locked(now, "studio_locked")}

'''


def patch_server(server):
    server = _once(server, "from ai_metadata import metadata_update\n",
                   "from ai_metadata import metadata_update\nimport metadata_locks\n", "import")
    server = _once(server, "    tags: Optional[str] = None\n\nclass RoleReq(BaseModel):",
                   "    tags: Optional[str] = None\n    studio: Optional[str] = None\n    title_locked: Optional[bool] = None\n"
                   "    studio_locked: Optional[bool] = None\n\nclass RoleReq(BaseModel):", "edit model")
    server = _once(server, '        "ai_metadata_status": m.get("ai_metadata_status"),\n',
                   '        "ai_metadata_status": m.get("ai_metadata_status"),\n'
                   '        "studio": m.get("studio_watermark"),\n'
                   '        "title_locked": m.get("title_locked") is True,\n'
                   '        "studio_locked": m.get("studio_locked") is True,\n', "serialize")
    server = _once(server,
        '    if updates:\n        await db.media.update_one({"_id": m["_id"]}, {"$set": updates})\n'
        '    fresh = await db.media.find_one({"_id": m["_id"]})\n    await _sync_post_people(fresh, user)\n',
        '    try:\n        lock_sets, lock_unsets = metadata_locks.manual_lock_ops(\n'
        '            m, updates.get("title"), req.studio, req.title_locked, req.studio_locked)\n'
        '    except metadata_locks.LockError as error:\n        raise HTTPException(status_code=error.status, detail=error.detail)\n'
        '    updates.update(lock_sets)\n'
        '    ops = {}\n    if updates:\n        ops["$set"] = updates\n    if lock_unsets:\n        ops["$unset"] = lock_unsets\n'
        '    if ops:\n        await db.media.update_one({"_id": m["_id"]}, ops)\n'
        '    fresh = await db.media.find_one({"_id": m["_id"]})\n    await _sync_post_people(fresh, user)\n', "edit write")
    server = _once(server, "\nMENTION_RX = re.compile(", ROUTES + "\nMENTION_RX = re.compile(", "routes")
    start = server.find('        if "title" in update["$set"]:\n            title = update["$set"]["title"]')
    tail = "        return bool(sync.media.update_one(eligible, update).matched_count)\n"
    end = server.find(tail, start)
    if start < 0 or end < 0 or server.count(tail) != 1 or "{**eligible, \"title\": doc.get(\"title\")}" not in server[start:end]:
        raise RuntimeError("metadata locks anchor changed: automated write block")
    return server[:start] + "        return bool(metadata_locks.apply_metadata_update(sync.media, eligible, doc, update))\n" + server[end + len(tail):]


def install(root, out):
    import shutil
    shutil.copy(root / "cloudflare" / "metadata_locks.py", out / "backend" / "metadata_locks.py")
    path = out / "backend" / "server.py"
    path.write_text(patch_server(path.read_text(encoding="utf-8")), encoding="utf-8")
