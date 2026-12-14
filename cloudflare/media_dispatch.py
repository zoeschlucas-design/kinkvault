"""Build-time wiring for selecting durable job manifests on the assigned processor."""

RUNTIME = '''
def _queue_media_selection(kind, worker, query, limit, workers, pace, uncapped=False, job_id=None, prepare_covers=False):
    import pymongo
    job_id = job_id or uuid.uuid4().hex
    role = job_reliability.processor_role(kind)
    now = datetime.now(timezone.utc)
    sync = sync_db()
    with pymongo.timeout(5):
        result = sync.backfill_jobs.update_one({"_id": "dispatch:"+job_id}, {"$setOnInsert": {
            "job_id": job_id, "kind": kind, "mode": "sequential" if pace else "fast",
            "status": "running", "total": 0, "processed": 0, "failed": 0, "skipped": [],
            "target_processor": role, "dispatch_state": "ready", "worker": worker.__name__,
            "prepare_media": {"query": query, "limit": limit, "prepare_covers": prepare_covers,
                              "cover_kind": "archive-covers" if kind == "archive-processing" else "thumbnails"},
            "resumable": True,
            "params": {"workers": workers, "pace": pace, "auto_retry": True},
            "created_at": now, "updated_at": now,
            **({"cost_cap_override": 0} if uncapped else {}),
        }}, upsert=True)
    if result.upserted_id is not None:
        _notify_processor(role)
    return {"ok": True, "queued": None, "job_id": job_id}


def _prepare_media_items(sync, job_id, token, preparation):
    import pymongo
    item_filter = {"job_id": job_id}
    claim = {**item_filter, "execution_claim": token}
    with pymongo.timeout(60):
        if _job_cancelled(sync, job_id):
            sync.backfill_jobs.update_one(claim, {"$set": {"status": "stopped"}})
            return []
        payload = _select_backfill_payload(sync, preparation["query"], preparation["limit"])
        # The preparation marker is cleared before execution can submit work.
        # While it exists, pending rows may be remnants of an incomplete preparation.
        sync.backfill_job_items.delete_many({**item_filter, "status": "pending"})
        for item in payload:
            if preparation.get("prepare_covers"):
                item["cover_dispatched"] = True
        if payload:
            _job_store_items(sync, job_id, payload)
            if sync.backfill_job_items.count_documents({**item_filter, "status": "pending"}) != len(payload):
                raise RuntimeError("Could not persist the complete media selection")
        if preparation.get("prepare_covers"):
            missing = [ObjectId(item["id"]) for item in payload if not item.get("thumb_path")]
            if missing:
                _queue_media_selection(preparation.get("cover_kind", "thumbnails"), _missing_cover_worker,
                    {"_id": {"$in": missing}, "is_deleted": {"$ne": True}, "thumb_path": {"$in": [None, ""]}},
                    len(missing), 1, 0, job_id="covers:"+job_id)
        fields = {"total": len(payload), "resumable": True, "updated_at": datetime.now(timezone.utc)}
        if _job_cancelled(sync, job_id):
            if preparation.get("prepare_covers"):
                cover = {"job_id": "covers:" + job_id, "status": {"$in": ["running", "retrying"]}}
                sync.backfill_jobs.update_one(cover, {"$set": {"cancel": True}})
                sync.backfill_jobs.update_one({**cover, "dispatch_state": "ready",
                    "execution_claim": {"$exists": False}}, {"$set": {"status": "stopped",
                    "retry_pending": 0, "updated_at": fields["updated_at"]},
                    "$unset": {"dispatch_state": "", "retry_due_at": "", "next_retry_at": ""}})
            sync.backfill_jobs.update_one(claim, {"$set": {**fields, "status": "stopped"}})
            return []
        if not payload:
            fields["status"] = "done"
        committed = sync.backfill_jobs.update_one(claim, {"$set": fields, "$unset": {"prepare_media": ""}})
        if not committed.matched_count:
            raise RuntimeError("Media selection lost its execution claim")
        return payload

def _distributed_media_enabled():
    return os.environ.get("KV_DISTRIBUTED_JOBS") == "1"


def _queue_uploaded_media(media_id):
    _queue_media_selection("upload-media", _uploaded_media_worker,
        {"_id": ObjectId(media_id), "is_deleted": {"$ne": True}}, 1, 1, 0,
        job_id="upload:"+media_id)


def _queue_post_analysis(media_id, automatic=False):
    _queue_media_selection("media-analysis", _ai_worker,
        {"_id": ObjectId(media_id), "is_deleted": {"$ne": True}}, 1, 1, 0,
        job_id="analysis:"+media_id if automatic else None)


def _uploaded_media_worker(item):
    row = sync_db().media.find_one({"_id": ObjectId(item["id"]), "is_deleted": {"$ne": True}})
    if row is None:
        return _PERM + "Media removed before processing"
    if not row.get("upload_media_prepared"):
        path = row["storage_path"]
        ext = path.rsplit(".", 1)[-1].lower()
        if row.get("is_set"):
            process_set_media(item["id"], row["author_id"], row.get("assets") or [])
        else:
            handler = process_video_media if row.get("media_type") == "video" else process_image_media
            handler(item["id"], row["author_id"], path, ext)
        sync_db().media.update_one({"_id": row["_id"]}, {"$set": {"upload_media_prepared": True}})
    _queue_post_analysis(item["id"], automatic=True)
    return True


def _missing_cover_worker(item):
    current = sync_db().media.find_one({"_id": ObjectId(item["id"]), "is_deleted": {"$ne": True}},
                                      {"storage_path": 1, "thumb_path": 1})
    if not current:
        return _PERM + "Media removed before cover generation"
    if current.get("thumb_path"):
        return True
    return _thumb_worker({**item, "storage_path": current["storage_path"]})


def _queue_single_data_config(media_id):
    _queue_media_selection("thumbnails", _thumb_worker,
        {"_id": ObjectId(media_id), "is_deleted": {"$ne": True}}, 1, 1, 0)
    _queue_post_analysis(media_id)

'''


def install(out, replace_once):
    backend = out / "backend/server.py"
    anchor = '\n\ndef _fetch_and_backfill('
    replace_once(backend, anchor, RUNTIME + anchor)
    start = '    sync = sync_db()\n    docs = list(sync.media.find(query, _BACKFILL_PROJ)'
    select = 'def _select_backfill_payload(sync, query, limit):\n    docs = list(sync.media.find(query, _BACKFILL_PROJ)'
    source = backend.read_text()
    a = source.index("def _fetch_and_backfill(")
    b = source.index(start, a)
    c = source.index("    if not payload:", b)
    projection = source[b:c].replace(start, select, 1).replace("    payload = [", "    return [", 1)
    replace_once(backend, source[a:c], projection + "\n" + source[a:b] +
                 "    sync = sync_db()\n    payload = _select_backfill_payload(sync, query, limit)\n")
    for kind, worker, workers, pace, extra in (
        ("data-config", "_ai_data_worker", "1", "2.0", ""),
        ("ai-retag", "_ai_refresh_worker if refresh_metadata else _ai_retag_worker", "4", "0.0", ", uncapped"),
    ):
        old = ('    total = min(await db.media.count_documents(q), limit)\n'
               f'    job_id = _create_backfill_job("{kind}", total, ')
        new = ('    if not 1 <= limit <= 100000:\n'
               '        raise HTTPException(status_code=400, detail="Select between 1 and 100000 files")\n'
               "    if os.environ.get('KV_DISTRIBUTED_JOBS') == '1':\n"
               f'        return await run_in_threadpool(_queue_media_selection, "{kind}", '
               f'{worker}, q, limit, {workers}, {pace}{extra}, prepare_covers=True)\n')
        replace_once(backend, old, new + old)

    for handler, signature in (
        ("process_video_media", "media_id: str, user_id: str, storage_path: str, ext: str"),
        ("process_image_media", "media_id: str, user_id: str, storage_path: str, ext: str"),
        ("process_set_media", "media_id: str, user_id: str, assets: list"),
    ):
        source = backend.read_text()
        start = source.index(f"def {handler}({signature}):")
        body = source.index('"""\n', source.index('"""', start) + 3) + 4
        anchor = source[start:body]
        replace_once(backend, anchor, anchor +
                     '    if _distributed_media_enabled():\n'
                     '        _queue_uploaded_media(media_id)\n'
                     '        return\n')
    # Media receives the prepared unit and runs the original processing body.
    for handler in ("process_video_media", "process_image_media", "process_set_media"):
        source = backend.read_text()
        start = source.index(f"def {handler}(")
        body = source.index('    if _distributed_media_enabled():', start)
        end = source.index('        return\n', body) + len('        return\n')
        replace_once(backend, source[start:end], source[start:end].replace(
            'if _distributed_media_enabled():', 'if _distributed_media_enabled() and os.environ.get("KV_PROCESSOR_ROLE", "web") == "web":'))
    for kind, path, extension in (("video", "path", "use_ext"), ("image", "path", "ext")):
        call = f'analyze_media_ai(media_id, {path}, "{kind}", {extension})'
        match = "        " + call
        replace_once(backend, match,
                     '        if os.environ.get("KV_PROCESSOR_ROLE") != "media":\n            ' + call)
    replace_once(backend,
        '            analyze_media_ai(media_id, ai_asset["storage_path"], ai_asset["media_type"], ai_asset["ext"])',
        '            if os.environ.get("KV_PROCESSOR_ROLE") != "media":\n'
        '                analyze_media_ai(media_id, ai_asset["storage_path"], ai_asset["media_type"], ai_asset["ext"])')
    replace_once(backend, '    threading.Thread(target=_run, daemon=True).start()\n    return {"ok": True, "ai_metadata_status": "queued"}',
        '    if _distributed_media_enabled():\n'
        '        await run_in_threadpool(_queue_single_data_config, media_id)\n'
        '    else:\n        threading.Thread(target=_run, daemon=True).start()\n'
        '    return {"ok": True, "ai_metadata_status": "queued"}')
    replace_once(backend,
        '    background_tasks.add_task(analyze_media_ai, media_id, m["storage_path"],\n'
        '                              m.get("media_type", "image"), ext)',
        '    if _distributed_media_enabled():\n'
        '        await run_in_threadpool(_queue_post_analysis, media_id)\n'
        '    else:\n'
        '        background_tasks.add_task(analyze_media_ai, media_id, m["storage_path"],\n'
        '                                  m.get("media_type", "image"), ext)')
    # Prepared selections enqueue a separate Media job for missing covers.
    for marker, guard in (
        ('def _ai_retag_worker(', 'if m.get("media_type") == "video" and not m.get("thumb_path"):'),
        ('def _ai_data_worker(', 'if not m.get("thumb_path"):'),
    ):
        source = backend.read_text()
        start = source.index(marker)
        i = source.index(guard, start)
        replace_once(backend, source[start:i+len(guard)],
                     source[start:i] + guard[:-1] + ' and not m.get("cover_dispatched"):')

    admin = out / "frontend/src/pages/Admin.jsx"
    replace_once(admin, 'toast.success(`${label}: processing ${data.queued} item(s) in the background…`);',
                 'toast.success(data.queued == null ? `${label}: queued for media selection…` : '
                 '`${label}: processing ${data.queued} item(s) in the background…`);')
    replace_once(admin, 'jobId: data.job_id, total: data.queued, processed: 0',
                 'jobId: data.job_id, total: data.queued ?? 0, progressState: data.queued == null ? "queued" : undefined, processed: 0')
    replace_once(admin, 'waiting_for_resources: "Waiting for resources", processing:',
                 'waiting_for_resources: "Waiting for resources", preparing: "Selecting media", processing:')
