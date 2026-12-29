"""Remove the legacy database runtime from the generated production artifact."""

import json
import re


GROUNDED_PROMPT = '''_SYSTEM = (
    "You are a precise visual tagger for an adult gay men's kink and fetish media library. "
    "All members are verified adults (18+) and explicit content is expected. Describe only what is "
    "clearly visible, in direct adult terms: nudity, body parts, underwear, socks and footwear, gear, "
    "and any act or position you can see. Do not soften or omit explicit details that are visible, "
    "and never invent ones that are not. Return only JSON."
)


import contextvars
TITLE_HINT = contextvars.ContextVar("title_hint", default=None)


def set_title_hint(hint):
    TITLE_HINT.set(hint if isinstance(hint, str) and hint.strip() else None)


def _hint_line() -> str:
    hint = TITLE_HINT.get()
    if not hint:
        return ""
    return ("\\nThe source filename suggests this post is titled \\"" + hint + "\\". Use that as the title when it fits "
            "what is visible; never copy codes or numbers from filenames.")


def _build_prompt() -> str:
    cats = ", ".join(CATEGORIES)
    return (
        "Look at the image and respond with ONLY compact minified JSON, no markdown, of the exact shape:\\n"
        '{"watermark": null, "visible": ["..."], "act": "...", "caption": "...", "title": "...", "tags": ["..."], "category": null}\\n'
        "- watermark: inspect the corners and edges for a studio or publisher mark. Transcribe readable text or a visible studio domain exactly as shown. Use null for absent or unreadable marks and clothing branding. Never infer from the scene or filename.\\n"
        "- visible: every clearly visible element in plain words: each person, exposed body parts "
        "(for example bare butt, chest, genitals), clothing and underwear (say when it is pulled down, "
        "open or removed), socks and footwear, gear, props, setting, and the act or position taking place "
        "(for example spanking, over the knee, kneeling, bound). When an act is taking place, name the "
        "act itself in visible, for example spanking when a man is held over a knee and his bare butt is "
        "exposed, bondage, wrestling or oral.\\n"
        "- act: the sex act or kink act visibly taking place, in one or two words (for example spanking, "
        "bondage, wrestling, oral), or none when no act is shown.\\n"
        "- caption: one direct, factual sentence naming the act, the people and their exposed body parts, "
        "using the explicit terms from visible.\\n"
        "- title: 3-7 words in Title Case with an editorial emphasis on distinctive visible gear, colors and styling, using only words from "
        "visible or caption.\\n"
        "- tags: up to 12 short lowercase tags taken from visible. Prioritize specific visible gear, materials, garment cuts, colors, hardware and sports or uniform styles over generic labels. Distinguish leather, latex, rubber and neoprene only when visually supported. No guesses about things not shown. "
        "Never turn category names into tags.\\n"
        f"- category: the single most specific category that plainly applies, from [{cats}], otherwise null. "
        "Pick the narrowest fit: for example work gear or hi-vis is Work Gear & Hi-Vis, a firefighter is "
        "Firefighter & Turnout Gear, and a police or military uniform is Police & Security or Military & Tactical. "
        "Use Uniforms & Roleplay only when the post shows a uniform or roleplay and no more specific category fits.\\n"
        "Return JSON only." + _hint_line()
    )


'''


UNTITLED_PATTERN = (
    '    r"^[^\\s/]+\\.(?:jpe?g|png|heic|heif|gif|webp|bmp|tiff?|mp4|mov|m4v|avi|wmv|mkv|webm|3gp)$",\n'
)

UNTITLED_BACKFILL = '''@api_router.post("/admin/backfill-untitled")
async def admin_backfill_untitled(staff: dict = Depends(require_staff), dry_run: bool = False,
                                  limit: int = 100000):
    """Name posts that have no real title. Posts with a member-written title are skipped
    entirely, including their tags. One file at a time with the shared job controls."""
    cursor = db.media.find({"is_deleted": {"$ne": True}}, _BACKFILL_PROJ).sort("_id", -1)
    docs = [m async for m in cursor if _is_generic_title(m.get("title") or "") or is_raw_filename_title(m.get("title") or "")][:max(0, limit)]
    if dry_run:
        return {"ok": True, "matched": len(docs)}
    job_id = _create_backfill_job("untitled", len(docs), "sequential")
    payload = [{"id": str(m["_id"]), "author_id": m.get("author_id"),
                "storage_path": m["storage_path"], "title": m.get("title"),
                "thumb_path": m.get("thumb_path"), "ai_analyzed": m.get("ai_analyzed"),
                "media_type": m.get("media_type", "image")} for m in docs if m.get("storage_path")]
    if payload:
        threading.Thread(target=_run_backfill, args=(job_id, payload, _ai_data_worker, 1, 2.0, True),
                         daemon=True).start()
    return {"ok": True, "queued": len(payload), "job_id": job_id}


'''

PIXEL_CLEANUP = '''PIXEL_SCRAPE_SOURCES = ("url_import", "page_import", "discord_import", "gdrive_import", "seedr_import")
PIXEL_PROJ = {"storage_path": 1, "title": 1, "tags": 1, "ai_caption": 1, "thumb_path": 1, "content_type": 1,
              "author_id": 1, "author_username": 1, "media_type": 1, "is_set": 1, "asset_count": 1,
              "source": 1, "created_at": 1}


def _pixel_candidate_query():
    """Images that are PNG by extension or content type. Magic bytes are checked when scored."""
    return {"is_deleted": {"$ne": True}, "media_type": {"$ne": "video"}, "is_set": {"$ne": True},
            "$or": [{"storage_path": {"$regex": "[.]png$", "$options": "i"}}, {"content_type": "image/png"}]}


def _pixel_worker(m):
    import pixel_scan
    with open(ensure_cached(m["storage_path"]), "rb") as f:
        raw = f.read()
    res = pixel_scan.score_image(raw)
    if res["score"] < pixel_scan.MIN_REPORTED:
        return True
    sync = sync_db()
    sync.pixel_scan_results.update_one({"job_id": m["job_id"], "media_id": m["id"]}, {"$set": {
        "job_id": m["job_id"], "media_id": m["id"], "score": res["score"], "confidence": res["confidence"],
        "reasons": res["reasons"], "width": res["width"], "height": res["height"], "format": res["format"],
        "hint": pixel_scan.title_hint(m.get("title"), m.get("tags"), m.get("ai_caption")),
        "title": m.get("title") or "", "storage_path": m["storage_path"], "thumb_path": m.get("thumb_path"),
        "author_username": m.get("author_username"), "source": m.get("source"),
        "created_at": m.get("created_at")}}, upsert=True)
    return True


@api_router.post("/admin/pixel-scan")
async def admin_pixel_scan(admin: dict = Depends(require_admin), dry_run: bool = False):
    """Read-only scan of PNG posts for pixelated or tiny scrape junk. Deletes nothing."""
    docs = await db.media.find(_pixel_candidate_query(), PIXEL_PROJ).sort("_id", -1).to_list(20000)
    docs = [m for m in docs if m.get("storage_path")]
    if dry_run:
        return {"ok": True, "candidates": len(docs)}
    job_id = _create_backfill_job("pixelscan", len(docs), "sequential")
    payload = [{"id": str(m["_id"]), "job_id": job_id, "storage_path": m["storage_path"],
                "title": m.get("title"), "tags": m.get("tags"), "ai_caption": m.get("ai_caption"),
                "thumb_path": m.get("thumb_path"), "author_username": m.get("author_username"),
                "source": m.get("source"), "created_at": m.get("created_at"), "media_type": "image"}
               for m in docs]
    if payload:
        threading.Thread(target=_run_backfill, args=(job_id, payload, _pixel_worker, 2, 0.0, False),
                         daemon=True).start()
    return {"ok": True, "queued": len(payload), "job_id": job_id}


@api_router.get("/admin/pixel-scan/{job_id}")
async def admin_pixel_scan_results(job_id: str, admin: dict = Depends(require_admin)):
    rows = await db.pixel_scan_results.find({"job_id": job_id}, {"_id": 0}).sort("score", -1).to_list(5000)
    live = set()
    oids = [ObjectId(r["media_id"]) for r in rows if ObjectId.is_valid(r["media_id"])]
    if oids:
        async for d in db.media.find({"_id": {"$in": oids}, "is_deleted": {"$ne": True}}, {"_id": 1}):
            live.add(str(d["_id"]))
    items = []
    for r in rows:
        if r["media_id"] not in live:
            continue
        scraped = r.get("source") in PIXEL_SCRAPE_SOURCES
        thumb = r.get("thumb_path")
        items.append({"id": r["media_id"], "title": r.get("title") or "Untitled", "score": r["score"],
                      "confidence": r["confidence"], "reasons": r.get("reasons") or [],
                      "width": r.get("width"), "height": r.get("height"), "hint": r.get("hint") or [],
                      "author_username": r.get("author_username"), "scraped": scraped,
                      "url": "/api/files/" + r["storage_path"],
                      "thumb_url": ("/api/files/" + thumb) if thumb else None,
                      "created_at": r.get("created_at").isoformat() if isinstance(r.get("created_at"), datetime) else r.get("created_at")})
    items.sort(key=lambda i: (-i["score"], not i["scraped"]))
    return {"ok": True, "count": len(items), "items": items}


class PixelDeleteReq(BaseModel):
    job_id: str
    ids: List[str]


def _pixel_delete_worker(m):
    sync = sync_db()
    now = datetime.now(timezone.utc)
    # Soft delete only, like the existing admin delete. The stored file is kept so the
    # post can be restored from the audit record.
    sync.media.update_one({"_id": ObjectId(m["id"])}, {"$set": {
        "is_deleted": True, "deleted_at": now, "deleted_by_cleanup": m["audit_id"]}})
    sync.notifications.delete_many({"media_id": m["id"], "type": {"$in": ["tag", "mention"]}})
    sync.pixel_cleanup_audit.update_one({"audit_id": m["audit_id"]}, {"$addToSet": {"deleted_ids": m["id"]}})
    return True


@api_router.post("/admin/pixel-delete")
async def admin_pixel_delete(req: PixelDeleteReq, admin: dict = Depends(require_admin)):
    """Delete only what the admin ticked, and only posts found by the given scan."""
    wanted = [i for i in dict.fromkeys(req.ids or []) if ObjectId.is_valid(i)]
    if not wanted:
        return {"ok": True, "queued": 0}
    rows = await db.pixel_scan_results.find({"job_id": req.job_id, "media_id": {"$in": wanted}}, {"_id": 0}).to_list(len(wanted))
    if not rows:
        raise HTTPException(status_code=404, detail="Run the scan again; these results are not from this scan")
    audit_id = uuid.uuid4().hex
    await db.pixel_cleanup_audit.insert_one({
        "audit_id": audit_id, "scan_job_id": req.job_id, "admin_id": str(admin["_id"]),
        "admin_username": admin.get("username"), "created_at": datetime.now(timezone.utc),
        "ids": [r["media_id"] for r in rows], "deleted_ids": [],
        "items": [{"id": r["media_id"], "title": r.get("title"), "storage_path": r.get("storage_path"),
                   "score": r.get("score"), "confidence": r.get("confidence")} for r in rows]})
    job_id = _create_backfill_job("pixeldelete", len(rows), "sequential")
    payload = [{"id": r["media_id"], "audit_id": audit_id, "title": r.get("title"), "media_type": "image"} for r in rows]
    threading.Thread(target=_run_backfill, args=(job_id, payload, _pixel_delete_worker, 1, 0.0, False),
                     daemon=True).start()
    return {"ok": True, "queued": len(payload), "job_id": job_id, "audit_id": audit_id}


'''

EXPLICIT_VISION = '''

def _chat_text(result):
    if isinstance(result, dict):
        text = result.get('response')
        if isinstance(text, str):
            return text
        choices = result.get('choices')
        if isinstance(choices, list) and choices:
            content = (choices[0].get('message') or {}).get('content')
            if isinstance(content, str):
                return content
    raise RuntimeError('Workers AI returned no text')


def _usable_json(text):
    import json
    start, end = text.find('{'), text.rfind('}')
    if start == -1 or end <= start:
        return False
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return False
    return isinstance(data, dict) and bool(data.get('caption') or data.get('tags'))


def generate_vision_explicit(system, prompt, pil_images, fallback=True):
    """Tagging model: Mistral Small 3.1 through the bridge, which answers explicit adult
    prompts. A failure, refusal or unusable reply falls back to the already licensed Llama
    vision model unless fallback is False (the admin test)."""
    images = [x for x in pil_images if x is not None]
    if not images:
        raise RuntimeError('No image to analyze')
    from PIL import Image, ImageOps
    if len(images) == 1:
        sheet = ImageOps.exif_transpose(images[0]).convert('RGB')
        sheet.thumbnail((768, 768))
    else:
        images = images[:9]
        cols = min(len(images), 3)
        rows = (len(images) + cols - 1) // cols
        sheet = Image.new('RGB', (cols * 384, rows * 384), 'white')
        for i, im in enumerate(images):
            sheet.paste(ImageOps.pad(im.convert('RGB'), (384, 384)), ((i % cols) * 384, (i // cols) * 384))
    buf = io.BytesIO()
    sheet.save(buf, format='JPEG', quality=85)
    try:
        text = _chat_text(_call('vision2', {
            'system': system, 'prompt': prompt + '\\nReturn valid JSON only.',
            'image': base64.b64encode(buf.getvalue()).decode(), 'max_tokens': 900}))
        if _usable_json(text):
            return text
        error = VisionFailure('provider_error')
    except Exception as exc:
        error = exc
    if not fallback:
        raise error
    return generate_vision(system, prompt, images, True)
'''


def replace_block(source, start, end, replacement=""):
    first = source.index(start)
    last = source.index(end, first + len(start))
    return source[:first] + replacement + source[last:]


def install_mongo_runtime(out):
    backend = out / "backend"
    server_path = backend / "server.py"
    server = server_path.read_text(encoding="utf-8")
    server = server.replace("from sql_compat import SQLStore, AsyncDB\n", "")
    server = replace_block(
        server, "database_backend = os.environ", "# Transactional email",
        """from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import MongoClient
from pymongo.errors import PyMongoError

mongo_url = os.environ['MONGO_URL']
mongo_database = os.environ['DB_NAME']
if not mongo_url or not mongo_database:
    raise RuntimeError('MongoDB requires MONGO_URL and DB_NAME')
client = AsyncIOMotorClient(mongo_url, connect=False, connectTimeoutMS=3000,
                            serverSelectionTimeoutMS=5000, tz_aware=True)
sync_client = MongoClient(mongo_url, connect=False, connectTimeoutMS=3000,
                          serverSelectionTimeoutMS=5000, tz_aware=True)
db = client[mongo_database]

""",
    )
    server = server.replace(
        "return sync_client[mongo_database] if database_backend == 'mongo' else store",
        "return sync_client[mongo_database]",
    )
    server = replace_block(
        server, "async def _feed_rank(", '    """TikTok-style For-You ranking',
        "async def _feed_rank(cu, exclude_ids, limit, extra_query):\n",
    )
    server = server.replace(
        "    if direct is None:\n        pool = await _candidate_pool(query, cap=1500)\n"
        "        if not pool:\n            return []\n",
        "    pool = await _candidate_pool(query, cap=1500)\n    if not pool:\n        return []\n",
    )
    server = server.replace(
        '            if direct is None:\n                liked_media = await db.media.find({"_id": {"$in": lids}}).to_list(300)\n'
        '            else:\n                liked_media = await run_in_threadpool(direct.liked_media, lids)\n',
        '            liked_media = await db.media.find({"_id": {"$in": lids}}).to_list(300)\n',
    )
    server = server.replace(
        "    if direct is not None:\n        pool = await run_in_threadpool(direct.candidates, query, tag_weights)\n"
        "        if not pool:\n            return []\n", "",
    )
    server = server.replace(
        "    if direct is not None:\n        return await run_in_threadpool(direct.documents, ranked, query)\n", "",
    )
    server = replace_block(
        server, '@api_router.get("/health")', '\n\n# ---------------------------------------------------------------------------\n# Password reset',
        '''@app.get("/__container_alive", include_in_schema=False)
async def container_alive():
    return StarletteResponse(status_code=204)


@api_router.get("/health")
async def health(response: StarletteResponse):
    try:
        record = await asyncio.wait_for(db.media.find_one({}, {"_id": 1}), timeout=7)
    except (PyMongoError, TimeoutError) as error:
        logger.warning("KinkVault MongoDB readiness failed: %s", type(error).__name__)
        raise HTTPException(status_code=503, detail="MongoDB read unavailable") from None
    if record is None:
        logger.warning("KinkVault MongoDB readiness failed: empty media collection")
        raise HTTPException(status_code=503, detail="MongoDB media unavailable")
    response.headers["X-KinkVault-Database"] = "mongo"
    return {"ok": True, "mode": "cloudflare-native"}
''',
    )
    server = replace_block(server, "def _refresh_legacy_embeddings():", "_native_cron_lock=")
    server = server.replace(
        "        if database_backend == 'd1':\n            await run_in_threadpool(_refresh_legacy_embeddings)\n", "",
    )
    server = replace_block(server, 'atlas_readiness = "pending"', '@app.on_event("startup")')
    server = server.replace(
        '    if database_backend == "d1" and os.environ.get("KV_CLOUD_PREVIEW") == "1":\n        schedule_atlas_readiness()\n', "",
    )
    server = server.replace("    if database_backend == 'mongo':\n        sync_client.close()\n", "    sync_client.close()\n")
    server = server.replace(
        '"server", "remote_store", "sql_compat", "sql_read", "indexed_read", "hot_sql"', '"server", "cloudflare_bridge"',
    )
    server = replace_block(
        server, "        if type(error) is RuntimeError and error.args",
        '        marker = " ".join([marker, *frames[-3:]])',
    )
    server = replace_block(
        server, '    media_count = await db.media.count_documents({"author_id": str(u["_id"])',
        '\n\n@api_router.get("/users/{user_id}/connections")',
        '''    member_id = str(u["_id"])
    media_count, followers, following, cu = await asyncio.gather(
        db.media.count_documents({"author_id": member_id, "is_deleted": {"$ne": True}}),
        db.follows.count_documents({"following_id": member_id}),
        db.follows.count_documents({"follower_id": member_id}),
        optional_user(request),
    )
    is_following = bool(cu and await db.follows.find_one({
        "follower_id": str(cu["_id"]), "following_id": member_id,
    }))
    p = public_user(u)
    if not cu or cu["_id"] != u["_id"]:
        p.pop("email", None)
        p.pop("email_verified", None)
    p.update({"media_count": media_count, "followers": followers,
              "following": following, "is_following": is_following})
    return p
''',
    )
    server = server.replace(
        "import own_cloudflare\n",
        "import own_cloudflare\nfrom ai_metadata import metadata_update\n"
        "from ai_metadata import extract_title_hint_from_filename, is_raw_filename_title, is_placeholder_filename_title, upload_display_title\n"
        "AI_RETRYABLE = {'timeout', 'capacity', 'provider_error', 'inference_failed'}\n", 1)
    # Every upload queues analysis in the same background job; record that so the
    # post page can follow the job instead of waiting for a manual button press.
    insert = '    res = await db.media.insert_one(doc)\n    doc["_id"] = res.inserted_id\n    asyncio.create_task(notify_new_post(doc))\n'
    if server.count(insert) != 3:
        raise RuntimeError("Upload insert anchors changed")
    server = server.replace(insert, '    if _ai_ready():\n        doc["ai_metadata_status"] = "queued"\n' + insert)
    server = replace_block(
        server, "    try:\n        if media_type == \"video\":\n            frames = _video_frames(storage_path, ext, n=None)",
        "\ndef transcode_to_mp4",
        """    sync = sync_db()
    eligible = {"_id": ObjectId(media_id), "storage_path": storage_path, "is_deleted": {"$ne": True}}
    try:
        doc = sync.media.find_one(eligible)
        if not doc:
            return False
        if media_type == "video":
            frames = _video_frames(storage_path, ext, n=None)
        else:
            image = _pil_for_media(storage_path, media_type, ext)
            frames = [image] if image is not None else []
        if not frames:
            sync.media.update_one(eligible, {"$set": {"ai_metadata_status": "unreadable"}})
            return False
        ai_engine.set_title_hint(extract_title_hint_from_filename(doc.get("title"), doc.get("original_filename")) if is_raw_filename_title(doc.get("title")) and doc.get("title_locked") is not True else None)
        for attempt in range(3):
            try:
                result = ai_engine.analyze_media(frames)
                break
            except Exception as error:
                if raise_errors or attempt == 2 or workers_ai.vision_failure(error) not in AI_RETRYABLE:
                    raise
                time.sleep(8 * (attempt + 1))
        record_ai_usage(len(frames))
        replace_title = refresh_metadata or _is_generic_title(doc.get("title", "")) or is_raw_filename_title(doc.get("title", ""))
        update = metadata_update(result, replace_title, doc, refresh_metadata=refresh_metadata)
        if update is None:
            sync.media.update_one(eligible, {"$set": {"ai_metadata_status": "no_metadata"}})
            return False
        if "title" in update["$set"]:
            title = update["$set"]["title"]
            del update["$set"]["title"]
            sync.media.update_one({**eligible, "title": doc.get("title")}, {"$set": {"title": title}})
        if "description" in update["$set"]:\n            description = update["$set"].pop("description")\n            sync.media.update_one({**eligible, "description": doc.get("description")}, {"$set": {"description": description}})\n        return bool(sync.media.update_one(eligible, update).matched_count)
    except Exception as error:
        logger.warning("KinkVault vision analysis failed: %s", workers_ai.vision_failure(error))
        try:
            sync.media.update_one(eligible, {"$set": {"ai_metadata_status": workers_ai.vision_failure(error)}})
        except PyMongoError:
            logger.warning("Could not persist vision failure status")
        if raise_errors:
            raise
        return False

""",
    )
    prices = '    "@cf/meta/llama-3.2-11b-vision-instruct": (0.049, 0.676),\n'
    if server.count(prices) != 1:
        raise RuntimeError("AI price table changed")
    server = server.replace(prices, '    "@cf/mistralai/mistral-small-3.1-24b-instruct": (0.351, 0.555),\n' + prices)
    est = "        est_in = calls * _AI_EST_IN\n        est_out = calls * _AI_EST_OUT\n"
    if server.count(est) != 1:
        raise RuntimeError("AI usage estimate changed")
    server = server.replace(est, "        tokens_in, tokens_out = _AI_EST_TOKENS.get(model, (_AI_EST_IN, _AI_EST_OUT))\n"
                                 "        est_in = calls * tokens_in\n        est_out = calls * tokens_out\n")
    server = server.replace("_AI_EST_OUT = 200\n", "_AI_EST_OUT = 200\n"
        "_AI_EST_TOKENS = {'@cf/mistralai/mistral-small-3.1-24b-instruct': (700, 220)}\n", 1)
    server = server.replace(
        '        "ai_caption": m.get("ai_caption", ""),',
        '        "ai_caption": m.get("ai_caption", ""),\n        "ai_metadata_status": m.get("ai_metadata_status"),',
        1,
    )
    server = server.replace(
        '    threading.Thread(target=_run, daemon=True).start()\n    return {"ok": True}\n\n@api_router.post("/media/{media_id}/reanalyze")',
        '    await db.media.update_one({"_id": m["_id"], "is_deleted": {"$ne": True}},\n'
        '                              {"$set": {"ai_metadata_status": "queued"}})\n'
        '    threading.Thread(target=_run, daemon=True).start()\n'
        '    return {"ok": True, "ai_metadata_status": "queued"}\n\n@api_router.post("/media/{media_id}/reanalyze")',
        1,
    )
    # Bare file names (holiday.jpg, clip_final.mov) count as placeholder titles too.
    generic = '    r"^tmp[-_ ]?\\w*\\d", r"^temp[-_ ]?\\d", r"^untitled",\n'
    if server.count(generic) != 1:
        raise RuntimeError("Generic title patterns changed")
    server = server.replace(generic, generic + UNTITLED_PATTERN, 1)
    server = server.replace("    if _GENERIC_TITLE_RE.search(t):",
                            "    if is_placeholder_filename_title(t) or _GENERIC_TITLE_RE.search(t):", 1)
    server = server.replace("# ---- KSI (KinkVault Semantic Index)", UNTITLED_BACKFILL + PIXEL_CLEANUP + "# ---- KSI (KinkVault Semantic Index)", 1)
    server = server.replace(
        "# ---- KSI (KinkVault Semantic Index)",
        """@api_router.post("/admin/ai/diagnose")
async def admin_ai_diagnose(admin: dict = Depends(require_admin)):
    from PIL import ImageDraw

    if not workers_ai.enabled():
        return {"ok": False, "status": "not_configured"}
    image = Image.new("RGB", (160, 160), "white")
    ImageDraw.Draw(image).rectangle((25, 25, 135, 135), fill="red")
    try:
        raw = await asyncio.wait_for(asyncio.to_thread(
            workers_ai.generate_vision_explicit, "Describe simple geometric images.",
            "Return JSON with visible, title, caption and tags for the visible shape and color.",
            [image], False), timeout=30)
        result = json.loads(ai_engine._strip_json(raw))
        update = metadata_update(result, False) if isinstance(result, dict) else None
        return {"ok": update is not None, "status": "complete" if update else "no_metadata"}
    except (ValueError, TypeError):
        return {"ok": False, "status": "no_metadata"}
    except Exception as error:
        logger.warning("KinkVault synthetic vision probe failed: %s", type(error).__name__)
        return {"ok": False, "status": workers_ai.vision_failure(error)}


# ---- KSI (KinkVault Semantic Index)""",
        1,
    )
    server_path.write_text(server, encoding="utf-8")

    engine_path = backend / "ai_engine.py"
    engine = engine_path.read_text(encoding="utf-8")
    engine = replace_block(engine, "_SYSTEM = (", "def _strip_json", GROUNDED_PROMPT)
    call = ('    raw=await own_cloudflare.generate_vision_async(_SYSTEM,_build_prompt()'
            '+"\\nReturn valid JSON only.",[pil_image])')
    if engine.count(call) != 1:
        raise RuntimeError("ai_engine vision call changed")
    engine = engine.replace(call, '    import workers_ai\n    raw = await asyncio.to_thread(workers_ai.generate_vision_explicit, _SYSTEM, _build_prompt(), [pil_image])')
    norm = '    return {"tags": tags, "category": category, "caption": caption, "title": title}\n'
    if engine.count(norm) != 2 or engine.index(norm) > engine.index("async def analyze_frames_async"):
        raise RuntimeError("ai_engine normalize changed")
    engine = engine.replace(norm, '    act = str(parsed.get("act") or "").strip().lower()[:40]\n'
        '    if act in ("", "none", "n/a", "null", "no act", "unknown", "posing", "standing"):\n'
        '        act = ""\n'
        '    visible = parsed.get("visible") or []\n'
        '    visible = ", ".join(str(v) for v in visible[:40]) if isinstance(visible, list) else str(visible)[:600]\n'
        '    if act:\n        visible = visible + ", " + act\n        if act not in tags:\n            tags = [act, *tags][:15]\n'
        '    return {"tags": tags, "category": category, "caption": caption, "title": title, "visible": visible[:900], "watermark": parsed.get("watermark")}\n', 1)
    frames_old = '        if not caption and r.get("caption"):\n            caption = r["caption"]\n'
    frames_ret = ('    category = cat_counts.most_common(1)[0][0] if cat_counts else None\n'
                  '    return {"tags": tags, "category": category, "caption": caption, "title": title}')
    if engine.count(frames_old) != 1 or engine.count(frames_ret) != 1:
        raise RuntimeError("ai_engine frame merge anchors changed")
    engine = engine.replace(frames_old, frames_old + '        captions.extend(x for x in (r.get("caption"), r.get("visible")) if x)\n        if isinstance(r.get("watermark"), str) and r["watermark"].strip():\n            watermarks.append(r["watermark"].strip())\n')
    engine = engine.replace("    cat_counts = Counter()\n", "    cat_counts = Counter()\n    captions = []\n    watermarks = []\n", 1)
    engine = engine.replace("    from collections import Counter\n", "    from collections import Counter\n    from ai_metadata import merge_watermarks\n", 1)
    engine = engine.replace(frames_ret, frames_ret[:-1] + ', "evidence": " ".join(captions), "watermark": merge_watermarks(watermarks)}')
    engine_path.write_text(engine, encoding="utf-8")

    workers_ai_path = backend / "workers_ai.py"
    workers_ai = workers_ai_path.read_text(encoding="utf-8")
    workers_ai = workers_ai.replace("def _call(kind,payload):", """VISION_FAILURES = {
    'invalid_input', 'timeout', 'model_unavailable', 'account_limit', 'capacity',
    'model_terms', 'provider_error', 'bridge_auth', 'inference_failed',
}


class VisionFailure(RuntimeError):
    def __init__(self, category):
        self.category = category
        super().__init__(category)


def vision_failure(error):
    if isinstance(error, VisionFailure):
        return error.category
    if isinstance(error, (requests.Timeout, TimeoutError)):
        return 'timeout'
    return 'inference_failed'


def _call(kind,payload):""", 1)
    workers_ai = workers_ai.replace(
        "VISION_MODEL='@cf/meta/llama-3.2-11b-vision-instruct'\n",
        "VISION_MODEL='@cf/mistralai/mistral-small-3.1-24b-instruct'\nFALLBACK_VISION_MODEL='@cf/meta/llama-3.2-11b-vision-instruct'\n", 1)
    workers_ai = workers_ai.replace("'descriptions':VISION_MODEL", "'descriptions':FALLBACK_VISION_MODEL", 1)
    workers_ai = workers_ai.replace(
        "    if not r.ok:raise RuntimeError('Workers AI HTTP '+str(r.status_code))",
        """    if not r.ok:
        if kind in ('vision', 'vision2'):
            if r.status_code in (401, 403):
                raise VisionFailure('bridge_auth')
            try:
                reason = r.json().get('error')
            except (ValueError, AttributeError):
                reason = None
            raise VisionFailure(reason if isinstance(reason, str) and reason in VISION_FAILURES else 'provider_error')
        raise RuntimeError('Workers AI HTTP '+str(r.status_code))""",
        1,
    )
    workers_ai += EXPLICIT_VISION
    workers_ai_path.write_text(workers_ai, encoding="utf-8")

    # KSI still needs the authenticated Vectorize bridge.
    (backend / "cloudflare_bridge.py").write_text(
        """import os

import requests


class Bridge:
    def __init__(self):
        self.url = os.environ['KV_BRIDGE_URL'].rstrip('/') + '/__internal'
        self.headers = {'Authorization': 'Bearer ' + os.environ['KV_BRIDGE_TOKEN']}

    def call(self, action, data):
        response = requests.post(
            self.url + '/' + action, json=data, headers=self.headers,
            timeout=(15, 120), allow_redirects=False,
        )
        if response.status_code != 200:
            raise RuntimeError(f'Cloudflare bridge {action} HTTP {response.status_code}')
        return response.json()
""", encoding="utf-8",
    )
    ksi = backend / "ksi.py"
    ksi.write_text(ksi.read_text(encoding="utf-8").replace(
        "from remote_store import Bridge", "from cloudflare_bridge import Bridge",
    ).replace("D1 vector retained", "MongoDB vector retained"), encoding="utf-8")

    bridge_path = out / "bridge.mjs"
    bridge = bridge_path.read_text(encoding="utf-8")
    bridge = bridge[bridge.index("const json="):]
    bridge = replace_block(bridge, "const encoder=", "function ksiIndex")
    bridge = replace_block(bridge, "const validCollection=", "export async function bridge")
    bridge = replace_block(bridge, " const data=await req.json();", " if(path==='ai-license')", " const data = await req.json();\n")
    bridge = replace_block(bridge, " if(path==='health')", " return json({error:'not found'},404);\n }catch")
    bridge = 'import { visionFailure } from "./vision-errors.mjs";\n' + bridge
    models_old = "vision:'@cf/meta/llama-3.2-11b-vision-instruct',"
    if bridge.count(models_old) != 1:
        raise RuntimeError("Bridge model map changed")
    bridge = bridge.replace(models_old, models_old + "vision2:'@cf/mistralai/mistral-small-3.1-24b-instruct',")
    bridge = bridge.replace(
        "  const result=await env.AI.run(models[data.kind],input);return json({result});",
        """  let runInput = input;
  if (data.kind === 'vision2') {
   if (typeof input.image !== 'string' || input.image.length > 4_000_000 || !/^[A-Za-z0-9+/=]+$/.test(input.image)
       || typeof input.prompt !== 'string' || input.prompt.length > 8000) return json({error: 'invalid image'}, 400);
   runInput = {messages: [
    {role: 'system', content: String(input.system || '').slice(0, 4000)},
    {role: 'user', content: [{type: 'text', text: input.prompt},
     {type: 'image_url', image_url: {url: 'data:image/jpeg;base64,' + input.image}}]}],
    max_tokens: Math.min(Number(input.max_tokens) || 900, 1200), temperature: 0.1};
  }
  try {
   const result = await env.AI.run(models[data.kind], runInput);
   return json({result});
  } catch (error) {
   if (data.kind !== 'vision' && data.kind !== 'vision2') throw error;
   return json({error: visionFailure(error)}, 502);
  }""",
        1,
    )
    bridge_path.write_text(bridge, encoding="utf-8")

    worker_path = out / "worker.mjs"
    worker = worker_path.read_text(encoding="utf-8")
    worker = worker.replace("import {checkAtlasFromWorker} from './atlas-worker-probe.mjs';\n", "")
    worker = replace_block(worker, "  async fetch(request) {", " defaultPort=")
    worker = re.sub(r"\b(?:SQL_[A-Z_]+|KV_DATABASE_BACKEND):env\.\w+\|\|''?,", "", worker)
    worker = worker.replace("KV_DATABASE_BACKEND:env.KV_DATABASE_BACKEND||'d1',", "")
    worker = worker.replace("pingEndpoint='127.0.0.1/api/health';", "pingEndpoint='127.0.0.1/__container_alive';")
    worker = replace_block(
        worker, "  const records=(await env.RECOVERED", "\n }\n if(path==='/__preview/logout'",
        """  const target = new URL('/api/health', req.url);
  const health = await proxyBackend(env, new Request(target));
  return j({mode:'private-preview', database:'mongo', ok:health.ok}, health.status);""",
    )
    worker = worker.replace("Database changes are stored in the persistent overlay;", "Database changes are stored in MongoDB;")
    worker_path.write_text(worker, encoding="utf-8")

    monitor_path = out / "monitor.mjs"
    monitor = monitor_path.read_text(encoding="utf-8")
    monitor = replace_block(
        monitor, "   const start=Date.now();", "\n }\n if(path==='/__monitor/stats')",
        """   const backend = getContainer(env.BACKEND, 'owner-preview');
   const health = await backend.fetch(new Request('https://kinkvault.online/api/health'));
   if (!health.ok) return reply({ok:false}, 503);
   return reply({ok:true, Database:'MongoDB', Backend:'Cloudflare Native', snapshot_only:false});""",
    )
    monitor_path.write_text(monitor, encoding="utf-8")

    warm_path = out / "warm-worker.mjs"
    warm = warm_path.read_text(encoding="utf-8")
    warm = replace_block(warm, "import {publicListKey,", "export * from")
    warm = replace_block(
        warm, "    const key =", "    // Start the container",
        """    return withRevision(await original.fetch.call(original, req, env, ctx), env);
  },
  async scheduled(event, env, ctx) {
""",
    )
    warm_path.write_text(warm, encoding="utf-8")

    for name in ("sql_compat.py", "remote_store.py", "sql_read.py", "sql_shadow.py",
                 "sql_mirror.py", "sql_feed.py", "indexed_read.py", "hot_sql.py", "extended_json.py"):
        (backend / name).unlink()
    for name in ("sql-mirror.mjs", "sql-read.mjs", "sql-feed.mjs", "atlas-worker-probe.mjs",
                 "expected.json", "receipts.sql", "public-cache.mjs"):
        (out / name).unlink()

    package = out / "package.json"
    config = json.loads(package.read_text(encoding="utf-8"))
    del config["dependencies"]["mongodb"]
    package.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    for path in (server_path, worker_path, bridge_path, monitor_path, warm_path, ksi):
        code = path.read_text(encoding="utf-8")
        if re.search(r"env\.(RECOVERED|PREVIEW\.|SQL\.)|\b(sql_compat|remote_store|sql_feed|database_backend|D1)\b", code):
            raise RuntimeError(f"Legacy database dependency still present in {path.name}")

