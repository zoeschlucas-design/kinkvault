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
        frames = _shared_ai_video_frames(path, ext)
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

def _archive_processing_worker(item):
    from ai_metadata import archive_description, archive_filename, archive_title

    sync = sync_db()
    eligible = {"_id": ObjectId(item["id"]), "storage_path": item["storage_path"],
                "is_deleted": {"$ne": True}}
    doc = sync.media.find_one(eligible)
    if not doc:
        return _JOB_NO_AI

    title = archive_title(doc, doc.get("ai_title") if doc.get("ai_analyzed") else None,
                          doc.get("studio_watermark"))
    need_title = doc.get("title_locked") is not True and not title
    need_studio = (doc.get("studio_locked") is not True and not doc.get("studio_watermark")
                   and doc.get("studio_detection_status") != "not_found")
    description = archive_description(doc)
    caption = archive_description({"description": doc.get("ai_caption")})
    need_description = not description and not caption
    if not doc.get("ai_analyzed") or not doc.get("ai_tags") or need_title or need_studio or need_description:
        path = item["storage_path"]
        if not object_exists(path):
            return _PERM + "Original file missing in storage"
        if not _ai_ready():
            return "Workers AI binding unavailable"
        if not analyze_media_ai(item["id"], path, doc["media_type"], path.rsplit(".", 1)[-1].lower(),
                                raise_errors=True, archive=True):
            return _ai_backfill_review(item)
        return True

    fields = {}
    if doc.get("title_locked") is not True and title != doc.get("title"):
        fields["title"] = title
        if not doc.get("original_filename") and (source := archive_filename(doc)):
            fields["original_filename"] = source[:255]
    if not description and caption:
        fields["description"] = caption
    studio = doc.get("studio_watermark")
    update = {"$set": fields}
    if studio and studio.lower() not in (doc.get("tags") or []):
        sync.media.update_one({**eligible, "studio_watermark": studio, "tags": doc.get("tags")},
                              {"$addToSet": {"tags": studio.lower(), "ai_added_tags": studio.lower()}})
    if fields:
        metadata_locks.apply_metadata_update(sync.media, eligible, doc, update)
    return _JOB_NO_AI


@api_router.post("/admin/backfill-archive")
async def admin_process_archive(staff: dict = Depends(require_staff), limit: int = Query(100000, ge=1, le=100000)):
    if not workers_ai.enabled() or not _distributed_media_enabled():
        raise HTTPException(status_code=503, detail="Archive processor unavailable")
    previous = await db.backfill_jobs.find_one({"kind": "archive-processing"},
        {"job_id": 1, "status": 1}, sort=[("created_at", -1), ("_id", -1)])
    if previous:
        current = previous["status"] in ("running", "retrying")
        covers = await db.backfill_jobs.find_one({"job_id": "covers:" + previous["job_id"],
            "status": {"$in": ["running", "retrying"]}, "cancel": {"$ne": True}}, {"_id": 1})
        if current or covers:
            return {"ok": True, "queued": None, "job_id": previous["job_id"]}
    # Concurrent starts after the same previous run use one durable dispatch record.
    job_id = uuid.uuid5(uuid.NAMESPACE_URL, "kinkvault:archive:" + (previous["job_id"] if previous else "")).hex
    query = {"is_deleted": {"$ne": True}, "media_type": {"$in": ["image", "video"]}}
    return await run_in_threadpool(_queue_media_selection, "archive-processing", _archive_processing_worker,
                                   query, limit, 1, 2.0, job_id=job_id, prepare_covers=True)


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
    replace_once(admin, '  const [aiBackfilling, setAiBackfilling] = useState(false);',
                 '  const [aiBackfilling, setAiBackfilling] = useState(false);\n'
                 '  const [aiJobLabel, setAiJobLabel] = useState("AI Data Config");')
    replace_once(admin, '  const RESUME_LABELS = { data: "AI Data Config" };',
                 '  const RESUME_LABELS = { "data-config": "AI Data Config", "ai-retag": "Batch Backfill", '
                 '"studio-detection": "Detect Studio", ai: "AI tagging", titles: "Titles", '
                 'thumbnails: "Thumbnails", untitled: "Name untitled posts", enhance: "Super-resolution" };')
    replace_once(admin, """      data.forEach((j) => {
        const k = KIND_MAP[j.kind];
        if (!k) return;
        SETTERS[k](true);
        setJobProgress((p) => ({ ...p, [k]: { jobId: j.job_id, total: 0, processed: 0, failed: 0 } }));
        pollJob(j.job_id, k, SETTERS[k], RESUME_LABELS[k]);
      });""",
                 """      const job = data.find((entry) => KIND_MAP[entry.kind]);
      if (!job) return;
      const kind = KIND_MAP[job.kind];
      const label = RESUME_LABELS[job.kind];
      setAiJobLabel(label);
      SETTERS[kind](true);
      setJobProgress((p) => ({ ...p, [kind]: { jobId: job.job_id, progressState: "queued" } }));
      pollJob(job.job_id, kind, SETTERS[kind], label);""")
    replace_once(admin, '    setActive(true);\n    setSkippedItems(',
                 '    setAiJobLabel(label);\n    setActive(true);\n    setSkippedItems(')
    replace_once(admin, '    let fails = 0;\n    const iv = setInterval(async () => {\n      try {',
                 '    let fails = 0;\n    let pending = false;\n    const iv = setInterval(async () => {\n'
                 '      if (pending) return;\n      pending = true;\n      try {')
    replace_once(admin, '        if (fails >= 8) { clearInterval(iv); setActive(false); }\n      }',
                 '        if (fails >= 8) { clearInterval(iv); setActive(false); }\n      } finally {\n'
                 '        pending = false;\n      }')
    replace_once(admin, 'prog: jobProgress.data, label: "AI Data Config"', 'prog: jobProgress.data, label: aiJobLabel')
    replace_once(admin, '  const KIND_LABELS = { data: "AI Data Config" };',
                 '  const KIND_LABELS = { data: aiJobLabel };')
    replace_once(admin, '          {aiBackfilling ? <Loader2 size={13} className="animate-spin" /> : <Sparkles size={13} />}',
                 '          {aiBackfilling && aiJobLabel === "AI Data Config" ? <Loader2 size={13} className="animate-spin" /> : <Sparkles size={13} />}')
    replace_once(admin, '          {aiBackfilling ? `Processing…${jobProgress.data ? ` (${jobProgress.data.processed}/${jobProgress.data.total})` : ""}` :',
                 '          {aiBackfilling && aiJobLabel === "AI Data Config" ? "Processing…" :')
    replace_once(admin, '          {aiBackfilling ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />}',
                 '          {aiBackfilling && aiJobLabel === "Batch Backfill" ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />}')
    replace_once(admin, '                  {p.processed || 0}/{p.total || 0} · {pct}%',
                 '                  {p.total > 0 ? `${p.processed || 0}/${p.total} · ${pct}%` : null}')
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
          }}>{aiBackfilling && aiJobLabel === "Detect Studio" ? "Detect Studio…" : "Detect Studio"}</button>
        {isAdmin && <button type="button" className="kv-button" disabled={unlockingTitles}
          onClick={unlockAllTitles}>Unlock all titles</button>}
        <AiCostReadout />''')

    source = admin.read_text()
    start = source.index("  const backfillDataConfig =")
    end = source.index("  const act = async", start)
    replace_once(admin, source[start:end], """  const processArchive = () => {
    if (window.confirm("Process the archive? This fills missing covers, detects studios, and updates titles, tags and descriptions where needed. AI requests count toward the job spending cap.")) {
      startJob("/admin/backfill-archive", "data", setAiBackfilling, "Archive Processing", "No media to process");
    }
  };

""")
    source = admin.read_text()
    start = source.index('        <button\n          data-testid="ai-data-config-btn"')
    end = source.index('        {isAdmin && <button', start)
    replace_once(admin, source[start:end], """        <button type="button" className="kv-button" data-testid="process-archive-btn"
          disabled={aiBackfilling} onClick={processArchive}>
          {aiBackfilling && aiJobLabel === "Archive Processing" ? "Processing archive…" : "Process Archive"}
        </button>
""")
    replace_once(admin, '"data-config": "data", "studio-detection": "data"', '"archive-processing": "data", "data-config": "data", "studio-detection": "data"')
    replace_once(admin, 'const RESUME_LABELS = {', 'const RESUME_LABELS = { "archive-processing": "Archive Processing",')
    replace_once(admin, '  const [dataMissing, setDataMissing] = useState(0);\n  const [aiTotal, setAiTotal] = useState(0);\n', '')
    replace_once(admin, '  const loadMissing = useCallback(() => {\n'
                  '    api.get("/admin/data-config-missing").then(({ data }) => { setDataMissing(data.missing); setAiTotal(data.total || 0); }).catch(() => {});\n'
                  '  }, []);\n\n', '')
    replace_once(admin, '  useEffect(() => { loadMissing(); }, [loadMissing]);\n', '')
    replace_once(admin, '          loadMissing();\n', '')
    replace_once(backend, 'refresh_metadata: bool = False):',
                 'refresh_metadata: bool = False, archive: bool = False):')
    replace_once(backend, 'metadata_update(result, replace_title, doc, refresh_metadata=refresh_metadata)',
                 'metadata_update(result, replace_title, doc, refresh_metadata=refresh_metadata, archive=archive)')

    replace_once(admin, 'dispatchReason: data.dispatch_reason,', 'dispatchReason: data.dispatch_reason, covers: data.covers,')
    replace_once(admin, '{retryLabel(p) &&',
        '{p.covers && <p className="text-[11px] text-[#A1A1AA] mb-1.5">Covers ({p.covers.status})'
        '{p.covers.total > 0 ? ` · ${p.covers.processed || 0}/${p.covers.total}` : ""}'
        '{p.covers.failed ? ` · ${p.covers.failed} failed` : ""}</p>}{retryLabel(p) &&')
    replace_once(admin, 'preparing: "Selecting media", processing:', 'preparing: "Selecting media", preparing_covers: "Preparing covers", processing:')
    replace_once(admin, '          } else if (data.failed > 0) {', '          } else if (data.covers?.failed || data.covers?.status === "stopped") {\n'
                 '            toast.info(`${label}: ${ok} processed · covers ${data.covers.status === "stopped" ? "stopped" : `${data.covers.failed} failed`}`);\n'
                 '          } else if (data.failed > 0) {')
