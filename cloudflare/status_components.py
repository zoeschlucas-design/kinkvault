"""Backend component health for GET /api/health (status bot support).

Adds a components object to the existing health response. Values are only
true, false, "degraded" or null; nothing else (no counts, URLs, errors or
secrets) is ever returned. Results are cached in-process for 60 s.
Worker-owned keys (edge, processors, queues, Vectorize, dead letters) are filled
in by warm-worker.mjs.
"""
import asyncio
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

KEYS = (
    "edge", "ai_processor", "media_processor", "mongodb", "r2", "ksi", "workers_ai",
    "vectors", "vectors_v2", "native_queue", "ai_queue", "media_queue", "native_dead",
    "ai_dead", "media_dead", "cron", "cache", "delivery", "uploads", "ffmpeg",
    "thumbnails", "compression", "upscale", "duplicates", "imports", "reindex",
    "vision", "search", "auth", "messaging",
)
TTL = 60.0
PROBE_TIMEOUT = 3.0
_cache = {"at": 0.0, "value": None}
_lock = None


def funding_mode():
    # Same public availability value as /api/community-funding, no credentials.
    from community_stripe import stripe_mode
    return stripe_mode()


def _clean(value):
    if value is True or value is False or value is None or value == "degraded":
        return value
    return None


async def _guard(coro, timeout=PROBE_TIMEOUT):
    try:
        return _clean(await asyncio.wait_for(coro, timeout=timeout))
    except Exception:
        return False


async def _false():
    return False


def _ffmpeg_ok():
    try:
        try:
            import imageio_ffmpeg
            binary = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            binary = "ffmpeg"
        if not binary:
            return False
        if os.path.sep in binary and not os.path.exists(binary):
            return False
        if os.path.sep not in binary and not shutil.which(binary):
            return False
        result = subprocess.run([binary, "-version"], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=3)
        return result.returncode == 0
    except Exception:
        return False


def _r2_head():
    try:
        if not all(os.environ.get(k) for k in ("R2_ENDPOINT_URL", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")):
            return None  # backend reaches R2 through the Worker bridge; checked at the edge
        import boto3
        from botocore.config import Config
        client = boto3.client(
            "s3", endpoint_url=os.environ["R2_ENDPOINT_URL"],
            aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
            aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"], region_name="auto",
            config=Config(signature_version="s3v4", connect_timeout=2, read_timeout=2,
                          retries={"max_attempts": 1}))
        client.head_bucket(Bucket=os.environ.get("R2_BUCKET_NAME", "kinkvault"))
        return True
    except Exception:
        return False


def _cache_ok():
    folder = Path("/tmp/kv_media_cache")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".kv_health_probe"
        probe.write_bytes(b"1")
        probe.unlink()
        usage = shutil.disk_usage(folder)
        if usage.total and usage.free / usage.total < 0.05:
            return "degraded"
        return True
    except Exception:
        return False


def _upscale_ok():
    here = Path(__file__).resolve().parent
    return (here / "super_resolution.py").is_file() and (here / "models/fsrcnn/FSRCNN_x2.pb").is_file()


def _importable(name):
    try:
        __import__(name)
        return True
    except Exception:
        return False


async def _cron(db):
    row = await db.kv_status_heartbeat.find_one({"_id": "native-tick"}, {"at": 1})
    if not row or not isinstance(row.get("at"), datetime):
        return None  # no tick recorded since this check was deployed
    at = row["at"] if row["at"].tzinfo else row["at"].replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - at).total_seconds()
    if age <= 15 * 60:
        return True
    if age <= 60 * 60:
        return "degraded"
    return False


async def _collection_readable(db, name):
    await db[name].find_one({}, {"_id": 1})
    return True


async def _ksi(db):
    if not _importable("ksi"):
        return False
    return await _collection_readable(db, "ksi_progress")


def _safe(value):
    return False if isinstance(value, BaseException) else _clean(value)


def _imports_status():
    # Remote Imports = RapidSeedbox import (routes /rapidseedbox/* in server.py).
    try:
        import rapidseedbox
    except Exception:
        return False
    try:
        return True if rapidseedbox.enabled() else "degraded"
    except Exception:
        return "degraded"


async def _compute(db, mongo_ok, mongo_ms):
    out = {key: None for key in KEYS}
    out["mongodb"] = True if mongo_ms is None or mongo_ms < 2500 else "degraded"
    if not mongo_ok:
        out["mongodb"] = False
    loop = asyncio.get_running_loop()
    results = await asyncio.gather(
        loop.run_in_executor(None, _ffmpeg_ok),
        loop.run_in_executor(None, _r2_head),
        loop.run_in_executor(None, _cache_ok),
        _guard(_cron(db)) if mongo_ok else _false(),
        _guard(_collection_readable(db, "messages")) if mongo_ok else _false(),
        _guard(_ksi(db)) if mongo_ok else _false(),
        return_exceptions=True)
    ffmpeg, r2, cache, cron, messaging, ksi_ok = [_safe(v) for v in results]
    ffmpeg = ffmpeg is True
    out["ffmpeg"] = ffmpeg
    out["r2"] = r2
    out["cache"] = cache
    out["cron"] = cron
    out["messaging"] = messaging
    out["ksi"] = ksi_ok
    out["reindex"] = ksi_ok
    out["search"] = out["mongodb"] if mongo_ok else False
    pillow = _importable("PIL.Image")
    out["thumbnails"] = pillow and ffmpeg
    out["compression"] = pillow and ffmpeg
    out["upscale"] = _upscale_ok() and ffmpeg
    out["duplicates"] = _importable("duplicate_hash") and ffmpeg
    out["imports"] = _imports_status()
    bridge = bool(os.environ.get("KV_BRIDGE_URL") and os.environ.get("KV_BRIDGE_TOKEN"))
    out["vision"] = bridge
    out["workers_ai"] = bridge
    out["auth"] = bool(os.environ.get("JWT_SECRET"))
    return {key: _clean(out.get(key)) for key in KEYS}


async def components(db, mongo_ok=True, mongo_ms=None):
    global _lock
    now = time.monotonic()
    if _cache["value"] is None or now - _cache["at"] >= TTL:
        if _lock is None:
            _lock = asyncio.Lock()
        async with _lock:
            if _cache["value"] is None or time.monotonic() - _cache["at"] >= TTL:
                try:
                    value = await asyncio.wait_for(_compute(db, mongo_ok, mongo_ms), timeout=6)
                except Exception:
                    value = {key: None for key in KEYS}
                    value["mongodb"] = bool(mongo_ok)
                _cache["value"] = value
                _cache["at"] = time.monotonic()
    cached = dict(_cache["value"])
    if not mongo_ok:
        cached["mongodb"] = False
    elif mongo_ms is not None and mongo_ms >= 2500 and cached.get("mongodb") is True:
        cached["mongodb"] = "degraded"
    return cached


async def record_cron(db):
    try:
        await asyncio.wait_for(db.kv_status_heartbeat.update_one(
            {"_id": "native-tick"}, {"$set": {"at": datetime.now(timezone.utc)}}, upsert=True), timeout=3)
    except Exception:
        pass


HEALTH_OLD = '''    response.headers["X-KinkVault-Database"] = "mongo"
    return {"ok": True, "mode": "cloudflare-native"}
'''

HEALTH_NEW = '''    response.headers["X-KinkVault-Database"] = "mongo"
    response.headers["X-KinkVault-Funding-Mode"] = _kv_status.funding_mode()
    if mobile.mobile_scan.recently_processed():
        response.headers["X-KinkVault-Scan-Activity"] = "recent"
    try:
        _kv_components = await _kv_status.components(
            db, True, (__import__("time").monotonic() - _kv_status_started) * 1000)
    except Exception:
        _kv_components = None
    if _kv_components is None:
        return {"ok": True, "mode": "cloudflare-native"}
    return {"ok": True, "mode": "cloudflare-native", "components": _kv_components}
'''


def install(root, out):
    backend = Path(out) / "backend"
    shutil.copy(Path(root) / "cloudflare" / "status_components.py", backend / "status_components.py")
    path = backend / "server.py"
    text = path.read_text(encoding="utf-8")
    if "_kv_status.components" in text:
        return
    if text.count(HEALTH_OLD) != 1:
        raise RuntimeError("health anchor changed")
    text = text.replace(HEALTH_OLD, HEALTH_NEW, 1)
    anchor = ('async def health(response: StarletteResponse):\n'
              '    try:\n'
              '        record = await asyncio.wait_for(db.media.find_one({}, {"_id": 1}), timeout=7)')
    if text.count(anchor) != 1:
        raise RuntimeError("health start anchor changed")
    text = text.replace(anchor, anchor.replace(
        "    try:\n", '    _kv_status_started = __import__("time").monotonic()\n    try:\n', 1), 1)
    include = "\napp.include_router(api_router)\n"
    if text.count(include) != 1:
        raise RuntimeError("router include anchor changed")
    text = text.replace(include, "\nimport status_components as _kv_status\n" + include, 1)
    cron = ('    if not _cron_authed(request):raise HTTPException(status_code=401,detail="Unauthorized")\n'
            '    async with _native_cron_lock:')
    if text.count(cron) != 1:
        raise RuntimeError("native tick anchor changed")
    text = text.replace(cron, cron.replace("    async with", "    await _kv_status.record_cron(db)\n    async with", 1), 1)
    path.write_text(text, encoding="utf-8")
