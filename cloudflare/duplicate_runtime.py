"""KV-013: duplicate detection (exact and near) for the generated backend and admin UI.

Installed into the generated backend at build time, like the pixel cleanup and the
super-resolution runtime. Hashes are stored on the media documents (file_hash for the exact
SHA-256, dup for the perceptual hashes). Everything is admin-only. Nothing is ever deleted
automatically: the admin picks the copy to keep and confirms, the removal is a soft delete
with an audit record, and the audit record can restore it.
"""
import shutil

RUNTIME = r'''
# ---- Duplicate detection (KV-013): exact (SHA-256) and near (perceptual hash) copies.
import duplicate_hash
import queue as _dup_queue

DUP_MAX_BYTES = 2 * 1024 ** 3
DUP_ELIGIBLE = {"is_deleted": {"$ne": True}, "media_type": {"$in": ["image", "video"]}, "is_set": {"$ne": True}}
DUP_PROJ = {"storage_path": 1, "thumb_path": 1, "title": 1, "author_username": 1, "created_at": 1, "media_type": 1,
            "file_hash": 1, "file_size": 1, "size_bytes": 1, "dup": 1, "is_set": 1}
_DUP_UPLOADS = _dup_queue.Queue(maxsize=200)
_DUP_UPLOAD_THREAD = {"t": None}


def _dup_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _dup_video_hashes(local):
    """Hash three sampled frames. Returns (frames, width, height, duration) or an error string."""
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height:format=duration", "-of", "json", str(local)],
                           capture_output=True, timeout=60)
    info = json.loads(probe.stdout or b"{}")
    stream = (info.get("streams") or [{}])[0]
    width, height = stream.get("width"), stream.get("height")
    duration = float((info.get("format") or {}).get("duration") or 0)
    if not duration or not width or not height:
        return "could not read the video length"
    frames = []
    for frac in duplicate_hash.VIDEO_FRAMES:
        raw = subprocess.run(["nice", "-n", "19", _ffmpeg_bin(), "-v", "error", "-ss", f"{duration * frac:.2f}", "-i", str(local),
                              "-frames:v", "1", "-vf", "scale=256:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                             capture_output=True, timeout=120).stdout
        got = duplicate_hash.hash_image_bytes(raw) if raw else None
        if got:
            frames.append((got["phash"], got["dhash"]))
    if len(frames) != len(duplicate_hash.VIDEO_FRAMES):
        return "could not read video frames"
    return frames, int(width), int(height), duration


def _dup_mark(sync, oid, **fields):
    sync.media.update_one({"_id": oid}, {"$set": {"dup": {"v": duplicate_hash.VERSION,
                                                       "at": datetime.now(timezone.utc).isoformat(), **fields}}})


def dup_hash_media(media_id):
    """Hash one post: SHA-256 of the file plus perceptual hashes. Idempotent: a post already
    hashed with the current version is skipped. Never changes or removes the post."""
    sync = sync_db()
    oid = ObjectId(media_id)
    doc = sync.media.find_one({"_id": oid}, DUP_PROJ | {"assets": 1})
    if not doc or doc.get("is_deleted"):
        return _PERM + "post deleted"
    if (doc.get("dup") or {}).get("v") == duplicate_hash.VERSION:
        return True
    media_type = doc.get("media_type", "image")
    path = doc.get("storage_path") or ""
    if len(doc.get("assets") or []) > 1 or doc.get("is_set") or media_type not in ("image", "video") or not path:
        _dup_mark(sync, oid, kind="skip", skipped="photo and video sets are not compared yet")
        return True
    work = Path(tempfile.mkdtemp(prefix="kv_dup_"))
    try:
        local = work / "source"
        try:
            stream_object_to_file(path, local)
        except FileNotFoundError:
            return _PERM + "original file missing in storage"
        size = local.stat().st_size
        digest = _dup_sha256(local) if size <= DUP_MAX_BYTES else None
        if media_type == "image":
            got = duplicate_hash.hash_image_bytes(local.read_bytes())
            if not got:
                _dup_mark(sync, oid, kind="skip", skipped="unreadable image")
                return True
            record = duplicate_hash.image_record(got)
        else:
            res = _dup_video_hashes(local)
            if isinstance(res, str):
                return res
            frames, width, height, duration = res
            record = duplicate_hash.video_record(frames, width, height, duration)
        record["at"] = datetime.now(timezone.utc).isoformat()
        fields = {"dup": record, "file_size": size}
        if digest:
            fields["file_hash"] = digest
        # Only write if the post still points at the file we hashed.
        sync.media.update_one({"_id": oid, "storage_path": path}, {"$set": fields})
        return True
    except subprocess.TimeoutExpired:
        return "hashing timed out"
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _dup_upload_loop():
    while True:
        media_id = _DUP_UPLOADS.get()
        try:
            dup_hash_media(media_id)
        except Exception as e:
            logger.error(f"dup hash failed {media_id}: {e}")
        time.sleep(1.0)


def _dup_queue_upload(media_id):
    """After a new upload's thumbnail and AI pass: hash it in one low-priority thread. Never blocks the upload."""
    try:
        if _DUP_UPLOAD_THREAD["t"] is None or not _DUP_UPLOAD_THREAD["t"].is_alive():
            _DUP_UPLOAD_THREAD["t"] = threading.Thread(target=_dup_upload_loop, daemon=True)
            _DUP_UPLOAD_THREAD["t"].start()
        _DUP_UPLOADS.put_nowait(str(media_id))
    except Exception as e:
        logger.warning(f"dup hash queue skipped {media_id}: {e}")


def _dup_hash_worker(m):
    return dup_hash_media(m["id"])


def _dup_ts(value):
    return value.isoformat() if isinstance(value, datetime) else (str(value) if value else None)


async def _dup_load():
    """Hashed, live posts as plain dicts for grouping. A post with only an exact hash still counts."""
    query = {**DUP_ELIGIBLE, "$or": [{"dup.kind": {"$in": ["image", "video"]}}, {"file_hash": {"$exists": True}}]}
    items = {}
    async for d in db.media.find(query, DUP_PROJ):
        dup = d.get("dup") or {}
        kind = dup.get("kind") if dup.get("kind") in ("image", "video") else "exact"
        items[str(d["_id"])] = {
            "id": str(d["_id"]), "kind": kind, "file_hash": d.get("file_hash"), "phash": dup.get("phash"),
            "dhash": dup.get("dhash"), "frames": dup.get("frames"), "dframes": dup.get("dframes"),
            "dur": dup.get("dur"), "w": dup.get("w"), "h": dup.get("h"),
            "size": d.get("file_size") or d.get("size_bytes"), "created_at": d.get("created_at"),
            "title": d.get("title") or "", "author_username": d.get("author_username"),
            "thumb_path": d.get("thumb_path"), "storage_path": d.get("storage_path"),
            "media_type": d.get("media_type", "image")}
    return items


def _dup_group_key(ids):
    return hashlib.sha1("|".join(sorted(ids)).encode()).hexdigest()


def _dup_compute(items, threshold):
    return duplicate_hash.group_items(list(items.values()), threshold)


def _no_store(response):
    response.headers["Cache-Control"] = "private, no-store"


@api_router.get("/admin/dupes/status")
async def admin_dupes_status(response: StarletteResponse, admin: dict = Depends(require_admin)):
    _no_store(response)
    total = await db.media.count_documents(DUP_ELIGIBLE)
    hashed = await db.media.count_documents({**DUP_ELIGIBLE, "dup.v": duplicate_hash.VERSION, "dup.kind": {"$in": ["image", "video"]}})
    skipped = await db.media.count_documents({**DUP_ELIGIBLE, "dup.v": duplicate_hash.VERSION, "dup.kind": "skip"})
    return {"total": total, "hashed": hashed, "skipped": skipped, "pending": max(0, total - hashed - skipped)}


@api_router.post("/admin/dupes/hash")
async def admin_dupes_hash(response: StarletteResponse, admin: dict = Depends(require_admin), dry_run: bool = False, limit: int = 100000):
    """Hash every post that has no current hash. One file at a time, low priority, registered as a
    background job (kind dupehash) so the shared Stop button works. Changes nothing but the hash fields."""
    _no_store(response)
    docs = await db.media.find({**DUP_ELIGIBLE, "dup.v": {"$ne": duplicate_hash.VERSION}},
                               {"_id": 1, "title": 1, "media_type": 1}).sort("_id", -1).to_list(max(0, min(limit, 100000)))
    if dry_run:
        images = sum(1 for d in docs if d.get("media_type") == "image")
        return {"ok": True, "pending": len(docs), "images": images, "videos": len(docs) - images}
    running = await db.backfill_jobs.find_one({"kind": "dupehash", "status": {"$in": ["running", "retrying"]}}, {"job_id": 1})
    if running:
        raise HTTPException(status_code=409, detail="A duplicate hashing job is already running.")
    job_id = _create_backfill_job("dupehash", len(docs), "sequential")
    payload = [{"id": str(d["_id"]), "title": d.get("title"), "media_type": d.get("media_type", "image")} for d in docs]
    if payload:
        threading.Thread(target=_run_backfill, args=(job_id, payload, _dup_hash_worker, 1, 0.25, False), daemon=True).start()
    return {"ok": True, "queued": len(payload), "job_id": job_id}


@api_router.get("/admin/dupes/groups")
async def admin_dupes_groups(response: StarletteResponse, admin: dict = Depends(require_admin), threshold: int = duplicate_hash.DEFAULT_THRESHOLD, limit: int = 100):
    """Groups of exact and near-duplicate posts, with a suggested copy to keep. Read-only."""
    _no_store(response)
    threshold = max(0, min(threshold, duplicate_hash.MAX_THRESHOLD))
    items = await _dup_load()
    groups = await run_in_threadpool(_dup_compute, items, threshold)
    dismissed = {r["key"] async for r in db.dup_dismissed.find({}, {"key": 1})}
    out = []
    for g in groups:
        if _dup_group_key(g["ids"]) in dismissed:
            continue
        members = [items[i] for i in g["ids"]]
        keep_id, reason = duplicate_hash.pick_keeper(members)
        rows = []
        for m in sorted(members, key=lambda x: (duplicate_hash._ts(x.get("created_at")), x["id"])):
            sim = duplicate_hash.member_similarity(items, g, keep_id, m["id"])
            rows.append({"id": m["id"], "title": m["title"] or "Untitled", "uploader": m.get("author_username"),
                         "created_at": _dup_ts(m.get("created_at")), "media_type": m["media_type"],
                         "width": m.get("w"), "height": m.get("h"), "size": m.get("size"), "similarity": sim,
                         "suggested_keep": m["id"] == keep_id,
                         "thumb_url": media_url(m["thumb_path"]) if m.get("thumb_path") else None,
                         "url": media_url(m["storage_path"]) if m.get("storage_path") else None})
        out.append({"key": _dup_group_key(g["ids"]), "exact": g["exact"], "count": len(rows),
                    "keep_id": keep_id, "reason": reason, "items": rows})
    return {"ok": True, "threshold": threshold, "total_groups": len(out), "groups": out[:max(1, min(limit, 500))]}


class DupRemoveGroup(BaseModel):
    keep_id: str
    remove_ids: List[str]


class DupRemoveReq(BaseModel):
    groups: List[DupRemoveGroup]
    threshold: int = duplicate_hash.DEFAULT_THRESHOLD


@api_router.post("/admin/dupes/remove")
async def admin_dupes_remove(req: DupRemoveReq, response: StarletteResponse, admin: dict = Depends(require_admin)):
    """Soft-delete the copies the admin ticked, one keeper per group. The server recomputes the
    groups first, so only posts that are still duplicates of the kept copy can be removed, and the
    kept copy is never removed. An audit record allows a restore."""
    _no_store(response)
    if not req.groups or sum(len(g.remove_ids) for g in req.groups) > 500:
        raise HTTPException(status_code=400, detail="Pick between 1 and 500 posts to remove.")
    items = await _dup_load()
    found = await run_in_threadpool(_dup_compute, items, req.threshold)
    where = {i: g for g in found for i in g["ids"]}
    keepers = {g.keep_id for g in req.groups}
    plan, seen = [], set()
    for g in req.groups:
        group = where.get(g.keep_id)
        ok, message = duplicate_hash.validate_removal(group["ids"] if group else [], g.keep_id, g.remove_ids)
        if not ok:
            raise HTTPException(status_code=409, detail=message)
        for rid in g.remove_ids:
            if rid in keepers or rid in seen or not ObjectId.is_valid(rid):
                raise HTTPException(status_code=409, detail="A post is both kept and removed, or listed twice.")
            seen.add(rid)
            plan.append({"id": rid, "keep_id": g.keep_id, "title": items[rid]["title"],
                         "storage_path": items[rid].get("storage_path"), "file_hash": items[rid].get("file_hash"),
                         "similarity": duplicate_hash.member_similarity(items, group, g.keep_id, rid)})
    audit_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc)
    await db.dup_cleanup_audit.insert_one({
        "audit_id": audit_id, "admin_id": str(admin["_id"]), "admin_username": admin.get("username"),
        "created_at": now, "threshold": req.threshold, "ids": [p["id"] for p in plan], "deleted_ids": [],
        "kept_ids": sorted(keepers), "items": plan})
    oids = [ObjectId(p["id"]) for p in plan]
    # Soft delete only, like the pixel cleanup. The stored files stay, so the audit record can restore them.
    res = await db.media.update_many({"_id": {"$in": oids}, "is_deleted": {"$ne": True}}, {"$set": {
        "is_deleted": True, "deleted_at": now, "deleted_by_cleanup": audit_id}})
    await db.dup_cleanup_audit.update_one({"audit_id": audit_id}, {"$set": {"deleted_ids": [p["id"] for p in plan]}})
    await db.notifications.delete_many({"media_id": {"$in": [p["id"] for p in plan]}, "type": {"$in": ["tag", "mention"]}})
    return {"ok": True, "removed": res.modified_count, "audit_id": audit_id}


class DupDismissReq(BaseModel):
    keys: List[str]


@api_router.post("/admin/dupes/dismiss")
async def admin_dupes_dismiss(req: DupDismissReq, admin: dict = Depends(require_admin)):
    """Mark groups as 'not duplicates'. Hides them until the group changes. Deletes nothing."""
    for key in req.keys[:200]:
        await db.dup_dismissed.update_one({"key": key}, {"$set": {"key": key, "admin_id": str(admin["_id"]),
                                                                  "at": datetime.now(timezone.utc)}}, upsert=True)
    return {"ok": True}


@api_router.get("/admin/dupes/audits")
async def admin_dupes_audits(response: StarletteResponse, admin: dict = Depends(require_admin)):
    _no_store(response)
    rows = await db.dup_cleanup_audit.find({}, {"_id": 0, "items": 0}).sort("created_at", -1).limit(10).to_list(10)
    out = []
    for r in rows:
        left = await db.media.count_documents({"deleted_by_cleanup": r["audit_id"], "is_deleted": True})
        out.append({"audit_id": r["audit_id"], "created_at": _dup_ts(r.get("created_at")),
                    "admin": r.get("admin_username"), "removed": len(r.get("deleted_ids") or []),
                    "restorable": left, "restored_at": _dup_ts(r.get("restored_at"))})
    return {"ok": True, "audits": out}


class DupRestoreReq(BaseModel):
    audit_id: str


@api_router.post("/admin/dupes/restore")
async def admin_dupes_restore(req: DupRestoreReq, admin: dict = Depends(require_admin)):
    """Bring back the posts one removal took out. Only posts that this removal deleted are touched."""
    audit = await db.dup_cleanup_audit.find_one({"audit_id": req.audit_id}, {"_id": 0, "audit_id": 1})
    if not audit:
        raise HTTPException(status_code=404, detail="Removal record not found")
    res = await db.media.update_many({"deleted_by_cleanup": req.audit_id, "is_deleted": True},
                                     {"$set": {"is_deleted": False}, "$unset": {"deleted_at": "", "deleted_by_cleanup": ""}})
    await db.dup_cleanup_audit.update_one({"audit_id": req.audit_id}, {"$set": {
        "restored_at": datetime.now(timezone.utc), "restored_by": str(admin["_id"])}})
    return {"ok": True, "restored": res.modified_count}


'''

UPLOAD_HOOKS = (
    ('        logger.error(f"AI failed for {media_id}: {e}")\n',
     '        logger.error(f"AI failed for {media_id}: {e}")\n    _dup_queue_upload(media_id)\n'),
    ('        logger.error(f"AI after transcode failed for {media_id}: {e}")\n',
     '        logger.error(f"AI after transcode failed for {media_id}: {e}")\n    _dup_queue_upload(media_id)\n'),
)
MARKER = "# ---- KSI (KinkVault Semantic Index)"


def _once(source, old, new, label):
    if source.count(old) != 1:
        raise RuntimeError(f"Duplicate-detection patch target changed: {label} ({source.count(old)} matches)")
    return source.replace(old, new, 1)


def patch_server(server):
    for i, (old, new) in enumerate(UPLOAD_HOOKS):
        server = _once(server, old, new, f"upload hook {i}")
    return _once(server, MARKER, RUNTIME + MARKER, "runtime marker")


def patch_admin(admin_text):
    admin_text = _once(admin_text, 'import PixelatedCleanup from "../components/PixelatedCleanup";\n',
                       'import PixelatedCleanup from "../components/PixelatedCleanup";\n'
                       'import DuplicateFinder from "../components/DuplicateFinder";\n', "admin import")
    return _once(admin_text, "      <PixelatedCleanup />\n", "      <PixelatedCleanup />\n      <DuplicateFinder />\n", "admin slot")


def install_duplicates(root, out):
    backend = out / "backend"
    shutil.copy(root / "cloudflare" / "duplicate_hash.py", backend / "duplicate_hash.py")
    server = backend / "server.py"
    server.write_text(patch_server(server.read_text(encoding="utf-8")), encoding="utf-8")
    shutil.copy(root / "frontend" / "src" / "components" / "DuplicateFinder.jsx",
                out / "frontend" / "src" / "components" / "DuplicateFinder.jsx")
    admin = out / "frontend" / "src" / "pages" / "Admin.jsx"
    admin.write_text(patch_admin(admin.read_text(encoding="utf-8")), encoding="utf-8")
