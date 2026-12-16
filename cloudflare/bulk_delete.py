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
