"""KV-008: 2x FSRCNN super-resolution for pixelated or blurry media.

Installed into the generated backend at build time. Runs inside the existing
standard-2 backend container (no new Cloudflare resources): one file at a time,
in a niced subprocess, always keeping the original object. Each edit must match
exactly once so an upstream change fails the build instead of silently skipping.
"""
import shutil

RUNTIME = r'''
# ---- Super-resolution (KV-008): 2x FSRCNN only for pixelated or blurry media.
import media_quality
import sys as _sr_sys
import queue as _sr_queue
SR_SCRIPT = Path(__file__).resolve().parent / "super_resolution.py"
SR_IMAGE_EXTS = {"jpg", "jpeg", "png", "webp"}
SR_VIDEO_EXTS = {"mp4", "m4v", "mov"}
SR_PHOTO_TIMEOUT = 300
SR_VIDEO_TIMEOUT = 1800
SR_MODEL = "FSRCNN x2"
_SR_LOCK = threading.Lock()
_SR_UPLOADS = _sr_queue.Queue(maxsize=200)
_SR_UPLOAD_THREAD = {"t": None}


def _sr_settings(sync=None):
    if sync is None:
        sync = sync_db()
    doc = sync.sr_settings.find_one({"_id": "super_resolution"}) or {}
    return {"enabled": bool(doc.get("enabled", True)), "uploads": bool(doc.get("uploads", True)),
            "thresholds": media_quality.settings(doc.get("thresholds") or {})}


def _sr_probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:format=duration", "-of", "json", str(path)],
                         capture_output=True, timeout=60)
    info = json.loads(out.stdout or b"{}")
    stream = (info.get("streams") or [{}])[0]
    return stream.get("width"), stream.get("height"), float((info.get("format") or {}).get("duration") or 0)


def _sr_frames(path, duration, count):
    frames = []
    for i in range(max(1, count)):
        ts = duration * (i + 0.5) / max(1, count)
        try:
            raw = subprocess.run([_ffmpeg_bin(), "-v", "error", "-ss", f"{ts:.2f}", "-i", str(path), "-frames:v", "1",
                                  "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=60).stdout
            if raw:
                frames.append(Image.open(io.BytesIO(raw)))
        except Exception as e:
            logger.warning(f"sr frame sample failed: {e}")
    return frames


def _sr_assess(media_type, local, cfg):
    if media_type == "image":
        with open(local, "rb") as f:
            return media_quality.assess_image(f.read(), cfg)
    w, h, dur = _sr_probe(local)
    if not dur or dur > cfg["video_max_seconds"] or not w or not h or w * h > cfg["video_max_pixels"]:
        return media_quality.assess_frames([], w, h, dur, cfg)
    return media_quality.assess_frames(_sr_frames(local, dur, int(cfg["video_sample_frames"])), w, h, dur, cfg)


def _sr_mark(sync, oid, status, **extra):
    sync.media.update_one({"_id": oid}, {"$set": {"sr": {"status": status, "model": SR_MODEL,
                                                       "at": datetime.now(timezone.utc).isoformat(), **extra}}})


def sr_enhance_media(media_id):
    """Check one post; enhance it only when it is pixelated or blurry.
    Returns True when handled (enhanced or skipped) or a reason string."""
    sync = sync_db()
    oid = ObjectId(media_id)
    doc = sync.media.find_one({"_id": oid})
    if not doc or doc.get("is_deleted"):
        return _PERM + "post deleted"
    if (doc.get("sr") or {}).get("status") in ("enhanced", "reverted", "skipped"):
        return True
    if len(doc.get("assets") or []) > 1:
        _sr_mark(sync, oid, "skipped", reasons=["photo and video sets are not enhanced yet"])
        return True
    media_type = doc.get("media_type", "image")
    path = doc.get("storage_path") or ""
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    if (media_type == "image" and ext not in SR_IMAGE_EXTS) or (media_type == "video" and ext not in SR_VIDEO_EXTS) \
            or media_type not in ("image", "video"):
        _sr_mark(sync, oid, "skipped", reasons=[f"unsupported format {ext or media_type}"])
        return True
    cfg = _sr_settings(sync)["thresholds"]
    work = Path(tempfile.mkdtemp(prefix="kv_sr_"))
    try:
        local = work / f"source.{ext}"
        stream_object_to_file(path, local)
        verdict = _sr_assess(media_type, local, cfg)
        if not verdict["eligible"]:
            _sr_mark(sync, oid, "skipped", reasons=verdict["reasons"] or ["sharp"], labels=[], metrics=verdict["metrics"])
            return True
        if media_type == "image":
            alpha = ext == "png" or Image.open(local).mode in ("RGBA", "LA", "P")
            out_ext, out_ct, kind = ("png", "image/png", "photo") if alpha else ("jpg", "image/jpeg", "photo")
        else:
            out_ext, out_ct, kind = "mp4", "video/mp4", "video"
        out = work / f"enhanced.{out_ext}"
        with _SR_LOCK:
            run = subprocess.run(["nice", "-n", "19", _sr_sys.executable, str(SR_SCRIPT), kind, str(local), str(out)],
                                 capture_output=True, timeout=SR_PHOTO_TIMEOUT if kind == "photo" else SR_VIDEO_TIMEOUT)
        if run.returncode != 0 or not out.exists() or out.stat().st_size == 0:
            reason = (run.stderr or b"").decode("utf-8", "ignore").strip().splitlines()[-1:] or ["enhance failed"]
            _sr_mark(sync, oid, "failed", reasons=verdict["reasons"], labels=verdict.get("labels", []), error=reason[0][:200], metrics=verdict["metrics"])
            return _PERM + "enhance failed, original kept: " + reason[0][:120]
        new_path = f"{APP_NAME}/uploads/{doc.get('author_id', 'anon')}/{uuid.uuid4()}.{out_ext}"
        size = out.stat().st_size
        with open(out, "rb") as f:
            put_object_stream(new_path, f, out_ct, size)
        record = {"status": "enhanced", "model": SR_MODEL, "at": datetime.now(timezone.utc).isoformat(),
                  "original_path": path, "original_content_type": doc.get("content_type"),
                  "original_size": doc.get("size_bytes"), "original_thumb_path": doc.get("thumb_path"),
                  "original_compressed": doc.get("compressed"), "enhanced_path": new_path,
                  "reasons": verdict["reasons"], "labels": verdict.get("labels", []), "metrics": verdict["metrics"]}
        res = sync.media.update_one({"_id": oid, "storage_path": path, "is_deleted": {"$ne": True}}, {"$set": {
            "storage_path": new_path, "content_type": out_ct, "size_bytes": size, "compressed": "skipped", "sr": record}})
        if not res.modified_count:
            delete_object(new_path)
            return _PERM + "post changed while enhancing; original kept"
        try:
            generate_and_store_thumb(media_id, doc.get("author_id", ""), media_type, new_path, out_ext)
        except Exception as e:
            logger.error(f"sr thumb refresh failed {media_id}: {e}")
        logger.info(f"sr enhanced {media_id} ({', '.join(verdict['reasons'])})")
        return True
    except subprocess.TimeoutExpired:
        _sr_mark(sync, oid, "failed", error="timed out")
        return _PERM + "enhance timed out, original kept"
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _sr_upload_loop():
    while True:
        media_id = _SR_UPLOADS.get()
        try:
            sr_enhance_media(media_id)
        except Exception as e:
            logger.error(f"sr upload enhance failed {media_id}: {e}")


def _sr_queue_upload(media_id):
    """Called after a new upload's thumbnail and AI pass. Never blocks the upload."""
    try:
        conf = _sr_settings()
        if not (conf["enabled"] and conf["uploads"]):
            return
        if _SR_UPLOAD_THREAD["t"] is None or not _SR_UPLOAD_THREAD["t"].is_alive():
            _SR_UPLOAD_THREAD["t"] = threading.Thread(target=_sr_upload_loop, daemon=True)
            _SR_UPLOAD_THREAD["t"].start()
        _SR_UPLOADS.put_nowait(str(media_id))
    except Exception as e:
        logger.warning(f"sr upload queue skipped {media_id}: {e}")


def _sr_backfill_worker(m):
    return sr_enhance_media(m["id"])


_SR_CANDIDATES = {"is_deleted": {"$ne": True}, "media_type": {"$in": ["image", "video"]}, "sr": {"$exists": False}}


class SrSettingsReq(BaseModel):
    enabled: Optional[bool] = None
    uploads: Optional[bool] = None


@api_router.get("/admin/enhance-media/settings")
async def admin_sr_settings(admin: dict = Depends(require_admin)):
    conf = await run_in_threadpool(_sr_settings)
    counts = {}
    for status in ("enhanced", "skipped", "failed", "reverted"):
        counts[status] = await db.media.count_documents({"sr.status": status})
    return {"enabled": conf["enabled"], "uploads": conf["uploads"], "thresholds": conf["thresholds"], "counts": counts}


@api_router.post("/admin/enhance-media/settings")
async def admin_sr_settings_save(req: SrSettingsReq, admin: dict = Depends(require_admin)):
    update = {k: v for k, v in (("enabled", req.enabled), ("uploads", req.uploads)) if v is not None}
    if update:
        await db.sr_settings.update_one({"_id": "super_resolution"}, {"$set": update}, upsert=True)
    return await admin_sr_settings(admin)


@api_router.post("/admin/enhance-media")
async def admin_enhance_media(admin: dict = Depends(require_admin), dry_run: bool = False, limit: int = 100000):
    """Check every post not yet checked; enhance only pixelated or blurry ones (2x).
    Sharp files are recorded as skipped so they are never checked twice."""
    conf = await run_in_threadpool(_sr_settings)
    docs = await db.media.find(_SR_CANDIDATES, {"_id": 1, "title": 1, "media_type": 1}).sort("_id", -1).to_list(max(0, min(limit, 100000)))
    if dry_run:
        images = sum(1 for d in docs if d.get("media_type") == "image")
        return {"ok": True, "matched": len(docs), "images": images, "videos": len(docs) - images, "enabled": conf["enabled"]}
    if not conf["enabled"]:
        raise HTTPException(status_code=409, detail="Super-resolution is switched off.")
    job_id = _create_backfill_job("enhance", len(docs), "sequential")
    payload = [{"id": str(d["_id"]), "title": d.get("title"), "media_type": d.get("media_type", "image")} for d in docs]
    if payload:
        threading.Thread(target=_run_backfill, args=(job_id, payload, _sr_backfill_worker, 1, 0.5, False), daemon=True).start()
    return {"ok": True, "queued": len(payload), "job_id": job_id}


@api_router.get("/admin/enhance-media/recent")
async def admin_enhance_recent(admin: dict = Depends(require_admin), limit: int = 30):
    rows = await db.media.find({"sr.status": "enhanced"}, {"title": 1, "media_type": 1, "thumb_path": 1, "sr": 1}) \
        .sort("sr.at", -1).limit(max(1, min(limit, 100))).to_list(100)
    return [{"id": str(r["_id"]), "title": r.get("title") or "Untitled", "media_type": r.get("media_type"),
             "thumb_url": media_url(r["thumb_path"]) if r.get("thumb_path") else None,
             "reasons": (r.get("sr") or {}).get("labels") or (r.get("sr") or {}).get("reasons", []),
             "at": (r.get("sr") or {}).get("at")} for r in rows]


@api_router.post("/admin/media/{media_id}/enhance/revert")
async def admin_enhance_revert(media_id: str, admin: dict = Depends(require_admin)):
    """Serve the kept original again. The enhanced file stays stored."""
    try:
        oid = ObjectId(media_id)
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    doc = await db.media.find_one({"_id": oid}, {"sr": 1, "storage_path": 1})
    sr = (doc or {}).get("sr") or {}
    if sr.get("status") != "enhanced" or not sr.get("original_path"):
        raise HTTPException(status_code=409, detail="This post has no enhanced version to revert.")
    restore = {"storage_path": sr["original_path"], "sr.status": "reverted",
               "sr.reverted_at": datetime.now(timezone.utc).isoformat(), "sr.reverted_by": str(admin["_id"])}
    if sr.get("original_content_type"):
        restore["content_type"] = sr["original_content_type"]
    if sr.get("original_size") is not None:
        restore["size_bytes"] = sr["original_size"]
    if sr.get("original_thumb_path"):
        restore["thumb_path"] = sr["original_thumb_path"]
    restore["compressed"] = sr.get("original_compressed") or "skipped"
    res = await db.media.update_one({"_id": oid, "storage_path": sr.get("enhanced_path")}, {"$set": restore})
    if not res.modified_count:
        raise HTTPException(status_code=409, detail="The post changed since it was enhanced.")
    return {"ok": True}


'''

UPLOAD_HOOKS = (
    ('        logger.error(f"AI failed for {media_id}: {e}")\n',
     '        logger.error(f"AI failed for {media_id}: {e}")\n    _sr_queue_upload(media_id)\n'),
    ('        logger.error(f"AI after transcode failed for {media_id}: {e}")\n',
     '        logger.error(f"AI after transcode failed for {media_id}: {e}")\n    _sr_queue_upload(media_id)\n'),
)
MARKER = "# ---- KSI (KinkVault Semantic Index)"
REQUIREMENT = "opencv-contrib-python-headless==4.12.0.88\n"
APT_OLD = "apt-get install -y --no-install-recommends libatomic1 "
APT_NEW = "apt-get install -y --no-install-recommends libatomic1 ffmpeg "
COPY_OLD = "COPY *.py ./\n"
COPY_NEW = "COPY *.py ./\nCOPY models/ ./models/\n"


def _once(source, old, new, label):
    if source.count(old) != 1:
        raise RuntimeError(f"Super-resolution patch target changed: {label} ({source.count(old)} matches)")
    return source.replace(old, new, 1)


def patch_server(server):
    for i, (old, new) in enumerate(UPLOAD_HOOKS):
        server = _once(server, old, new, f"upload hook {i}")
    return _once(server, MARKER, RUNTIME + MARKER, "runtime marker")


def patch_admin(admin_text):
    admin_text = _once(admin_text, 'untitled: "data" };', 'untitled: "data", enhance: "data" };', "job kind map")
    admin_text = _once(admin_text, 'import UntitledBackfill from "../components/UntitledBackfill";\n',
                       'import UntitledBackfill from "../components/UntitledBackfill";\n'
                       'import EnhanceBackfill from "../components/EnhanceBackfill";\n', "admin import")
    return _once(admin_text, "      <UntitledBackfill />\n", "      <UntitledBackfill />\n      <EnhanceBackfill />\n", "admin slot")


def install_super_resolution(root, out):
    backend = out / "backend"
    shutil.copy(root / "scripts" / "super_resolution.py", backend / "super_resolution.py")
    shutil.copy(root / "cloudflare" / "media_quality.py", backend / "media_quality.py")
    models = backend / "models" / "fsrcnn"
    models.mkdir(parents=True, exist_ok=True)
    for name in ("FSRCNN_x2.pb", "LICENSE"):
        shutil.copy(root / "scripts" / "models" / "fsrcnn" / name, models / name)
    pixel_scan = root / "cloudflare" / "pixel_scan.py"
    if pixel_scan.exists():
        shutil.copy(pixel_scan, backend / "pixel_scan.py")
    server = backend / "server.py"
    server.write_text(patch_server(server.read_text(encoding="utf-8")), encoding="utf-8")
    req = backend / "requirements-test.txt"
    text = req.read_text(encoding="utf-8")
    if REQUIREMENT not in text:
        req.write_text(text.rstrip("\n") + "\n" + REQUIREMENT, encoding="utf-8")
    docker = backend / "Dockerfile"
    d = _once(docker.read_text(encoding="utf-8"), APT_OLD, APT_NEW, "Dockerfile apt")
    docker.write_text(_once(d, COPY_OLD, COPY_NEW, "Dockerfile copy"), encoding="utf-8")
    shutil.copy(root / "frontend" / "src" / "components" / "EnhanceBackfill.jsx",
                out / "frontend" / "src" / "components" / "EnhanceBackfill.jsx")
    admin = out / "frontend" / "src" / "pages" / "Admin.jsx"
    admin.write_text(patch_admin(admin.read_text(encoding="utf-8")), encoding="utf-8")
