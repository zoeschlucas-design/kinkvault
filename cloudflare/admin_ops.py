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
