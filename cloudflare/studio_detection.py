"""Generated Media Admin route and worker for studio-only detection."""

RUNTIME = r'''
def _detect_studio_worker(item):
    from ai_metadata import detect_studio_updates, merge_watermarks

    sync = sync_db()
    source = {"_id": ObjectId(item["id"]), "storage_path": item["storage_path"],
              "is_deleted": {"$ne": True}}
    doc = sync.media.find_one(source)
    if not doc:
        return True
    if doc.get("studio_watermark"):
        # A known studio needs only deterministic filename cleanup.
        update = detect_studio_updates(doc, doc["studio_watermark"])
        if "title" in update["$set"]:
            update["$set"].pop("studio_watermark")
            update["$set"].pop("studio_key")
            guard = {**source, "studio_watermark": doc["studio_watermark"],
                     "title": doc.get("title"), "title_locked": {"$ne": True}}
            sync.media.update_one(guard, update)
        return True
    if doc.get("studio_locked") or doc.get("studio_detection_status") == "not_found":
        update = detect_studio_updates(doc, None)
        title = update["$set"].get("title")
        if title and title != doc.get("title"):
            fields = {key: value for key, value in update["$set"].items()
                      if key in ("title", "original_filename")}
            guard = {**source, "title": doc.get("title"), "title_locked": {"$ne": True}}
            sync.media.update_one(guard, {"$set": fields})
        return True
    eligible = {**source, "studio_locked": {"$ne": True},
                "studio_watermark": {"$in": [None, ""]}}
    path = item["storage_path"]
    media_type = item.get("media_type", "image")
    ext = path.rsplit(".", 1)[-1].lower()
    if media_type == "video":
        frames = _video_frames(path, ext, n=None)
    else:
        image = _pil_for_media(path, media_type, ext)
        frames = [image] if image is not None else []
    if not frames:
        return _PERM + "No frame could be decoded for studio detection."
    readings = []
    first_error = None
    for frame in frames:
        try:
            raw = workers_ai.generate_vision_explicit(
                "Read visible studio or publisher watermarks. Return only JSON.",
                'Inspect corners and edges for a readable studio name or domain. '
                'Do not infer the studio or use clothing branding. Return {"watermark":null} '
                'when absent or unreadable, or the text as shown.', [frame])
            record_ai_usage(1)
            result = json.loads(ai_engine._strip_json(raw))
            if isinstance(result, dict):
                readings.append(result.get("watermark"))
        except (ValueError, TypeError):
            continue
        except Exception as error:
            if first_error is None:
                first_error = error
    if not readings:
        if first_error:
            raise first_error
        return _PERM + "Studio detection returned no usable result."
    studio = merge_watermarks(readings)
    update = detect_studio_updates(doc, studio)
    if "title" in update["$set"]:
        guard = {**eligible, "title": doc.get("title"), "title_locked": {"$ne": True}}
        if sync.media.update_one(guard, update).matched_count:
            return True
        update["$set"].pop("title")
        update["$set"].pop("original_filename", None)
    sync.media.update_one(eligible, update)
    return True


@api_router.post("/admin/backfill-detect-studios")
async def admin_detect_studios(staff: dict = Depends(require_staff), limit: int = Query(100000, ge=1, le=100000)):
    if not workers_ai.enabled():
        raise HTTPException(status_code=503, detail="Workers AI binding unavailable")
    if os.environ.get("KV_DISTRIBUTED_JOBS") != "1":
        raise HTTPException(status_code=503, detail="AI processor dispatch unavailable")
    query = {"is_deleted": {"$ne": True}, "media_type": {"$in": ["image", "video"]}, "$or": [
        {"studio_watermark": {"$in": [None, ""]}, "studio_locked": {"$ne": True},
         "studio_detection_status": {"$ne": "not_found"}},
        {"original_filename": {"$gt": ""}, "title_locked": {"$ne": True}},
        {"studio_watermark": {"$gt": ""}, "title_locked": {"$ne": True},
         "title": {"$regex": r"^[^:]{1,60}:|_|\(\d+\)$|\.(mp4|mov|mkv|avi|webm|wmv|jpg|jpeg|png|webp)$", "$options": "i"}},
    ]}
    return await run_in_threadpool(_queue_media_selection, "studio-detection", _detect_studio_worker,
                                   query, limit, 1, 2.0)

@api_router.post("/admin/titles/unlock-all")
async def admin_unlock_all_titles(admin: dict = Depends(require_admin)):
    changed = await db.media.update_many({"is_deleted": {"$ne": True}, "title_locked": True},
                                         {"$set": {"title_locked": False}})
    return {"unlocked": changed.modified_count}
'''


def install(out, replace_once):
    backend = out / "backend/server.py"
    replace_once(backend, '\n@api_router.post("/admin/backfill-retag")\n',
                 RUNTIME + '\n@api_router.post("/admin/backfill-retag")\n')
    admin = out / "frontend/src/pages/Admin.jsx"
    replace_once(admin, '"data-config": "data", ai: "data"', '"data-config": "data", "studio-detection": "data", ai: "data"')
    replace_once(admin, 'pollJob(j.job_id, k, SETTERS[k], RESUME_LABELS[k]);',
                 'pollJob(j.job_id, k, SETTERS[k], j.kind === "studio-detection" ? "Detect Studio" : RESUME_LABELS[k]);')
    replace_once(admin, "function Content({ isAdmin }) {",
                 """function Content({ isAdmin }) {
  const [unlockingTitles, setUnlockingTitles] = useState(false);
  const unlockAllTitles = async () => {
    if (!window.confirm("Unlock every active post title? Automated jobs can rename those titles afterward.")) return;
    setUnlockingTitles(true);
    try {
      const { data } = await api.post("/admin/titles/unlock-all");
      setMedia(posts => posts.map(post => ({ ...post, title_locked: false })));
      toast.success(`Unlocked ${data.unlocked} titles.`);
    } catch (error) {
      toast.error(formatApiError(error.response?.data?.detail));
    } finally {
      setUnlockingTitles(false);
    }
  };
""")
    replace_once(admin, '        <AiCostReadout />',
                 '''        <button type="button" className="kv-button" data-testid="detect-studio-btn" disabled={aiBackfilling}
          onClick={() => {
            if (window.confirm("Check unassigned media for visible studio watermarks and clean filename titles for known studios? Watermark checks use AI credits.")) {
              startJob("/admin/backfill-detect-studios", "data", setAiBackfilling, "Detect Studio", "No eligible media to check");
            }
          }}>Detect Studio</button>
        {isAdmin && <button type="button" className="kv-button" disabled={unlockingTitles}
          onClick={unlockAllTitles}>Unlock all titles</button>}
        <AiCostReadout />''')
