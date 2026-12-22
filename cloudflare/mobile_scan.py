"""Private visual moderation. Only the derived display state leaves this service."""
import asyncio
import hashlib
import json
import logging
import os
import subprocess
import tempfile
import time
from functools import lru_cache
from importlib.metadata import distribution
from pathlib import Path
from threading import Timer
from uuid import uuid4

from pymongo import ReturnDocument

VERSION = "320n-v1"
MAX_BYTES = 2 * 1024**3
FRAME = 320 * 320 * 3
_last_success = None


def recently_processed():
    """Report successful work in this process without exposing counts or decisions."""
    return _last_success is not None and time.monotonic() - _last_success < 600
PUBLIC = {k: {"$ne": True} for k in ("is_deleted", "hidden", "is_private", "moderation_removed")}


def revision(doc):
    # Bind decisions to the full set, including replacements of the cover.
    fields = ("storage_path", "media_type", "content_type", "size", "file_size",
              "sha256", "content_hash", "etag", "size_bytes", "file_hash", "assets", "cover_index")
    raw = json.dumps([str(doc["_id"]), *[doc.get(k) for k in fields]],
                     default=str, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


@lru_cache(maxsize=1)
def detector():
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = opts.inter_op_num_threads = 1
    model = distribution("nudenet").locate_file("nudenet/320n.onnx")
    return ort.InferenceSession(str(model), opts, providers=["CPUExecutionProvider"])


def score(rgb):
    import numpy as np
    pixels = np.frombuffer(rgb, dtype=np.uint8).reshape(320, 320, 3)
    tensor = pixels.transpose(2, 0, 1)[None].astype(np.float32) / 255
    predictions = detector().run(None, {"images": tensor})[0]
    if predictions.shape[:2] != (1, 22) or not np.isfinite(predictions).all():
        raise ValueError("Invalid detector result")
    # Four box coordinates followed by 18 classes. Exposed genitalia only.
    return float(predictions[0, [4 + 4, 4 + 14], :].max())


def frames(path, video):
    if not video:
        from PIL import Image, ImageOps
        with Image.open(path) as image:
            if image.width * image.height > 48_000_000:
                raise ValueError("Large image needs review")
            for i in range(getattr(image, "n_frames", 1)):
                image.seek(i)
                frame = ImageOps.exif_transpose(image).convert("RGB")
                yield ImageOps.pad(frame, (320, 320), centering=(0, 0)).tobytes()
        return
    # Decode every frame. Never accept a poster, a partial stream or a failed decode.
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-err_detect", "explode",
           "-threads", "1", "-protocol_whitelist", "file", "-format_whitelist",
           "mov,matroska,webm,avi,mpeg,mpegts,asf,flv", "-i", str(path),
           "-map", "0:V:0", "-an", "-vsync", "0", "-filter_threads", "1",
           "-vf", "scale=320:320:force_original_aspect_ratio=decrease,pad=320:320:0:0",
           "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        timer = Timer(1800, proc.kill)
        timer.start()
        try:
            while data := proc.stdout.read(FRAME):
                if len(data) != FRAME:
                    raise ValueError("Incomplete frame")
                yield data
            if proc.wait() != 0:
                raise ValueError("Decode failed")
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()


def classify(path, video):
    peak = None
    stream = frames(path, video)
    try:
        for rgb in stream:
            value = score(rgb)
            if value >= 0.35:
                return "explicit"
            peak = value if peak is None else max(value, peak)
    finally:
        stream.close()
    if peak is None:
        raise ValueError("No frames")
    return "review" if peak >= 0.15 else "clear"


def scan(api, doc):
    client = api.init_storage()
    result = "clear"
    seen = set()
    for asset in [doc, *(doc.get("assets") or [])]:
        key = api._norm_key(asset["storage_path"])
        if not key:
            raise ValueError("Missing storage key")
        if key in seen:
            continue
        seen.add(key)
        info = {"Bucket": os.environ["R2_BUCKET_NAME"], "Key": key}
        meta = client.head_object(**info)
        size = meta["ContentLength"]
        if not 0 < size <= MAX_BYTES:
            raise ValueError("Size requires manual review")
        video = asset.get("media_type") == "video" or str(asset.get("content_type")).startswith("video/")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "original"
            client.download_file(info["Bucket"], key, str(path))
            if path.stat().st_size != size or client.head_object(**info)["ETag"] != meta["ETag"]:
                raise ValueError("Object changed")
            state = classify(path, video)
        if state == "explicit":
            return state
        if state != "clear":
            result = state
    return result


async def decisions(db, docs, priority=1, *, profile=False, chat=False):
    """One indexed read per page. Queue missing revisions without waiting for inference."""
    candidates = {revision(d): d for d in docs if d.get("storage_path") and
                  not any(d.get(k) for k in PUBLIC) and d.get("status", "published") == "published"
                  and d.get("safety_flag", "ok") == "ok"}
    if not candidates:
        return {}
    records = {r["_id"]: r async for r in db.mobile_scans.find({"_id": {"$in": list(candidates)}})}
    states = {}
    promote = []
    jobs = []
    for key, d in candidates.items():
        record = records.get(key)
        if record:
            states[key] = record.get("state")
            if record.get("state") == "queued" and priority > record.get("priority", 0):
                promote.append(key)
            continue
        jobs.append({"_id": key, "media": d["_id"], "profile": profile, "chat": chat, "model": VERSION, "state": "queued",
                     "priority": priority, "video": d.get("media_type") == "video" or str(d.get("content_type")).startswith("video/"),
                     "ready": time.time(), "attempts": 0})
    if promote:
        await db.mobile_scans.update_many({"_id": {"$in": promote}, "state": "queued"},
                                          {"$max": {"priority": priority}})
    if jobs:
        from pymongo.errors import BulkWriteError
        try:
            await db.mobile_scans.insert_many(jobs, ordered=False)
        except BulkWriteError as exc:
            if exc.details.get("writeConcernErrors") or any(e["code"] != 11000 for e in exc.details["writeErrors"]):
                raise
    return states


async def process(api, video):
    db = api.db
    token = uuid4().hex
    job = await db.mobile_scans.find_one_and_update(
        {"video": video, "ready": {"$lte": time.time()}, "state": {"$in": ["queued", "running"]}},
        {"$set": {"state": "running", "lease": token, "ready": time.time()+3600}, "$inc": {"attempts": 1}},
        sort=[("priority", -1), ("ready", 1)], return_document=ReturnDocument.AFTER)
    if not job:
        return False
    match = {"_id": job["_id"], "lease": token}
    collection = db.chat_files if job.get("chat") else (db.avatars if job.get("profile") else db.media)
    doc = await collection.find_one({"_id": job["media"], **PUBLIC})
    if not doc or doc.get("safety_flag", "ok") != "ok" or doc.get("status", "published") != "published" or revision(doc) != job["_id"]:
        await db.mobile_scans.delete_one(match)
        return True
    try:
        state = await asyncio.to_thread(scan, api, doc)
        update = {"state": state, "completed": time.time()}
    except Exception as exc:
        logging.warning("Mobile scan deferred (%s)", type(exc).__name__)
        update = {"state": "queued" if job["attempts"] < 3 else "review",
                  "ready": time.time()+300*job["attempts"]}
    saved = await db.mobile_scans.update_one(match, {"$set": update, "$unset": {"lease": ""}})
    if saved.modified_count and "completed" in update:
        global _last_success
        _last_success = time.monotonic()
    return True


async def enqueue_page(db, backfill):
    """Persist a descending cursor so container restarts don't strand older posts."""
    progress = await db.mobile_scan_progress.find_one({"_id": VERSION}) or {}
    query = {**PUBLIC, "storage_path": {"$type": "string"}}
    if progress.get("latest"):
        latest = await db.media.find({**query, "_id": {"$gt": progress["latest"]}}).sort("_id", 1).limit(100).to_list(100)
    else:
        latest = await db.media.find(query).sort("_id", -1).limit(50 if backfill else 1).to_list(50)
    if latest:
        if backfill or progress.get("latest"):
            await decisions(db, latest, priority=1)
        await db.mobile_scan_progress.update_one({"_id": VERSION},
            {"$max": {"latest": max(d["_id"] for d in latest)}}, upsert=True)
    if not backfill or await db.mobile_scans.count_documents({"state": "queued"}, limit=300) >= 300:
        return
    if progress.get("before"):
        query["_id"] = {"$lt": progress["before"]}
    page = await db.media.find(query).sort("_id", -1).limit(50).to_list(50)
    await decisions(db, page, priority=0)
    await db.mobile_scan_progress.update_one({"_id": VERSION},
        {"$set": {"before": page[-1]["_id"] if page else None}}, upsert=True)


async def loop(api, video=None):
    while True:
        try:
            if video is None:
                await enqueue_page(api.db, os.getenv("KV_SCAN_ARCHIVE", "1") == "1")
                delay = 60
            else:
                delay = 1 if await process(api, video) else 10
        except Exception:
            logging.exception("Private media scan worker will retry")
            delay = 60
        await asyncio.sleep(delay)


async def run(api):
    try:
        await api.db.mobile_scans.create_index([("video", 1), ("state", 1), ("priority", -1), ("ready", 1)])
        await api.db.mobile_scans.create_index("media")
    except Exception:
        logging.exception("Could not initialize scan indexes")
    await asyncio.gather(loop(api), loop(api, False), loop(api, True))
