"""Admin operations added Dec 9 2026, applied to the patched archive at build time.

install_models: vision model provenance, side-by-side compare on a small sample, and an
admin switch between the two already licensed vision models (Mistral Small 3.1 and the
Llama 3.2 vision fallback). Nothing here starts a backfill or rewrites existing media.
"""
import shutil


def _once(text, old, new, label):
    if text.count(old) != 1:
        raise RuntimeError(f"admin ops anchor not unique: {label} ({text.count(old)})")
    return text.replace(old, new)


def _edit(path, edits):
    text = path.read_text(encoding="utf-8")
    for old, new, label in edits:
        text = _once(text, old, new, label)
    path.write_text(text, encoding="utf-8")


WORKERS_AI_TAIL = '''

# --- Model management (admin_ops.install_models) ---
import contextvars as _kv_contextvars
VISION_CHOICES = {'mistral': VISION_MODEL, 'llama': FALLBACK_VISION_MODEL}
_VISION_STATE = {'active': 'mistral'}
_VISION_CTX = _kv_contextvars.ContextVar('kv_vision_scope', default=None)


def set_active_vision(name):
    if name in VISION_CHOICES:
        _VISION_STATE['active'] = name
    return _VISION_STATE['active']


def active_vision():
    return _VISION_STATE['active']


def vision_scope(force=None):
    """Per-call holder. asyncio.to_thread copies the context, so the worker thread sees it."""
    holder = {'force': force if force in VISION_CHOICES else None, 'last': None}
    _VISION_CTX.set(holder)
    return holder


def _vision_holder():
    holder = _VISION_CTX.get()
    return holder if isinstance(holder, dict) else {}
'''


def _patch_workers_ai(out):
    path = out / "backend" / "workers_ai.py"
    _edit(path, [
        ("""    if not fallback:
        raise error
    return generate_vision(system, prompt, images, True)""",
         """    if not fallback:
        raise error
    _vision_holder()['last'] = FALLBACK_VISION_MODEL
    return generate_vision(system, prompt, images, True)""", "explicit fallback"),
        ("""        if _usable_json(text):
            return text""",
         """        if _usable_json(text):
            _vision_holder()['last'] = VISION_MODEL
            return text""", "explicit success"),
        ("""    images = [x for x in pil_images if x is not None]
    if not images:
        raise RuntimeError('No image to analyze')
    from PIL import Image, ImageOps""",
         """    images = [x for x in pil_images if x is not None]
    if not images:
        raise RuntimeError('No image to analyze')
    _holder = _vision_holder()
    if (_holder.get('force') or _VISION_STATE['active']) == 'llama':
        _holder['last'] = FALLBACK_VISION_MODEL
        return generate_vision(system, prompt, images, True)
    from PIL import Image, ImageOps""", "explicit choice"),
    ])
    path.write_text(path.read_text(encoding="utf-8") + WORKERS_AI_TAIL, encoding="utf-8")


MODEL_ROUTES = '''

class VisionChoiceReq(BaseModel):
    active: str


class VisionCompareReq(BaseModel):
    limit: int = 3


@api_router.get("/admin/ai/vision")
async def admin_ai_vision(staff: dict = Depends(require_staff)):
    """Active vision model, the choices, and which model produced the stored AI metadata."""
    rows = await db.media.aggregate([
        {"$match": {"ai_provenance.model": {"$exists": True}, "is_deleted": {"$ne": True}}},
        {"$group": {"_id": "$ai_provenance.model", "n": {"$sum": 1}}}]).to_list(20)
    legacy = await db.media.count_documents({"ai_analyzed": True, "ai_provenance": {"$exists": False}, "is_deleted": {"$ne": True}})
    prices = {name: _price_for(model) for name, model in workers_ai.VISION_CHOICES.items()}
    return {"active": workers_ai.active_vision(), "choices": workers_ai.VISION_CHOICES,
            "provenance": sorted([{"model": r["_id"], "count": r["n"]} for r in rows], key=lambda r: -r["count"]),
            "unrecorded": legacy, "price_per_million": prices}


@api_router.put("/admin/ai/vision")
async def admin_ai_vision_set(req: VisionChoiceReq, admin: dict = Depends(require_admin)):
    if req.active not in workers_ai.VISION_CHOICES:
        raise HTTPException(status_code=400, detail="Unknown model")
    previous = workers_ai.active_vision()
    await db.settings.update_one({"_id": "vision_model"}, {"$set": {
        "active": req.active, "previous": previous, "updated_at": datetime.now(timezone.utc).isoformat(),
        "updated_by": str(admin["_id"])}}, upsert=True)
    return {"ok": True, "active": workers_ai.set_active_vision(req.active), "previous": previous}


@api_router.post("/admin/ai/compare")
async def admin_ai_compare(req: VisionCompareReq, admin: dict = Depends(require_admin)):
    """Run both vision models on a few recent public photos. Read-only: nothing is saved to media."""
    limit = max(1, min(int(req.limit or 3), 5))
    docs = await db.media.find({"media_type": "image", "is_deleted": {"$ne": True}, "is_private": {"$ne": True},
                                "hidden": {"$ne": True}, "storage_path": {"$exists": True}},
                               {"storage_path": 1, "title": 1, "thumb_path": 1, "tags": 1}).sort("created_at", -1).limit(limit).to_list(limit)

    def run():
        items = []
        calls = 0
        for d in docs:
            path = d.get("storage_path") or ""
            ext = path.rsplit(".", 1)[-1].lower() if "." in path else "jpg"
            row = {"media_id": str(d["_id"]), "title": d.get("title", ""), "thumb_path": d.get("thumb_path"), "results": {}}
            try:
                image = _pil_for_media(path, "image", ext)
            except Exception:
                image = None
            for name in workers_ai.VISION_CHOICES:
                if image is None:
                    row["results"][name] = {"error": "unreadable"}
                    continue
                holder = workers_ai.vision_scope(name)
                started = time.time()
                try:
                    result = ai_engine.analyze_media([image]) or {}
                    calls += 1
                    row["results"][name] = {"model": holder.get("last") or workers_ai.VISION_CHOICES[name],
                                            "caption": str(result.get("caption") or "")[:300],
                                            "tags": [str(t) for t in (result.get("tags") or [])][:15],
                                            "category": result.get("category"), "ms": int((time.time() - started) * 1000)}
                except Exception as error:
                    row["results"][name] = {"error": workers_ai.vision_failure(error)}
                finally:
                    workers_ai.vision_scope(None)
            items.append(row)
        return items, calls

    items, calls = await run_in_threadpool(run)
    est = 0.0
    for name, model in workers_ai.VISION_CHOICES.items():
        pin, pout = _price_for(model)
        tin, tout = _AI_EST_TOKENS.get(model, (_AI_EST_IN, _AI_EST_OUT))
        est += len(docs) * (tin / 1_000_000 * pin + tout / 1_000_000 * pout)
    if calls:
        record_ai_usage(calls)
    return {"items": items, "est_cost_usd": round(est, 4)}


@app.on_event("startup")
async def _kv_load_vision_choice():
    try:
        doc = await db.settings.find_one({"_id": "vision_model"})
        if doc:
            workers_ai.set_active_vision(doc.get("active"))
    except Exception:
        logger.warning("vision model setting not loaded")


app.include_router(api_router)
'''


def _patch_server_models(out):
    path = out / "backend" / "server.py"
    _edit(path, [
        ("""    return workers_ai.VISION_MODEL

def _price_for""",
         """    return workers_ai.VISION_CHOICES.get(workers_ai.active_vision(), workers_ai.VISION_MODEL)

def _price_for""", "active model"),
        ("""        for attempt in range(3):
            try:
                result = ai_engine.analyze_media(frames)
                break""",
         """        for attempt in range(3):
            try:
                _vision_holder = workers_ai.vision_scope(None)
                result = ai_engine.analyze_media(frames)
                break""", "analyze scope"),
        ("""        if "title" in update["$set"]:
            title = update["$set"]["title"]""",
         """        update["$set"]["ai_provenance"] = {"model": _vision_holder.get("last") or _ai_active_model(),
                                           "prompt": "vision-v1", "at": datetime.now(timezone.utc).isoformat()}
        if "title" in update["$set"]:
            title = update["$set"]["title"]""", "provenance"),
        ("\napp.include_router(api_router)\n", MODEL_ROUTES, "routes"),
    ])


def _patch_admin_ui(out, root):
    shutil.copy(root / "frontend" / "src" / "components" / "AdminOps.jsx", out / "frontend" / "src" / "components" / "AdminOps.jsx")
    path = out / "frontend" / "src" / "pages" / "Admin.jsx"
    text = path.read_text(encoding="utf-8")
    text = 'import { AiModelsPanel } from "../components/AdminOps";\n' + text
    text = _once(text, '      {tab === "ksi" && <KsiPanel />}\n',
                 '      {tab === "ksi" && <><AiModelsPanel /><KsiPanel /></>}\n', "ksi tab")
    path.write_text(text, encoding="utf-8")


def install_models(out, root):
    _patch_workers_ai(out)
    _patch_server_models(out)
    _patch_admin_ui(out, root)


SCENE_ROUTES = '''

_SCENES = {"enabled": False}
_SCENE_SYSTEM = ("You describe keyframes from a video in an 18+ adult archive so members can search it. "
                 "Describe only what is clearly visible in each panel: people, clothing, gear, setting and action. "
                 "Never guess identities. Return JSON only.")
_SCENE_PROMPT = ("The image is a grid of keyframes from one video, in time order (left to right, top to bottom). "
                 'Return {"scenes": [{"panel": 1, "caption": "one short sentence"}]} with one entry per panel.')
SCENE_FRAMES = 4


def _scene_estimate(videos):
    model = _ai_active_model()
    pin, pout = _price_for(model)
    tin, tout = _AI_EST_TOKENS.get(model, (_AI_EST_IN, _AI_EST_OUT))
    per_call = (tin * 1.5) / 1_000_000 * pin + (tout * 1.5) / 1_000_000 * pout
    return {"videos": videos, "calls": videos, "est_cost_usd": round(videos * per_call, 2), "model": model,
            "frames_per_video": SCENE_FRAMES}


def _video_scene_pass(media_id, frames, force=False, raise_errors=False):
    """Opt-in: one vision call on a 4-keyframe sheet; stores short scene captions. Best effort,
    unless raise_errors (the backfill job, which retries). Returns True when scenes were stored."""
    if not (force or _SCENES["enabled"]) or len(frames or []) < 2:
        return False
    try:
        step = max(1, len(frames) // SCENE_FRAMES)
        picked = [f for f in frames[::step] if f is not None][:SCENE_FRAMES]
        holder = workers_ai.vision_scope(None)
        text = workers_ai.generate_vision_explicit(_SCENE_SYSTEM, _SCENE_PROMPT, picked)
        record_ai_usage(1)
        start, end = text.find("{"), text.rfind("}")
        data = json.loads(text[start:end + 1]) if start != -1 and end > start else {}
        scenes = []
        for i, row in enumerate((data.get("scenes") or [])[:SCENE_FRAMES]):
            cap = str((row or {}).get("caption") or "").strip()[:200] if isinstance(row, dict) else ""
            if cap:
                scenes.append({"index": i, "caption": cap})
        if scenes:
            sync_db().media.update_one({"_id": ObjectId(media_id)}, {"$set": {
                "video_scenes": scenes, "video_scenes_provenance": {
                    "model": holder.get("last") or _ai_active_model(), "prompt": "scenes-v1",
                    "at": datetime.now(timezone.utc).isoformat()}}})
            return True
        return False
    except Exception as error:
        if raise_errors:
            raise
        logger.warning(f"video scene pass skipped: {type(error).__name__}")
        return False


class ScenesReq(BaseModel):
    enabled: bool


@api_router.get("/admin/ai/scenes")
async def admin_ai_scenes(staff: dict = Depends(require_staff)):
    base = {"media_type": "video", "is_deleted": {"$ne": True}}
    total = await db.media.count_documents(base)
    done = await db.media.count_documents({**base, "video_scenes.0": {"$exists": True}})
    job = await db.backfill_jobs.find_one({"kind": "scenes"}, {"_id": 0, "job_id": 1, "status": 1, "cancel": 1},
                                          sort=[("created_at", -1)])
    return {"enabled": _SCENES["enabled"], "videos": total, "with_scenes": done,
            "backfill_estimate": _scene_estimate(max(0, total - done)), "backfill_started": bool(job),
            "job": job}


# --- Scene backfill for existing videos (KV-014). Never starts on its own: an admin presses Start.
SCENE_BACKFILL_PACE = 3.0   # seconds between videos, one at a time (rate limit)
_SCENE_BACKFILL_PROJ = {"storage_path": 1, "title": 1, "media_type": 1}


def _scene_backfill_query():
    return {"media_type": "video", "is_deleted": {"$ne": True}, "storage_path": {"$nin": [None, ""]},
            "video_scenes.0": {"$exists": False}}


def _scene_backfill_worker(m):
    """One existing video: 4 keyframes, one vision call. Already captioned or deleted videos are
    skipped, so Resume and a second run never pay twice."""
    doc = sync_db().media.find_one({"_id": ObjectId(m["id"])}, {"is_deleted": 1, "video_scenes": 1, "storage_path": 1})
    if not doc or doc.get("is_deleted") or doc.get("storage_path") != m.get("storage_path"):
        return _PERM + "video removed or replaced"
    if doc.get("video_scenes"):
        return True
    if not object_exists(m["storage_path"]):
        return _PERM + "original file missing in storage"
    if not workers_ai.enabled():
        return "Workers AI binding unavailable"
    ext = m["storage_path"].rsplit(".", 1)[-1].lower()
    frames = _video_frames(m["storage_path"], ext, SCENE_FRAMES)
    if len(frames) < 2:
        return _PERM + "could not read enough frames"
    if _video_scene_pass(m["id"], frames, force=True, raise_errors=True):
        return True
    return "model returned no scenes"


@api_router.post("/admin/ai/scenes/backfill")
async def admin_ai_scenes_backfill(admin: dict = Depends(require_admin), dry_run: bool = False):
    """Caption existing videos that have no scenes yet. dry_run returns the count and estimate only.
    Uses the shared job runner: progress, Stop, Resume, retries, dead letter and the cost cap."""
    running = await db.backfill_jobs.find_one({"kind": "scenes", "status": {"$in": ["running", "retrying"]},
                                               "cancel": {"$ne": True}}, {"job_id": 1})
    docs = await db.media.find(_scene_backfill_query(), _SCENE_BACKFILL_PROJ).sort("_id", -1).to_list(200000)
    estimate = _scene_estimate(len(docs))
    if dry_run:
        return {"ok": True, "matched": len(docs), "estimate": estimate, "running_job_id": (running or {}).get("job_id")}
    if running:
        raise HTTPException(status_code=409, detail="A scene backfill is already running. Stop it first.")
    if not workers_ai.enabled():
        raise HTTPException(status_code=503, detail="Workers AI is not configured.")
    job_id = _create_backfill_job("scenes", len(docs), "sequential")
    await db.backfill_jobs.update_one({"job_id": job_id}, {"$set": {"estimate_usd": estimate["est_cost_usd"]}})
    payload = [{"id": str(m["_id"]), "storage_path": m["storage_path"], "title": m.get("title"),
                "media_type": "video"} for m in docs]
    if payload:
        threading.Thread(target=_run_backfill, args=(job_id, payload, _scene_backfill_worker, 1, SCENE_BACKFILL_PACE, True),
                         daemon=True).start()
    return {"ok": True, "queued": len(payload), "job_id": job_id, "estimate": estimate}


@api_router.put("/admin/ai/scenes")
async def admin_ai_scenes_set(req: ScenesReq, admin: dict = Depends(require_admin)):
    await db.settings.update_one({"_id": "video_scenes"}, {"$set": {
        "enabled": bool(req.enabled), "updated_at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
    _SCENES["enabled"] = bool(req.enabled)
    return {"ok": True, "enabled": _SCENES["enabled"]}


@app.on_event("startup")
async def _kv_load_scene_setting():
    try:
        doc = await db.settings.find_one({"_id": "video_scenes"})
        _SCENES["enabled"] = bool(doc and doc.get("enabled"))
    except Exception:
        logger.warning("video scene setting not loaded")


app.include_router(api_router)
'''


def install_scenes(out, root):
    path = out / "backend" / "server.py"
    _edit(path, [
        ("""        if "title" in update["$set"]:
            title = update["$set"]["title"]""",
         """        if media_type == "video":
            _video_scene_pass(media_id, frames)
        if "title" in update["$set"]:
            title = update["$set"]["title"]""", "scene hook"),
        ("\napp.include_router(api_router)\n", SCENE_ROUTES, "scene routes"),
    ])
    admin = out / "frontend" / "src" / "pages" / "Admin.jsx"
    _edit(admin, [
        ('import { AiModelsPanel } from "../components/AdminOps";\n',
         'import { AiModelsPanel, VideoScenesPanel } from "../components/AdminOps";\n', "scene import"),
        ('<><AiModelsPanel /><KsiPanel /></>', '<><AiModelsPanel /><VideoScenesPanel /><KsiPanel /></>', "scene panel"),
    ])



DASH_ROUTES = '''

@api_router.get("/admin/ksi/latency")
async def admin_ksi_latency(staff: dict = Depends(require_staff)):
    """Search timings kept in memory since the container started. Numbers only."""
    return ksi_query.latency_summary()


@api_router.get("/admin/integrity-summary")
async def admin_integrity_summary(staff: dict = Depends(require_staff)):
    """Cheap read-only counts for the admin dashboard. No ids, no member data."""
    live = {"is_deleted": {"$ne": True}}
    no_file = await db.media.count_documents({**live, "storage_path": {"$in": [None, ""]}})
    no_thumb = await db.media.count_documents({**live, "thumb_path": {"$exists": False}})
    ai_failed = await db.media.count_documents({**live, "ai_metadata_status": {"$in": ["failed", "unreadable"]}})
    total = await db.media.count_documents(live)
    return {"media": total, "missing_file": no_file, "missing_thumbnail": no_thumb, "ai_failed_or_unreadable": ai_failed}


app.include_router(api_router)
'''


def install_dashboard(out, root):
    _edit(out / "backend" / "server.py", [("\napp.include_router(api_router)\n", DASH_ROUTES, "dashboard routes")])
    admin = out / "frontend" / "src" / "pages" / "Admin.jsx"
    _edit(admin, [
        ('import { AiModelsPanel, VideoScenesPanel } from "../components/AdminOps";\n',
         'import { AiModelsPanel, VideoScenesPanel, AdminDashboard } from "../components/AdminOps";\n', "dash import"),
        ('      {tab === "overview" && <Overview stats={stats} />}\n',
         '      {tab === "overview" && <><AdminDashboard /><Overview stats={stats} /></>}\n', "dash panel"),
    ])

