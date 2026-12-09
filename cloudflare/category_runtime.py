"""Expand the media category list from 24 to 48 and add the admin "Re-sort categories" job.

Installed into the generated production artifact by cloudflare_build.py. The category
list and matcher live in cloudflare/category_sort.py, which is copied into the backend.
"""
import shutil

OLD_CATEGORIES = '''CATEGORIES = [
    "Leather & Gear", "Latex & Rubber", "Neoprene & Wetsuit", "BDSM & Bondage",
    "Rope & Shibari", "Impact & Discipline", "Uniforms & Roleplay",
    "Sportswear & Gym", "Wrestling & Grappling", "Underwear & Jockstraps",
    "Chastity & CBT", "Pup Play & Petplay", "Feet, Socks & Boots", "Watersports",
    "Fisting & Stretching", "Muscle & Worship", "Bears & Daddies",
    "Twinks & Otters", "Group & Orgy", "Solo & JO", "Outdoor & Public",
    "Cruising & Gloryhole", "Domination & Submission", "Bareback & Breeding",
]
'''

NEW_CATEGORIES = '''from category_sort import CATEGORIES, match_category  # 48 categories, one source
'''

OLD_FUZZY = '''    category = parsed.get("category")
    if category not in CATEGORIES:
        # best-effort match
        cl = str(category or "").lower()
        category = next((c for c in CATEGORIES if c.lower() in cl or cl in c.lower()), None)
'''
NEW_FUZZY = '''    category = match_category(parsed.get("category"))
'''

MARKER = "# ---- KSI (KinkVault Semantic Index)"

RESORT_RUNTIME = r'''
# ---- Category re-sort (48 categories) ----
CATEGORY_RESORT_BATCH = 20
# @cf/meta/llama-3.1-8b-instruct-fp8-fast list price, USD per 1M tokens.
CATEGORY_RESORT_PRICE = (0.045, 0.384)
CATEGORY_RESORT_MODEL = "@cf/meta/llama-3.1-8b-instruct-fp8-fast"
CATEGORY_RESORT_SYSTEM = (
    "You sort posts in an adult gay men's kink and fetish media library into categories. "
    "Use only the post's existing title, caption and tags. Return only JSON."
)


def _category_resort_prompt(items):
    from category_sort import CATEGORIES
    lines = []
    for i, m in enumerate(items, 1):
        tags = ", ".join(str(t) for t in (m.get("tags") or [])[:15])
        lines.append(f"{i}. title: {(m.get('title') or '')[:120]} | caption: {(m.get('ai_caption') or m.get('description') or '')[:300]} | tags: {tags[:300]}")
    return (
        "Assign each post below exactly one category. Choose the single most specific category that fits "
        "from exactly this list:\n[" + ", ".join(CATEGORIES) + "]\n"
        "For example, work gear or hi-vis is Work Gear & Hi-Vis, not Uniforms & Roleplay. Use Uniforms & Roleplay "
        "only when the post is a uniform or roleplay and no more specific category fits. If nothing fits, use null.\n"
        "Respond with ONLY compact JSON of the shape {\"categories\": [{\"n\": 1, \"category\": \"...\"}]} with exactly one entry per post, using the post number n.\n\n"
        + "\n".join(lines)
    )


def _category_resort_text(prompt):
    """Call the cheap text model (kind text_fast) through the authenticated bridge."""
    import os
    import requests
    payload = {"messages": [{"role": "system", "content": CATEGORY_RESORT_SYSTEM + "\nReturn valid JSON only."},
                            {"role": "user", "content": prompt}],
               "max_tokens": 1200, "temperature": 0.1}
    r = requests.post(os.environ["KV_BRIDGE_URL"].rstrip("/") + "/__internal/ai",
                      headers={"Authorization": "Bearer " + os.environ["KV_BRIDGE_TOKEN"]},
                      json={"kind": "text_fast", "input": payload}, timeout=(15, 180), allow_redirects=False)
    if not r.ok:
        raise RuntimeError("Workers AI HTTP " + str(r.status_code))
    result = r.json().get("result")
    if isinstance(result, dict):
        if isinstance(result.get("response"), str):
            return result["response"]
        if result.get("response") is not None:
            return json.dumps(result["response"])
        choices = result.get("choices")
        if isinstance(choices, list) and choices:
            content = (choices[0].get("message") or {}).get("content")
            if isinstance(content, str):
                return content
    raise RuntimeError("Workers AI returned no text")


def _category_resort_parse(text, count):
    """Numbered answers {n, category}. Returns a list of length count, None where missing."""
    from category_sort import match_category
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start:end + 1]) if start != -1 and end > start else {}
    except ValueError:
        data = {}
    answers = data.get("categories") if isinstance(data, dict) else None
    out = [None] * count
    if not isinstance(answers, list):
        return out
    numbered = [a for a in answers if isinstance(a, dict) and str(a.get("n", "")).strip().isdigit()]
    if numbered:
        for a in numbered:
            n = int(str(a["n"]).strip())
            if 1 <= n <= count:
                out[n - 1] = match_category(a.get("category"))
    elif len(answers) == count:
        # Unnumbered list only trusted when it lines up one-to-one with the batch.
        for i, a in enumerate(answers):
            out[i] = match_category(a.get("category") if isinstance(a, dict) else a)
    return out


def _category_resort_classify(items):
    """One text-model call for a batch. Returns a list of categories (or None) per item."""
    return _category_resort_parse(_category_resort_text(_category_resort_prompt(items)), len(items))


def _category_resort_apply(sync, m, new_category):
    """Change only the category. The first category a post had is kept in category_previous."""
    from category_sort import CATEGORIES
    if not new_category or new_category not in CATEGORIES or new_category == m.get("category"):
        return False
    update = {"$set": {"category": new_category}}
    if "category_previous" not in m:
        update["$set"]["category_previous"] = m.get("category")
    res = sync.media.update_one({"_id": m["_id"], "category": m.get("category")}, update)
    return bool(res.modified_count)


def _category_resort_query():
    return {"is_deleted": {"$ne": True}}


def _category_resort_estimate(count, chars):
    batches = max(1, -(-count // CATEGORY_RESORT_BATCH)) if count else 0
    fixed_tokens = 120 + sum(len(c) for c in __import__("category_sort").CATEGORIES) // 4 + 120
    tokens_in = batches * fixed_tokens + chars // 3.5
    tokens_out = batches * 12 + count * 8
    cost = tokens_in * CATEGORY_RESORT_PRICE[0] / 1e6 + tokens_out * CATEGORY_RESORT_PRICE[1] / 1e6
    return round(cost * 1.25, 4)  # 25% margin


def _run_category_resort(job_id, batches):
    import time as _t
    sync = sync_db()
    changed = unchanged = 0
    try:
        for batch in batches:
            if _job_cancelled(sync, job_id):
                break
            try:
                results = _category_resort_classify(batch)
                failed = 0
            except Exception as error:
                logger.warning("Category re-sort batch failed: %s", type(error).__name__)
                results = [None] * len(batch)
                failed = len(batch)
            batch_changed = 0
            if not failed:
                for m, new_category in zip(batch, results):
                    if _category_resort_apply(sync, m, new_category):
                        batch_changed += 1
            changed += batch_changed
            unchanged += 0 if failed else len(batch) - batch_changed
            sync.backfill_jobs.update_one({"job_id": job_id}, {
                "$inc": {"processed": len(batch), "failed": failed, "changed": batch_changed},
                "$set": {"updated_at": datetime.now(timezone.utc)}})
            _t.sleep(0.3)
    finally:
        final = "stopped" if _job_cancelled(sync, job_id) else "done"
        sync.backfill_jobs.update_one({"job_id": job_id}, {"$set": {
            "status": final, "updated_at": datetime.now(timezone.utc)}})


CATEGORY_RESORT_PROJ = {"title": 1, "ai_caption": 1, "description": 1, "tags": 1, "category": 1,
                        "category_previous": 1, "is_private": 1}


def _category_resort_has_text(m):
    if m.get("ai_caption") or m.get("description") or m.get("tags"):
        return True
    return not _is_generic_title(m.get("title") or "")


def _category_resort_chars(m):
    return len(m.get("title") or "") + len(m.get("ai_caption") or m.get("description") or "") + \
        sum(len(str(t)) for t in (m.get("tags") or [])[:15]) + 40


@api_router.post("/admin/category-resort")
async def admin_category_resort(admin: dict = Depends(require_admin), dry_run: bool = False):
    """Re-pick the category of every post (public and private) from its existing title,
    caption and tags with the cheap Workers AI text model. No image calls."""
    running = await db.backfill_jobs.find_one({"kind": "categoryresort", "status": "running", "cancel": {"$ne": True}})
    docs = await db.media.find(_category_resort_query(), CATEGORY_RESORT_PROJ).sort("_id", 1).to_list(100000)
    # Posts with no usable text are left as they are and never sent to the model.
    docs = [m for m in docs if _category_resort_has_text(m)]
    chars = sum(_category_resort_chars(m) for m in docs)
    with_text = len(docs)
    estimate = _category_resort_estimate(len(docs), chars)
    private = sum(1 for m in docs if m.get("is_private"))
    if dry_run:
        return {"ok": True, "matched": len(docs), "with_text": with_text, "private": private, "estimated_cost_usd": estimate,
                "model": CATEGORY_RESORT_MODEL, "running_job_id": (running or {}).get("job_id")}
    if running:
        raise HTTPException(status_code=409, detail="A category re-sort is already running. Stop it first.")
    if not workers_ai.enabled():
        raise HTTPException(status_code=503, detail="Workers AI is not configured.")
    job_id = _create_backfill_job("categoryresort", len(docs), "batched")
    batches = [docs[i:i + CATEGORY_RESORT_BATCH] for i in range(0, len(docs), CATEGORY_RESORT_BATCH)]
    if batches:
        threading.Thread(target=_run_category_resort, args=(job_id, batches), daemon=True).start()
    return {"ok": True, "queued": len(docs), "job_id": job_id, "estimated_cost_usd": estimate}


@api_router.post("/admin/category-resort/revert")
async def admin_category_resort_revert(admin: dict = Depends(require_admin)):
    """Put back the category each re-sorted post had before the re-sort."""
    restored = 0
    async for m in db.media.find({"category_previous": {"$exists": True}}, {"category_previous": 1}):
        prev = m.get("category_previous")
        op = {"$unset": {"category_previous": ""}}
        if prev is None:
            op["$unset"]["category"] = ""
        else:
            op["$set"] = {"category": prev}
        res = await db.media.update_one({"_id": m["_id"]}, op)
        restored += res.modified_count
    return {"ok": True, "restored": restored}


@api_router.get("/admin/category-resort/breakdown")
async def admin_category_resort_breakdown(admin: dict = Depends(require_admin)):
    rows = await db.media.aggregate([
        {"$match": {"is_deleted": {"$ne": True}}},
        {"$group": {"_id": "$category", "n": {"$sum": 1}}}, {"$sort": {"n": -1}}]).to_list(200)
    resorted = await db.media.count_documents({"category_previous": {"$exists": True}})
    return {"categories": [{"name": r["_id"], "count": r["n"]} for r in rows], "resorted": resorted}

'''


def _once(source, old, new, label):
    if source.count(old) != 1:
        raise RuntimeError(f"Category patch target changed: {label} ({source.count(old)} matches)")
    return source.replace(old, new, 1)


def patch_engine(engine):
    engine = _once(engine, OLD_CATEGORIES, NEW_CATEGORIES, "category list")
    return _once(engine, OLD_FUZZY, NEW_FUZZY, "fuzzy match")


def patch_admin(admin_text):
    admin_text = _once(admin_text, 'import PixelatedCleanup from "../components/PixelatedCleanup";\n',
                       'import PixelatedCleanup from "../components/PixelatedCleanup";\n'
                       'import CategoryResort from "../components/CategoryResort";\n', "admin import")
    return _once(admin_text, "      <PixelatedCleanup />\n", "      <PixelatedCleanup />\n      <CategoryResort />\n", "admin slot")


BRIDGE_OLD = "const models={text:'@cf/meta/llama-3.1-8b-instruct-fp8',"
# The plain fp8 text model was deprecated by Cloudflare (HTTP 410 on 2026-12-09), so the
# shared "text" kind (stories, search, chat) moves to fp8-fast as well.
BRIDGE_NEW = "const models={text_fast:'@cf/meta/llama-3.1-8b-instruct-fp8-fast',text:'@cf/meta/llama-3.1-8b-instruct-fp8-fast',"


def install_category_runtime(root, out):
    backend = out / "backend"
    shutil.copy(root / "cloudflare" / "category_sort.py", backend / "category_sort.py")
    engine_path = backend / "ai_engine.py"
    engine_path.write_text(patch_engine(engine_path.read_text(encoding="utf-8")), encoding="utf-8")
    server_path = backend / "server.py"
    server = server_path.read_text(encoding="utf-8")
    server_path.write_text(_once(server, MARKER, RESORT_RUNTIME + MARKER, "server marker"), encoding="utf-8")
    features_path = backend / "ai_features.py"
    features = features_path.read_text(encoding="utf-8")
    features_path.write_text(_once(
        features,
        'cat = parsed.get("category") if parsed.get("category") in ai_engine.CATEGORIES else None',
        'cat = ai_engine.match_category(parsed.get("category"))', "search category match"), encoding="utf-8")
    bridge = out / "bridge.mjs"
    bridge.write_text(_once(bridge.read_text(encoding="utf-8"), BRIDGE_OLD, BRIDGE_NEW, "bridge text_fast kind"), encoding="utf-8")
    workers = backend / "workers_ai.py"
    workers.write_text(_once(workers.read_text(encoding="utf-8"),
                             "TEXT_MODEL='@cf/meta/llama-3.1-8b-instruct-fp8'\n",
                             "TEXT_MODEL='@cf/meta/llama-3.1-8b-instruct-fp8-fast'\n", "workers_ai text model"), encoding="utf-8")
    shutil.copy(root / "frontend" / "src" / "components" / "CategoryResort.jsx",
                out / "frontend" / "src" / "components" / "CategoryResort.jsx")
    admin = out / "frontend" / "src" / "pages" / "Admin.jsx"
    admin.write_text(patch_admin(admin.read_text(encoding="utf-8")), encoding="utf-8")
