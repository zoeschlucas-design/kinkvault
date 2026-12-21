"""Bulk delete for media (owner request, Dec 16 2026).

POST /api/media/bulk-delete {"ids": [...]} deletes up to BULK_DELETE_MAX items in one request.
Every item goes through the same steps as the existing single delete (DELETE /api/media/{id}):
the media record is soft-deleted (is_deleted: True), its tag/mention notifications are removed,
and its stored original is deleted from R2. Authorization is also the same as single delete:
the owner, an admin or a moderator. Results are reported per item.

Queued processing work for a deleted item is cancelled where it is still waiting
(backfill_job_items with status "pending"); running work re-checks is_deleted before writing.
"""
import shutil

BULK_DELETE_MAX = 200

ROUTE = '''

# ---- Bulk delete (installed by cloudflare/bulk_delete.py) ----
class BulkDeleteReq(BaseModel):
    ids: List[str] = []


async def _bulk_delete_one(media_id: str, user: dict) -> dict:
    """Same checks and same steps as delete_media, reported instead of raised."""
    if not isinstance(media_id, str) or not ObjectId.is_valid(media_id):
        return {"id": media_id, "status": "failed", "reason": "Invalid id"}
    m = await db.media.find_one({"_id": ObjectId(media_id)})
    if not m:
        return {"id": media_id, "status": "failed", "reason": "Not found"}
    if m.get("author_id") != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        return {"id": media_id, "status": "failed", "reason": "Not allowed"}
    if m.get("is_deleted"):
        return {"id": media_id, "status": "failed", "reason": "Already deleted"}
    await db.media.update_one({"_id": m["_id"]}, {"$set": {"is_deleted": True}})
    await db.notifications.delete_many({"media_id": media_id, "type": {"$in": ["tag", "mention"]}})
    if m.get("storage_path"):
        await run_in_threadpool(delete_object, m["storage_path"])
    cancelled = 0
    try:
        res = await db.backfill_job_items.update_many(
            {"id": media_id, "status": "pending"},
            {"$set": {"status": "cancelled", "reason": "Media deleted", "dead": True, "permanent": True}})
        cancelled = int(getattr(res, "modified_count", 0) or 0)
    except Exception as e:
        logger.warning(f"bulk delete: could not cancel queued jobs for {media_id}: {e}")
    return {"id": media_id, "status": "deleted", "cancelled_jobs": cancelled}


@api_router.post("/media/bulk-delete")
async def bulk_delete_media(req: BulkDeleteReq, user: dict = Depends(get_current_user)):
    ids = list(dict.fromkeys(req.ids or []))
    if not ids:
        raise HTTPException(status_code=400, detail="No items selected")
    if len(ids) > ''' + str(BULK_DELETE_MAX) + ''':
        raise HTTPException(status_code=400, detail="You can delete at most ''' + str(BULK_DELETE_MAX) + ''' items at a time")
    results = []
    for media_id in ids:
        try:
            results.append(await _bulk_delete_one(media_id, user))
        except Exception as e:
            logger.error(f"bulk delete failed for {media_id}: {e}")
            results.append({"id": media_id, "status": "failed", "reason": "Delete failed"})
    deleted = [r["id"] for r in results if r["status"] == "deleted"]
    failed = [r for r in results if r["status"] != "deleted"]
    return {"ok": not failed, "deleted": len(deleted), "failed": len(failed),
            "deleted_ids": deleted, "results": results}




# ---- Restorable soft delete (Dec 20 2026) ----
# Unlike bulk delete, the stored original is kept, so every item can be restored.
SOFT_DELETE_MAX = 200


class SoftDeleteReq(BaseModel):
    ids: List[str] = []
    batch: str = None


@api_router.post("/admin/media/soft-delete")
async def admin_soft_delete_keep_files(req: SoftDeleteReq, admin: dict = Depends(require_admin)):
    ids = [i for i in dict.fromkeys(req.ids or []) if isinstance(i, str) and ObjectId.is_valid(i)]
    if not ids:
        raise HTTPException(status_code=400, detail="No items selected")
    if len(ids) > SOFT_DELETE_MAX:
        raise HTTPException(status_code=400, detail="At most 200 items at a time")
    batch = (req.batch or uuid.uuid4().hex)[:64]
    now = datetime.now(timezone.utc)
    done, skipped = [], []
    for media_id in ids:
        res = await db.media.update_one(
            {"_id": ObjectId(media_id), "is_deleted": {"$ne": True}},
            {"$set": {"is_deleted": True, "deleted_at": now, "deleted_restorable": batch}})
        (done if res.modified_count else skipped).append(media_id)
    if done:
        await db.notifications.delete_many({"media_id": {"$in": done}, "type": {"$in": ["tag", "mention"]}})
    return {"ok": True, "batch": batch, "deleted": len(done), "deleted_ids": done, "skipped": skipped}


@api_router.post("/admin/media/soft-restore")
async def admin_soft_restore(req: SoftDeleteReq, admin: dict = Depends(require_admin)):
    query = {"is_deleted": True, "deleted_restorable": {"$type": "string"}}
    ids = [i for i in dict.fromkeys(req.ids or []) if isinstance(i, str) and ObjectId.is_valid(i)]
    if ids:
        query["_id"] = {"$in": [ObjectId(i) for i in ids]}
    elif req.batch:
        query["deleted_restorable"] = req.batch
    else:
        raise HTTPException(status_code=400, detail="Give ids or a batch")
    res = await db.media.update_many(query, {"$set": {"is_deleted": False},
                                             "$unset": {"deleted_at": "", "deleted_restorable": ""}})
    return {"ok": True, "restored": res.modified_count}




@api_router.post("/admin/media/{media_id}/regenerate-thumbnail")
async def admin_regenerate_thumbnail(media_id: str, admin: dict = Depends(require_admin)):
    """Rebuild one thumbnail even when an earlier (possibly raw) thumbnail exists."""
    if not ObjectId.is_valid(media_id):
        raise HTTPException(status_code=404, detail="Not found")
    m = await db.media.find_one({"_id": ObjectId(media_id), "is_deleted": {"$ne": True}})
    if not m or not m.get("storage_path"):
        raise HTTPException(status_code=404, detail="Not found")
    ext = m["storage_path"].rsplit(".", 1)[-1].lower()
    path = await run_in_threadpool(generate_and_store_thumb, media_id, m.get("author_id"),
                                   m.get("media_type", "image"), m["storage_path"], ext)
    return {"ok": bool(path), "thumb_path": path, "previous_thumb_path": m.get("thumb_path")}

'''
def install(root, out):
    path = out / "backend" / "server.py"
    text = path.read_text(encoding="utf-8")
    if "bulk_delete_media" in text:
        return
    anchor = "\napp.include_router(api_router)\n"
    if text.count(anchor) != 1:
        raise RuntimeError("bulk delete anchor not unique (%d)" % text.count(anchor))
    path.write_text(text.replace(anchor, ROUTE + anchor), encoding="utf-8")
    shutil.copy(root / "cloudflare" / "bulk_delete.py", out / "backend" / "bulk_delete.py")
    patch_media_decoding(path)


_TILE_OPEN = '          {media.map((m) => (\n            <div key={m.id} className={`border bg-[#0A0A0A]'
_TILE_CLOSE = '              </div>\n            </div>\n          ))}\n        </div>'
_REMOVE = '  const remove = (m) => { if (!window.confirm("Remove this content?")) return;'
_GRID = '        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3" data-testid="admin-media-grid">'


def patch_admin(text):
    """Add Select mode to the admin Content media grid. Idempotent."""
    if "BulkSelectControls" in text:
        return text
    for anchor in (_TILE_OPEN, _REMOVE, _GRID):
        if text.count(anchor) != 1:
            raise RuntimeError("bulk delete admin anchor changed: " + anchor.strip()[:70])
    first_nl = text.index("\n") + 1
    text = (text[:first_nl]
            + 'import { BulkSelectControls, BulkSelectLayer, BulkSelectTile, useBulkSelect } from "../components/BulkSelect";\n'
            + text[first_nl:])
    text = text.replace(_REMOVE,
        '  const bulk = useBulkSelect({ onDeleted: (ids) => { const gone = new Set(ids); setMedia((x) => x.filter((i) => !gone.has(i.id))); } });\n'
        + _REMOVE, 1)
    text = text.replace(_GRID,
        '        <>\n        <BulkSelectControls bulk={bulk} items={media} className="mb-4" />\n'
        '        <BulkSelectLayer bulk={bulk} />\n' + _GRID, 1)
    start = text.index(_GRID)
    end = text.index(_TILE_CLOSE, start)
    segment = text[start:end]
    if segment.count(_TILE_OPEN) != 1:
        raise RuntimeError("bulk delete admin tile not found")
    segment = segment.replace(_TILE_OPEN,
        '          {media.map((m) => (\n            <BulkSelectTile key={m.id} bulk={bulk} id={m.id} label={m.title}><div className={`border bg-[#0A0A0A]', 1)
    segment = segment + '              </div>\n            </div></BulkSelectTile>\n          ))}\n        </div>\n        </>'
    text = text[:start] + segment + text[end + len(_TILE_CLOSE):]
    return text


def install_admin(out):
    """Admin.jsx is supplied by the native archive, so the Select controls are patched in at build time."""
    path = out / "frontend" / "src" / "pages" / "Admin.jsx"
    path.write_text(patch_admin(path.read_text(encoding="utf-8")), encoding="utf-8")


def _swap(text, before, after, label):
    if text.count(before) != 1:
        raise RuntimeError("gid43 patch anchor changed: " + label)
    return text.replace(before, after, 1)


def patch_media_decoding(path):
    """HEIC/HEIF decoding and keeping existing metadata when the AI reply is empty."""
    text = path.read_text(encoding="utf-8")
    if "_decode_image_with_ffmpeg" in text:
        return
    # ffmpeg 7+/9 builds a complex filtergraph for tiled HEIC grids, so a plain -vf is rejected
    # ("Simple and complex filtering cannot be used together"). Decode without -vf and scale in Pillow.
    helper = """def _decode_image_with_ffmpeg(local):
    \"\"\"Decode an image Pillow cannot open (HEIC/HEIF grids, AVIF) and return a downscaled RGB image.\"\"\"
    base = [_ffmpeg_bin(), "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
            "-format_whitelist", "jpeg_pipe,png_pipe,webp_pipe,gif,bmp_pipe,tiff_pipe,mov,heif,avif",
            "-i", str(local), "-frames:v", "1"]
    tail = ["-threads", "1", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "3", "pipe:1"]
    for extra in (["-vf", f"scale={THUMB_MAX}:-2"], []):
        try:
            frame = _run_ffmpeg(base + extra + tail, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=30, check=True)
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
        if frame.stdout:
            try:
                with Image.open(io.BytesIO(frame.stdout)) as decoded:
                    image = ImageOps.exif_transpose(decoded).convert("RGB")
            except (OSError, ValueError):
                continue
            image.thumbnail((THUMB_MAX * 2, THUMB_MAX * 2), Image.LANCZOS)
            return image
    return None


def _ai_image_frame(local):
"""
    text = _swap(text, 'def _ai_image_frame(local):\n', helper, "ai image frame helper")
    start = text.index("def _ai_image_frame(local):\n")
    end = text.index("def _pil_for_media(", start)
    body = text[start:end]
    fb_start = body.index("        try:\n            frame = _run_ffmpeg(")
    fb_end = body.index("    return None\n", fb_start)
    body = body[:fb_start] + """        decoded = _decode_image_with_ffmpeg(local)
        if decoded is not None:
            return decoded
        logger.info("Local image frame fallback did not decode the source")
""" + body[fb_end:]
    text = text[:start] + body + text[end:]
    text = _swap(text,
        """        try:
            thumb, t_ext, t_ct = make_image_thumb(src, webp=True), "webp", "image/webp"
        except Exception:
            thumb, t_ext, t_ct = src, "jpg", "image/jpeg"
""",
        """        try:
            thumb, t_ext, t_ct = make_image_thumb(src, webp=True), "webp", "image/webp"
        except Exception:
            decoded = None
            if media_type == "image":
                try:
                    decoded = _decode_image_with_ffmpeg(ensure_cached(storage_path))
                except Exception:
                    decoded = None
            if decoded is not None:
                buf = io.BytesIO()
                decoded.thumbnail((THUMB_MAX, THUMB_MAX), Image.LANCZOS)
                decoded.save(buf, format="WEBP", quality=80, method=4)
                thumb, t_ext, t_ct = buf.getvalue(), "webp", "image/webp"
            else:
                thumb, t_ext, t_ct = src, "jpg", "image/jpeg"
""", "thumbnail fallback")
    text = _swap(text,
        """        if update is None:
            sync.media.update_one(eligible, {"$set": {"ai_metadata_status": "no_metadata"}})
            return False
""",
        """        if update is None:
            if doc.get("ai_analyzed") and (doc.get("ai_tags") or doc.get("tags") or doc.get("ai_caption")):
                sync.media.update_one(eligible, {"$set": {"ai_metadata_status": "complete", "ai_empty_reply_kept_existing": True}})
                return True
            sync.media.update_one(eligible, {"$set": {"ai_metadata_status": "no_metadata"}})
            return False
""", "empty AI reply")
    path.write_text(text, encoding="utf-8")
