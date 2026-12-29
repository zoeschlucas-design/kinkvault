import os
import asyncio
import push
from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

import logging
import uuid
import hashlib
import secrets
import re
import shutil
import socket
import threading
import json
import html as _htmlmod
import bcrypt
import jwt
import requests
import resend
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Annotated

from fastapi import (
    FastAPI, APIRouter, HTTPException, Request, Response, Depends,
    UploadFile, File, Form, Query, Header, BackgroundTasks,
)
from starlette.responses import Response as StarletteResponse, RedirectResponse, StreamingResponse, HTMLResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware
from authlib.integrations.starlette_client import OAuth
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel, Field, EmailStr, BeforeValidator, ConfigDict, field_validator
from bson import ObjectId, Binary

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# Transactional email (Resend) — used for password-reset emails.
RESEND_API_KEY = os.environ.get('RESEND_API_KEY', '')
SENDER_EMAIL = os.environ.get('SENDER_EMAIL', 'no-reply@kinkvault.online')
if RESEND_API_KEY:
    resend.api_key = RESEND_API_KEY

_sync_client = None
def sync_db():
    """Shared synchronous Mongo handle for blocking background tasks."""
    global _sync_client
    if _sync_client is None:
        from pymongo import MongoClient
        _sync_client = MongoClient(os.environ['MONGO_URL'])
    return _sync_client[os.environ['DB_NAME']]

JWT_SECRET = os.environ['JWT_SECRET']
JWT_ALGORITHM = "HS256"
APP_NAME = os.environ.get('APP_NAME', 'kinkvault')

STORAGE_URL = "https://integrations.emergentagent.com/objstore/api/v1/storage"
EMERGENT_KEY = os.environ.get("EMERGENT_LLM_KEY")
storage_key = None

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

app = FastAPI()
from starlette.middleware.gzip import GZipMiddleware
app.add_middleware(GZipMiddleware, minimum_size=1024)
api_router = APIRouter(prefix="/api")

# ---------------------------------------------------------------------------
# OAuth (Google + Discord)
# ---------------------------------------------------------------------------
oauth = OAuth()
if os.environ.get("GOOGLE_CLIENT_ID"):
    oauth.register(
        name="google",
        client_id=os.environ["GOOGLE_CLIENT_ID"],
        client_secret=os.environ["GOOGLE_CLIENT_SECRET"],
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )
if os.environ.get("DISCORD_CLIENT_ID"):
    oauth.register(
        name="discord",
        client_id=os.environ["DISCORD_CLIENT_ID"],
        client_secret=os.environ["DISCORD_CLIENT_SECRET"],
        authorize_url="https://discord.com/oauth2/authorize",
        access_token_url="https://discord.com/api/oauth2/token",
        api_base_url="https://discord.com/api/",
        client_kwargs={"scope": "identify email"},
    )


def external_base(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    return f"{proto}://{host}"

# ---------------------------------------------------------------------------
# Storage helpers
# ---------------------------------------------------------------------------
_r2_client = None

def init_storage():
    """Return a cached boto3 S3 client pointing at Cloudflare R2."""
    global _r2_client
    if _r2_client is not None:
        return _r2_client
    import boto3
    from botocore.config import Config
    _r2_client = boto3.client(
        "s3",
        endpoint_url=os.environ["R2_ENDPOINT_URL"],
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )
    return _r2_client

IMMUTABLE_CACHE = "public, max-age=31536000, immutable"

def put_object(path: str, data: bytes, content_type: str) -> dict:
    client = init_storage()
    client.put_object(Bucket=os.environ["R2_BUCKET_NAME"], Key=path, Body=data,
                      ContentType=content_type, CacheControl=IMMUTABLE_CACHE)
    return {"path": path}

def put_object_stream(path: str, fileobj, content_type: str, size: int) -> dict:
    """Stream a file-like object to R2 without loading it fully into memory."""
    client = init_storage()
    fileobj.seek(0)
    client.upload_fileobj(fileobj, os.environ["R2_BUCKET_NAME"], path,
                          ExtraArgs={"ContentType": content_type, "CacheControl": IMMUTABLE_CACHE})
    return {"path": path}

def get_object(path: str):
    client = init_storage()
    obj = client.get_object(Bucket=os.environ["R2_BUCKET_NAME"], Key=_norm_key(path))
    return obj["Body"].read(), obj.get("ContentType", "application/octet-stream")

def _norm_key(path: str) -> str:
    """Normalise a stored object key. Guards against a leading slash that can creep
    in during migrations (R2 treats '/foo' and 'foo' as different keys)."""
    return (path or "").lstrip("/")

def object_exists(path: str) -> bool:
    """Cheap HEAD check — True if the object is present in R2 (no body download)."""
    try:
        init_storage().head_object(Bucket=os.environ["R2_BUCKET_NAME"], Key=_norm_key(path))
        return True
    except Exception:
        return False

# ---------------------------------------------------------------------------
# Local media cache (enables HTTP Range / video seeking; storage has no range)
# ---------------------------------------------------------------------------
CACHE_DIR = Path("/tmp/kv_media_cache")
CACHE_DIR.mkdir(parents=True, exist_ok=True)
CACHE_MAX_BYTES = 500 * 1024 * 1024  # Hard 500 MB media cache cap

# Media compression (aggressive): shrink stored originals in object storage.
COMPRESS_ENABLED = os.environ.get("COMPRESS_MEDIA", "true").lower() == "true"
IMG_MAX_DIM = 1600
IMG_QUALITY = 72
VIDEO_MAX_H = 720
VIDEO_CRF = "28"

# Chunked upload assembly (bypasses proxy/Cloudflare request-body size limits).
# Sessions + chunks live in MongoDB so uploads work across many backend instances.
CHUNK_DIR = Path("/tmp/kv_chunk_uploads")
CHUNK_DIR.mkdir(parents=True, exist_ok=True)

def _cache_name(storage_path: str) -> str:
    return storage_path.replace("/", "__")

def _cache_budget() -> int:
    # Keep this independent of host/container disk usage; the cache has a
    # predictable hard ceiling regardless of the backing filesystem.
    return CACHE_MAX_BYTES

def _evict_cache(budget: Optional[int] = None):
    budget = _cache_budget() if budget is None else budget
    files = [f for f in CACHE_DIR.glob("*") if f.is_file() and not f.name.endswith(".part")]
    total = sum(f.stat().st_size for f in files)
    if total <= budget:
        return
    files.sort(key=lambda f: f.stat().st_atime)  # oldest accessed first
    for f in files:
        if total <= budget:
            break
        try:
            sz = f.stat().st_size
            f.unlink()
            total -= sz
        except OSError:
            pass

_TMP_PREFIXES = ("pageimp_", "urlimp_", "gdrive_", "seedr_", "tmp")
_TMP_EXTS = (".mp4", ".mov", ".webm", ".mkv", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".part", ".m4v", ".avi")

def _rm(p: Path) -> int:
    try:
        if p.is_dir():
            sz = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
            shutil.rmtree(p, ignore_errors=True)
            return sz
        sz = p.stat().st_size
        p.unlink()
        return sz
    except OSError:
        return 0

def _disk_janitor(max_age: int = 30 * 60) -> int:
    """Remove stale temp/partial files our jobs leave behind; returns bytes freed."""
    now = time.time()
    freed = 0
    for f in CACHE_DIR.glob("*.part"):
        if now - f.stat().st_mtime > 3600:
            freed += _rm(f)
    for d in (CHUNK_DIR, Path("/tmp/kv_upscale")):
        if d.exists():
            for f in d.iterdir():
                if now - f.stat().st_mtime > max_age:
                    freed += _rm(f)
    for f in Path(tempfile.gettempdir()).iterdir():
        try:
            name = f.name
            ours = (f.is_dir() and name.startswith(_TMP_PREFIXES)) or (f.is_file() and name.lower().endswith(_TMP_EXTS))
            if ours and now - f.stat().st_mtime > max_age:
                freed += _rm(f)
        except OSError:
            pass
    _evict_cache()
    return freed

def _janitor_loop():
    while True:
        try:
            freed = _disk_janitor()
            if freed:
                logger.info(f"Disk janitor freed {freed / 1048576:.1f} MB")
        except Exception as e:
            logger.warning(f"Disk janitor failed: {e}")
        time.sleep(1800)

_emergent_sk = {"key": None, "t": 0.0}

def _emergent_storage_key() -> str:
    if not _emergent_sk["key"] or time.time() - _emergent_sk["t"] > 3000:
        r = requests.post(f"{STORAGE_URL}/init", json={"emergent_key": EMERGENT_KEY}, timeout=30)
        r.raise_for_status()
        _emergent_sk.update({"key": r.json()["storage_key"], "t": time.time()})
    return _emergent_sk["key"]

def _fetch_from_emergent(storage_path: str, dest: Path) -> str:
    """Stream a legacy object out of the old Emergent store; returns its content type."""
    with requests.get(f"{STORAGE_URL}/objects/{_norm_key(storage_path)}", headers={"X-Storage-Key": _emergent_storage_key()},
                      timeout=(30, 600), stream=True) as r:
        if r.status_code == 404:
            raise FileNotFoundError(storage_path)
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1024 * 1024):
                f.write(chunk)
        return r.headers.get("Content-Type", "application/octet-stream")

def _copy_forward_to_r2(storage_path: str, local: Path, content_type: str):
    try:
        with open(local, "rb") as f:
            init_storage().upload_fileobj(f, os.environ["R2_BUCKET_NAME"], _norm_key(storage_path), ExtraArgs={"ContentType": content_type, "CacheControl": IMMUTABLE_CACHE})
        _R2_PRESENT[_norm_key(storage_path)] = (time.time(), True)
        logger.info(f"Copied legacy object into R2: {storage_path}")
    except Exception as e:
        logger.warning(f"copy-forward to R2 failed for {storage_path}: {e}")

_R2_PRESENT: dict = {}

def r2_has_cached(storage_path: str) -> bool:
    """HEAD check with memory: present results kept for 6h, missing for 2 min."""
    key = _norm_key(storage_path)
    hit = _R2_PRESENT.get(key)
    if hit and time.time() - hit[0] < (21600 if hit[1] else 120):
        return hit[1]
    ok = object_exists(key)
    if len(_R2_PRESENT) > 50000:
        _R2_PRESENT.clear()
    _R2_PRESENT[key] = (time.time(), ok)
    return ok

def stream_object_to_file(storage_path: str, dest: Path):
    from botocore.exceptions import ClientError
    client = init_storage()
    try:
        client.download_file(os.environ["R2_BUCKET_NAME"], _norm_key(storage_path), str(dest))
        return
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey", "NotFound"):
            raise
    # Not in R2 yet: serve from the old Emergent store, then copy it forward.
    ctype = _fetch_from_emergent(storage_path, dest)
    _copy_forward_to_r2(storage_path, dest, ctype)

def delete_object(path: str):
    """Delete an object from R2. Logs but never raises (best-effort cleanup)."""
    try:
        client = init_storage()
        client.delete_object(Bucket=os.environ["R2_BUCKET_NAME"], Key=path)
    except Exception as e:
        logger.warning(f"delete_object failed for {path}: {e}")

def ensure_cached(storage_path: str) -> Path:
    local = CACHE_DIR / _cache_name(storage_path)
    if local.exists() and local.stat().st_size > 0:
        try:
            os.utime(local, None)  # bump access time for LRU
        except OSError:
            pass
        return local
    tmp = local.with_name(local.name + f".{uuid.uuid4().hex}.part")
    stream_object_to_file(storage_path, tmp)
    os.replace(tmp, local)
    _evict_cache()
    return local

def _invalidate_cache(storage_path: str):
    """Drop the stale local copy after we overwrite the stored object in place."""
    try:
        f = CACHE_DIR / _cache_name(storage_path)
        if f.exists():
            f.unlink()
    except OSError:
        pass

# ---------------------------------------------------------------------------
# Thumbnail / poster generation (Pillow for images, ffmpeg for video posters)
# ---------------------------------------------------------------------------
import subprocess
import tempfile
import time
from PIL import Image, ImageOps, ImageFilter
import io
import imageio_ffmpeg
import ai_engine
import gemini_features
import story_ai
import own_gemini
import own_openai
import own_cloudflare
import ksi
import scraper
import crawler
import discord_import
import gdrive
import remote_browser
import re as _re

THUMB_MAX = 640

def _ffmpeg_bin() -> str:
    try:
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"

# Bound all FFmpeg subprocesses (probes, thumbnails, transcodes and upscales)
# so background media work cannot starve lightweight endpoints such as /health.
_FFMPEG_SEMAPHORE = threading.BoundedSemaphore(2)

def _run_ffmpeg(*args, **kwargs):
    with _FFMPEG_SEMAPHORE:
        return subprocess.run(*args, **kwargs)

def make_image_thumb(data: bytes, webp: bool = False) -> bytes:
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "P", "LA"):
        img = img.convert("RGB")
    img.thumbnail((THUMB_MAX, THUMB_MAX), Image.LANCZOS)
    out = io.BytesIO()
    if webp:
        img.save(out, format="WEBP", quality=80, method=4)
    else:
        img.save(out, format="JPEG", quality=82, optimize=True)
    return out.getvalue()

def make_video_poster(data: bytes, ext: str) -> Optional[bytes]:
    with tempfile.NamedTemporaryFile(suffix=f".{ext}", delete=False) as src:
        src.write(data)
        src_path = src.name
    out_path = src_path + ".jpg"
    ff = _ffmpeg_bin()
    try:
        _run_ffmpeg(
            [ff, "-y", "-ss", "00:00:01", "-i", src_path,
             "-frames:v", "1", "-vf", f"scale={THUMB_MAX}:-2", "-q:v", "4", out_path],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
        )
        if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
            with open(out_path, "rb") as f:
                return f.read()
        # retry at t=0 for very short clips
        _run_ffmpeg(
            [ff, "-y", "-i", src_path, "-frames:v", "1",
             "-vf", f"scale={THUMB_MAX}:-2", "-q:v", "4", out_path],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
        )
        if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
            with open(out_path, "rb") as f:
                return f.read()
    except Exception as e:
        logger.error(f"ffmpeg poster failed: {e}")
    finally:
        for p in (src_path, out_path):
            try:
                os.remove(p)
            except OSError:
                pass
    return None

def generate_and_store_thumb(media_id: str, user_id: str, media_type: str, storage_path: str, ext: str):
    """Blocking: download cached file, build thumbnail, upload, persist thumb_path. Run in background."""
    try:
        local = ensure_cached(storage_path)
        with open(local, "rb") as f:
            raw = f.read()
        if media_type == "image":
            src = raw
        else:
            src = pick_video_poster_bytes(storage_path, ext) or make_video_poster(raw, ext)
        if not src:
            return None
        try:
            thumb, t_ext, t_ct = make_image_thumb(src, webp=True), "webp", "image/webp"
        except Exception:
            thumb, t_ext, t_ct = src, "jpg", "image/jpeg"
        tpath = f"{APP_NAME}/thumbs/{user_id}/{uuid.uuid4()}.{t_ext}"
        result = put_object(tpath, thumb, t_ct)
        sync = sync_db()
        sync.thumbs.insert_one({"storage_path": result["path"], "content_type": t_ct,
                                "is_deleted": False})
        sync.media.update_one({"_id": ObjectId(media_id)}, {"$set": {"thumb_path": result["path"]}})
        return result["path"]
    except Exception as e:
        logger.error(f"Thumbnail generation failed for {media_id}: {e}")
        return None

def _video_duration(path: str) -> Optional[float]:
    """Parse duration (seconds) from ffmpeg stderr."""
    ff = _ffmpeg_bin()
    try:
        r = _run_ffmpeg([ff, "-i", path], stderr=subprocess.PIPE,
                           stdout=subprocess.DEVNULL, timeout=30)
        err = r.stderr.decode("utf-8", "ignore")
        m = _re.search(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)", err)
        if m:
            h, mn, s = m.groups()
            return int(h) * 3600 + int(mn) * 60 + float(s)
    except Exception as e:
        logger.error(f"ffmpeg duration probe failed: {e}")
    return None

def _frame_at(path: str, ts: float) -> Optional[Image.Image]:
    ff = _ffmpeg_bin()
    out = f"{path}.{int(ts*1000)}.jpg"
    try:
        _run_ffmpeg(
            [ff, "-y", "-ss", f"{ts:.2f}", "-i", path, "-frames:v", "1",
             "-vf", f"scale={THUMB_MAX}:-2", "-q:v", "4", out],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
        )
        if os.path.exists(out) and os.path.getsize(out) > 0:
            with open(out, "rb") as f:
                return Image.open(io.BytesIO(f.read()))
    except Exception as e:
        logger.error(f"frame extract at {ts}s failed: {e}")
    finally:
        try:
            os.remove(out)
        except OSError:
            pass
    return None

def _frame_score(img: "Image.Image") -> float:
    """Heuristic 'is this a real content frame' score. Title cards / black frames score low."""
    try:
        from PIL import ImageStat
        small = img.convert("RGB").resize((160, 90))
        gray = small.convert("L")
        detail = ImageStat.Stat(gray).stddev[0]                 # texture/contrast
        rs, gs, bs = ImageStat.Stat(small).stddev               # colour spread
        color = (rs + gs + bs) / 3.0
        mean = ImageStat.Stat(gray).mean[0]
        score = detail + color
        if mean < 22 or mean > 240:        # near-black or blown-out
            score *= 0.25
        if detail < 18:                    # flat solid background (typical title slide)
            score *= 0.4
        return score
    except Exception:
        return 0.0

def pick_video_poster_bytes(storage_path: str, ext: str) -> Optional[bytes]:
    """Choose a representative content frame instead of the opening (often a title slide)."""
    try:
        local = str(ensure_cached(storage_path))
    except Exception:
        return None
    dur = _video_duration(local)
    if not dur or dur < 2:
        best = _frame_at(local, min(1.0, (dur or 2) / 2))
    else:
        # skip the first ~12% (intro/title) and sample across the rest
        start, end = max(dur * 0.12, 1.0), dur * 0.9
        stamps = [start + (end - start) * i / 6 for i in range(7)]
        frames = [(ts, _frame_at(local, ts)) for ts in stamps]
        scored = [(_frame_score(f), f) for _, f in frames if f is not None]
        best = max(scored, key=lambda x: x[0])[1] if scored else None
    if best is None:
        return None
    buf = io.BytesIO()
    best.convert("RGB").save(buf, format="JPEG", quality=85)
    return buf.getvalue()

def _smart_frame_count(dur: Optional[float]) -> int:
    """Pick how many frames to sample based on video length — fewer for short clips
    (cheaper), more for long ones (better coverage)."""
    if not dur or dur < 30:
        return 2
    if dur < 180:
        return 3
    return 4

def _video_frames(storage_path: str, ext: str, n=4) -> list:
    """Sample up to n frames evenly across a video for richer AI tagging.
    Pass n=None (or 'auto') to sample AI metadata timestamps."""
    local = str(ensure_cached(storage_path))
    dur = _video_duration(local)
    if n in (None, "auto"):
        seeks = [ts for ts in (30, 45, 60) if not dur or ts < dur]
        if not seeks:
            seeks = [dur / 2]
        frames = [frame for ts in seeks if (frame := _frame_at(local, ts)) is not None]
        if not frames:
            first = _frame_at(local, 0.0)
            return [first] if first is not None else []
        return frames
    if not dur or dur < 2:
        f = _frame_at(local, 1.0)
        return [f] if f else []
    # evenly spaced timestamps within the middle 90% of the clip
    start, end = dur * 0.05, dur * 0.95
    if n == 1:
        stamps = [(start + end) / 2]
    else:
        step = (end - start) / (n - 1)
        stamps = [start + step * i for i in range(n)]
    frames = [_frame_at(local, ts) for ts in stamps]
    return [f for f in frames if f is not None]

def _pil_for_media(storage_path: str, media_type: str, ext: str):
    """Return a PIL image representing the media (poster frame for video)."""
    local = ensure_cached(storage_path)
    if media_type == "image":
        return Image.open(local)
    with open(local, "rb") as f:
        poster = make_video_poster(f.read(), ext)
    if not poster:
        return None
    return Image.open(io.BytesIO(poster))

import re as _re_gen
_GENERIC_TITLE_PATTERNS = [
    r"^\s*$",
    r"^(imported\s+media|imported\s+from\s+\w+|untitled|no\s*title|title)\b",
    r"^(video|image|photo|photos|picture|pic|clip|movie|media|file|download|upload|export|output|final|trim|reel|story|post)\b",
    r"^img[-_ ]?\d+", r"^dsc[nf]?[-_ ]?\d+", r"^dscn\d+",
    r"^vid[-_ ]?\d+", r"^mov[-_ ]?\d+", r"^mvi[-_ ]?\d+", r"^mah\d+", r"^gopr?\d+", r"^dji[-_ ]?\d+",
    r"^pxl[-_ ]?\d+", r"^photo[-_ ]?\d+", r"^signal[-_ ]?\d+",
    r"^(screen[\s_-]?shot|screenshot|screen[\s_-]?recording)", r"^rpreplay",
    r"^whatsapp\s+(image|video)", r"^telegram", r"^snapchat",
    r"^(inshot|capcut|tiktok|ssstik|snaptik|twitter|fb|facebook|instagram|insta|reddit|tumblr)[-_ ]",
    r"^tmp[-_ ]?\w*\d", r"^temp[-_ ]?\d", r"^untitled",
]
_GENERIC_TITLE_RE = _re_gen.compile("|".join(_GENERIC_TITLE_PATTERNS), _re_gen.IGNORECASE)

# Filename/source markers that can appear anywhere in a raw-filename title.
_FILENAME_MARKER_RE = _re_gen.compile(
    r"(_|-|\b)(scene\s*\d*|mobile|desktop|source|final|fullhd|full|preview|sample|"
    r"trailer|teaser|render|export|output|watermark|nowm|no[-_]?wm|repost|reup|"
    r"part\s*\d+|clip\s*\d+|cut\d*|ver\s*\d+|v\d+|\d{3,4}p|x?264|x?265|hevc|hd|sd)\b",
    _re_gen.IGNORECASE,
)

def _is_generic_title(title: str) -> bool:
    """True when a title looks auto-generated / device-default (IMG_1234, VID_0001,
    Screenshot..., 'Imported media', UUID-ish, a raw filename slug like
    'Unqualified_scene1_mobile' or a random slug like '0haumphsel9e4') and should be
    replaced by an AI-generated title."""
    t = (title or "").strip()
    if not t:
        return True
    if _GENERIC_TITLE_RE.search(t):
        return True
    letters = sum(c.isalpha() for c in t)
    digits = sum(c.isdigit() for c in t)
    if letters < 3:
        return True
    if digits >= letters and digits >= 4:
        return True
    compact = t.replace("-", "").replace("_", "")
    if " " not in t and len(compact) >= 12 and _re_gen.fullmatch(r"[0-9a-fA-F]+", compact):
        return True
    first = t.split()[0].replace("-", "").replace("_", "")
    if len(first) >= 12 and _re_gen.fullmatch(r"[0-9a-fA-F]+", first) and sum(c.isdigit() for c in first) >= 3:
        return True
    # Raw-filename slugs: no real spaces (underscores/dashes act as separators).
    has_space = " " in t
    if not has_space:
        # multi-segment slug: two+ separators, e.g. a_b_c or foo-bar-baz
        if (t.count("_") + t.count("-")) >= 2:
            return True
        # any filename/source marker (…_mobile, …_source, scene1, 1080p, …)
        if _FILENAME_MARKER_RE.search(t):
            return True
        # random-looking slug: long, mixes letters and digits with adjacency
        if len(compact) >= 10 and digits >= 2 and _re_gen.search(r"[A-Za-z]\d|\d[A-Za-z]", t):
            return True
    return False

def _ai_ready() -> bool:
    return own_cloudflare.enabled() or own_openai.enabled() or own_gemini.enabled()

# Per-call token estimates (one vision call = text prompt + one 768px frame + JSON out)
_AI_EST_IN = 1115
_AI_EST_OUT = 200
# USD per 1M tokens (list prices, own key)
_AI_PRICES = {
    "@cf/meta/llama-3.2-11b-vision-instruct": (0.049, 0.676),
    "cloudflare": (0.049, 0.676),
    "gpt-5-mini": (0.25, 2.00),
    "gemini-3-flash-preview": (0.50, 3.00),
    "gemini": (0.50, 3.00),
}

def _ai_active_model() -> str:
    if own_cloudflare.enabled():
        return getattr(own_cloudflare, "VISION_MODEL", "@cf/meta/llama-3.2-11b-vision-instruct")
    if own_openai.enabled():
        return getattr(own_openai, "VISION_MODEL", "gpt-5-mini")
    return os.environ.get("AI_MODEL", "gemini-3-flash-preview")

def _price_for(model: str):
    if model in _AI_PRICES:
        return _AI_PRICES[model]
    for k, v in _AI_PRICES.items():
        if model.startswith(k) or k in model:
            return v
    return (0.50, 3.00)

def record_ai_usage(calls: int):
    """Best-effort, synchronous: log estimated AI vision spend by day + model.
    Token counts are estimates (the model APIs don't return exact image-token usage)."""
    try:
        if calls <= 0:
            return
        model = _ai_active_model()
        pin, pout = _price_for(model)
        est_in = calls * _AI_EST_IN
        est_out = calls * _AI_EST_OUT
        cost = est_in / 1_000_000 * pin + est_out / 1_000_000 * pout
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        sync_db().ai_usage.update_one(
            {"day": day, "model": model},
            {"$inc": {"calls": calls, "est_input_tokens": est_in,
                      "est_output_tokens": est_out, "est_cost_usd": round(cost, 6)}},
            upsert=True)
    except Exception as e:
        logger.warning(f"record_ai_usage failed: {e}")

def analyze_media_ai(media_id: str, storage_path: str, media_type: str, ext: str, raise_errors: bool = False):
    """Blocking: cloud vision auto-tagging + category + caption + AI title for generic names.
    Returns False when no frame could be read; raises on errors when raise_errors=True."""
    """Blocking: cloud vision auto-tagging + category + caption + AI title for generic names.
    Returns False when no frame could be read; raises on errors when raise_errors=True."""
    try:
        if media_type == "video":
            frames = _video_frames(storage_path, ext, n=None)
        else:
            img = _pil_for_media(storage_path, media_type, ext)
            frames = [img] if img is not None else []
        if not frames:
            return False
        result = ai_engine.analyze_media(frames)
        record_ai_usage(len(frames))
        sync = sync_db()
        doc = sync.media.find_one({"_id": ObjectId(media_id)})
        if not doc:
            return
        existing = doc.get("tags", []) or []
        merged = list(dict.fromkeys([*existing, *result["tags"]]))
        updates = {"tags": merged, "ai_analyzed": True}
        # Never clobber previously-good data with blanks (e.g. a per-image refusal on re-tag).
        if result["tags"]:
            updates["ai_tags"] = result["tags"]
        if result.get("category"):
            updates["category"] = result["category"]
        if (result.get("caption") or "").strip():
            updates["ai_caption"] = result["caption"]
        ai_title = (result.get("title") or "").strip()
        if ai_title and _is_generic_title(doc.get("title", "")):
            updates["title"] = ai_title[:200]
            updates["ai_title"] = ai_title[:200]
        sync.media.update_one({"_id": ObjectId(media_id)}, {"$set": updates})
        logger.info(f"AI analyzed {media_id} ({media_type}, {len(frames)} frame(s)): {result['category']} {result['tags']} title={updates.get('title','(kept)')}")
        return True
    except Exception as e:
        logger.error(f"AI analysis failed for {media_id}: {e}")
        if raise_errors:
            raise

def transcode_to_mp4(media_id: str, user_id: str, storage_path: str, ext: str):
    """Blocking: transcode a non-web video (wmv/avi/flv/…) to H.264/AAC mp4, store it and
    repoint the media doc so it plays in an HTML5 <video> tag. Returns (path, ext)."""
    out_path = None
    try:
        local = ensure_cached(storage_path)
        out_path = f"{tempfile.gettempdir()}/{uuid.uuid4().hex}.mp4"
        ff = _ffmpeg_bin()
        _run_ffmpeg(
            [ff, "-y", "-i", str(local), "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
             "-movflags", "+faststart", out_path],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=7200,
        )
        if not (os.path.exists(out_path) and os.path.getsize(out_path) > 0):
            logger.error(f"Transcode produced no output for {media_id} ({ext})")
            return storage_path, ext
        size = os.path.getsize(out_path)
        new_path = f"{APP_NAME}/uploads/{user_id}/{uuid.uuid4()}.mp4"
        with open(out_path, "rb") as fobj:
            result = put_object_stream(new_path, fobj, "video/mp4", size)
        sync = sync_db()
        sync.media.update_one(
            {"_id": ObjectId(media_id)},
            {"$set": {"storage_path": result["path"], "content_type": "video/mp4",
                      "transcoded": True, "original_ext": ext}},
        )
        try:
            os.remove(out_path)
        except OSError:
            pass
        logger.info(f"Transcoded {media_id} {ext}->mp4 ({size} bytes)")
        return result["path"], "mp4"
    except Exception as e:
        logger.error(f"Transcode failed for {media_id} ({ext}): {e}")
        return storage_path, ext
    finally:
        if out_path:
            try:
                os.remove(out_path)
            except OSError:
                pass

def process_video_media(media_id: str, user_id: str, storage_path: str, ext: str):
    """Background: compress/transcode the video (in place) to mp4, then thumbnail + AI on the final file."""
    path, use_ext = storage_path, ext
    if COMPRESS_ENABLED:
        path, use_ext = compress_video(media_id, user_id, storage_path, ext)
    elif ext in NEEDS_TRANSCODE_EXTS:
        path, use_ext = transcode_to_mp4(media_id, user_id, storage_path, ext)
    try:
        generate_and_store_thumb(media_id, user_id, "video", path, use_ext)
    except Exception as e:
        logger.error(f"Thumbnail after transcode failed for {media_id}: {e}")
    try:
        analyze_media_ai(media_id, path, "video", use_ext)
    except Exception as e:
        logger.error(f"AI after transcode failed for {media_id}: {e}")

def process_image_media(media_id: str, user_id: str, storage_path: str, ext: str):
    """Background: compress the image (in place), then thumbnail + AI on the final file."""
    path = storage_path
    if COMPRESS_ENABLED:
        path = compress_image(media_id, user_id, storage_path, ext)
    try:
        generate_and_store_thumb(media_id, user_id, "image", path, ext)
    except Exception as e:
        logger.error(f"Thumbnail failed for {media_id}: {e}")
    try:
        analyze_media_ai(media_id, path, "image", ext)
    except Exception as e:
        logger.error(f"AI failed for {media_id}: {e}")


# ---------------------------------------------------------------------------
# Media compression — shrink stored originals in place (object storage has no
# DELETE, so we PUT the smaller file back to the SAME path to free space).
# ---------------------------------------------------------------------------
def _probe_video(path: str):
    """Return (codec, height, bitrate_kbps) parsed from ffmpeg stderr."""
    ff = _ffmpeg_bin()
    codec = height = bitrate = None
    try:
        r = _run_ffmpeg([ff, "-i", path], stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, timeout=60)
        err = r.stderr.decode("utf-8", "ignore")
        mv = _re.search(r"Video:\s*(\w+)[^\n]*?(\d{2,5})x(\d{2,5})", err)
        if mv:
            codec = mv.group(1).lower()
            height = int(mv.group(3))
        mb = _re.search(r"bitrate:\s*(\d+)\s*kb/s", err)
        if mb:
            bitrate = int(mb.group(1))
    except Exception as e:
        logger.error(f"video probe failed: {e}")
    return codec, height, bitrate

def compress_video(media_id: str, user_id: str, storage_path: str, ext: str):
    """Re-encode/downscale to H.264 720p CRF28 and overwrite in place. Skips
    already-efficient web-playable H.264 <=720p clips. Returns (path, ext)."""
    out_path = None
    try:
        local = ensure_cached(storage_path)
        orig_size = os.path.getsize(local)
        codec, height, bitrate = _probe_video(str(local))
        web_ok = ext not in NEEDS_TRANSCODE_EXTS
        if web_ok and codec == "h264" and height and height <= VIDEO_MAX_H and (bitrate is None or bitrate <= 2000):
            sync_db().media.update_one({"_id": ObjectId(media_id)}, {"$set": {"compressed": "skipped", "size_bytes": orig_size}})
            logger.info(f"compress skip {media_id}: already h264 {height}p {bitrate}kbps")
            return storage_path, ext
        out_path = f"{tempfile.gettempdir()}/{uuid.uuid4().hex}.mp4"
        ff = _ffmpeg_bin()
        vf = f"scale=-2:'min({VIDEO_MAX_H},ih)'"
        _run_ffmpeg(
            [ff, "-y", "-i", str(local), "-vf", vf, "-c:v", "libx264", "-preset", "veryfast",
             "-crf", VIDEO_CRF, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
             "-movflags", "+faststart", out_path],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10800,
        )
        if not (os.path.exists(out_path) and os.path.getsize(out_path) > 0):
            logger.error(f"compress produced no output for {media_id}")
            return storage_path, ext
        new_size = os.path.getsize(out_path)
        if new_size < orig_size or not web_ok:
            with open(out_path, "rb") as fobj:
                put_object_stream(storage_path, fobj, "video/mp4", new_size)
            sync_db().media.update_one({"_id": ObjectId(media_id)}, {"$set": {
                "content_type": "video/mp4", "compressed": True, "original_ext": ext,
                "size_before": orig_size, "size_after": new_size, "size_bytes": new_size,
            }})
            _invalidate_cache(storage_path)
            pct = 100 - int(new_size * 100 / max(orig_size, 1))
            logger.info(f"compressed video {media_id} {orig_size}->{new_size} ({pct}% smaller)")
        else:
            sync_db().media.update_one({"_id": ObjectId(media_id)}, {"$set": {"compressed": "nogain", "size_bytes": orig_size}})
        try:
            os.remove(out_path)
        except OSError:
            pass
        return storage_path, ext
    except Exception as e:
        logger.error(f"compress_video failed for {media_id}: {e}")
        return storage_path, ext
    finally:
        if out_path:
            try:
                os.remove(out_path)
            except OSError:
                pass

def compress_image(media_id: str, user_id: str, storage_path: str, ext: str):
    """Re-encode to JPEG q72 capped at 1600px and overwrite in place. GIFs kept
    as-is (preserve animation). Returns the storage path (unchanged)."""
    try:
        if ext == "gif":
            sync_db().media.update_one({"_id": ObjectId(media_id)}, {"$set": {"compressed": "skipped", "size_bytes": os.path.getsize(ensure_cached(storage_path))}})
            return storage_path
        local = ensure_cached(storage_path)
        orig_size = os.path.getsize(local)
        with open(local, "rb") as f:
            img = Image.open(io.BytesIO(f.read()))
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            bg = Image.new("RGB", img.size, (0, 0, 0))
            bg.paste(img, mask=img.split()[-1])
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
        if max(img.size) > IMG_MAX_DIM:
            img.thumbnail((IMG_MAX_DIM, IMG_MAX_DIM), Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=IMG_QUALITY, optimize=True, progressive=True)
        new = out.getvalue()
        if len(new) < orig_size:
            put_object(storage_path, new, "image/jpeg")
            sync_db().media.update_one({"_id": ObjectId(media_id)}, {"$set": {
                "content_type": "image/jpeg", "compressed": True, "original_ext": ext,
                "size_before": orig_size, "size_after": len(new), "size_bytes": len(new),
            }})
            _invalidate_cache(storage_path)
            logger.info(f"compressed image {media_id} {orig_size}->{len(new)}")
        else:
            sync_db().media.update_one({"_id": ObjectId(media_id)}, {"$set": {"compressed": "nogain", "size_bytes": orig_size}})
        return storage_path
    except Exception as e:
        logger.error(f"compress_image failed for {media_id}: {e}")
        return storage_path


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False

def create_access_token(user_id: str, email: str) -> str:
    payload = {"sub": user_id, "email": email,
               "exp": datetime.now(timezone.utc) + timedelta(days=7), "type": "access"}
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def set_auth_cookie(response: Response, token: str):
    response.set_cookie(key="access_token", value=token, httponly=True,
                        secure=True, samesite="lax", max_age=604800, path="/")

def is_verified(u: Optional[dict]) -> bool:
    return bool(u) and (bool(u.get("verified")) or u.get("role") in ("admin", "moderator"))

# Donator badge tiers by lifetime total donated (USD). Highest reached tier wins.
DONOR_TIERS = [
    {"key": "legend", "label": "Legend", "min": 500, "color": "#FFB020"},
    {"key": "champion", "label": "Champion", "min": 100, "color": "#C084FC"},
    {"key": "patron", "label": "Patron", "min": 25, "color": "#00E5FF"},
    {"key": "supporter", "label": "Supporter", "min": 5, "color": "#FF2A5F"},
]

def donor_tier_for(total) -> Optional[str]:
    total = float(total or 0)
    for t in DONOR_TIERS:
        if total >= t["min"]:
            return t["key"]
    return None

def donor_tier_of(u: Optional[dict]) -> Optional[str]:
    return (u or {}).get("donor_tier") or donor_tier_for((u or {}).get("donated_total", 0))

async def _noop():
    return None

def public_user(u: dict) -> dict:
    return {
        "id": str(u["_id"]),
        "email": u.get("email"),
        "username": u.get("username"),
        "display_name": u.get("display_name") or u.get("username"),
        "bio": u.get("bio", ""),
        "avatar_url": u.get("avatar_url"),
        "role": u.get("role", "user"),
        "verified": is_verified(u),
        "verified_manual": bool(u.get("verified")),
        "donor_tier": donor_tier_of(u),
        "show_activity": u.get("show_activity", True),
        "cover_url": u.get("cover_url"),
        "profile_song": u.get("profile_song"),
        "donated_total": round(float(u.get("donated_total", 0)), 2),
        "banned": u.get("banned", False),
        "email_verified": u.get("email_verified", False),
        "created_at": u.get("created_at"),
    }

_SEEN_AT: dict = {}

async def get_current_user(request: Request) -> dict:
    token = request.cookies.get("access_token")
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Invalid token type")
        user = await db.users.find_one({"_id": ObjectId(payload["sub"])})
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        if user.get("banned"):
            raise HTTPException(status_code=403, detail="This account has been banned")
        uid = payload["sub"]
        if time.time() - _SEEN_AT.get(uid, 0) > 60:
            _SEEN_AT[uid] = time.time()
            await db.users.update_one({"_id": user["_id"]}, {"$set": {"last_active": datetime.now(timezone.utc).isoformat()}})
        return user
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

async def require_admin(request: Request) -> dict:
    user = await get_current_user(request)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user

async def require_staff(request: Request) -> dict:
    user = await get_current_user(request)
    if user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Moderator access required")
    return user

async def optional_user(request: Request) -> Optional[dict]:
    try:
        return await get_current_user(request)
    except HTTPException:
        return None

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------
class RegisterReq(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6)
    username: str = Field(min_length=3, max_length=24)

class LoginReq(BaseModel):
    email: EmailStr
    password: str

class CommentReq(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    parent_id: Optional[str] = None

class ProfileUpdateReq(BaseModel):
    display_name: Optional[str] = None
    bio: Optional[str] = None
    username: Optional[str] = None

class MediaEditReq(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[str] = None

class RoleReq(BaseModel):
    role: str

class BoolReq(BaseModel):
    value: bool

# ---------------------------------------------------------------------------
# Media serialization
# ---------------------------------------------------------------------------
def serialize_media(m: dict, author: Optional[dict] = None, liked: bool = False, saved: bool = False) -> dict:
    pub = not (m.get("is_private") or m.get("hidden"))
    murl = public_media_url if pub else media_url
    return {
        "id": str(m["_id"]),
        "saved": saved,
        "title": m.get("title", ""),
        "description": m.get("description", ""),
        "media_type": m.get("media_type"),
        "storage_path": m.get("storage_path"),
        "processing": bool(m.get("media_type") == "video" and not m.get("thumb_path")),
        "thumb_url": (murl(m["thumb_path"]) if m.get("thumb_path") else None),
        "tags": m.get("tags", []),
        "category": m.get("category"),
        "ai_caption": m.get("ai_caption", ""),
        "author_id": m.get("author_id"),
        "author_username": (author or {}).get("username") if author else m.get("author_username"),
        "author_avatar": (author or {}).get("avatar_url") if author else None,
        "author_display_name": ((author or {}).get("display_name") or (author or {}).get("username")) if author else None,
        "author_verified": is_verified(author),
        "author_donor_tier": donor_tier_of(author),
        "reblogs_count": m.get("reblogs_count", 0),
        "reblogged": False,
        "publish_at": m.get("publish_at"),
        "tagged_users": m.get("tagged_users", []),
        "likes_count": m.get("likes_count", 0),
        "comments_count": m.get("comments_count", 0),
        "views": m.get("views", 0),
        "liked": liked,
        "featured": m.get("featured", False),
        "hidden": m.get("hidden", False),
        "is_private": m.get("is_private", False),
        "comments_locked": m.get("comments_locked", False),
        "allow_download": m.get("allow_download", True),
        "is_set": bool(m.get("is_set")) and len(m.get("assets") or []) > 1,
        "asset_count": len(m.get("assets") or []) or 1,
        "cover_index": m.get("cover_index", 0),
        "assets": [
            {"url": murl(a["storage_path"]),
             "thumb_url": murl(a["thumb_path"]) if a.get("thumb_path") else None,
             "media_type": a.get("media_type", "image")}
            for a in (m.get("assets") or [])
        ],
        "created_at": m.get("created_at"),
    }

def media_url(path: str) -> str:
    return f"/api/files/{path}"

def public_media_url(path: str) -> str:
    """For PUBLIC assets: serve straight from the Cloudflare-fronted R2 custom domain
    (when verified) so the edge caches the bytes and the origin isn't hit per asset.
    Falls back to the authenticated proxy path if no public domain is configured."""
    try:
        base = _public_base()
        if base:
            return f"{base}/{_norm_key(path)}"
    except Exception:
        pass
    return f"/api/files/{path}"

def full_media_url(doc: dict) -> str:
    """Top-level full-res URL: direct CDN for public media, authenticated proxy otherwise."""
    if doc.get("is_private") or doc.get("hidden"):
        return media_url(doc["storage_path"])
    return public_media_url(doc["storage_path"])

# ---------------------------------------------------------------------------
# Auth endpoints
# ---------------------------------------------------------------------------
@api_router.post("/auth/register")
async def register(req: RegisterReq, response: Response, request: Request):
    email = req.email.lower()
    if await db.users.find_one({"email": email}):
        raise HTTPException(status_code=400, detail="Email already registered")
    uname = req.username.strip().lower().replace(" ", "_")
    if await db.users.find_one({"username": uname}):
        raise HTTPException(status_code=400, detail="Username already taken")
    doc = {
        "email": email,
        "password_hash": hash_password(req.password),
        "username": uname,
        "display_name": req.username.strip(),
        "bio": "",
        "avatar_url": None,
        "role": "user",
        "email_verified": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    res = await db.users.insert_one(doc)
    doc["_id"] = res.inserted_id
    try:
        await _create_and_send_verification(str(res.inserted_id), email, req.username.strip(), _origin_from_request(request))
    except Exception as e:
        logger.error(f"verification email failed: {e}")
    token = create_access_token(str(res.inserted_id), email)
    set_auth_cookie(response, token)
    return {"user": public_user(doc), "token": token}

@api_router.post("/auth/login")
async def login(req: LoginReq, response: Response):
    email = req.email.lower()
    user = await db.users.find_one({"email": email})
    if not user or not verify_password(req.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if user.get("banned"):
        raise HTTPException(status_code=403, detail="This account has been banned")
    token = create_access_token(str(user["_id"]), email)
    set_auth_cookie(response, token)
    return {"user": public_user(user), "token": token}

@api_router.post("/auth/logout")
async def logout(response: Response):
    response.delete_cookie("access_token", path="/")
    return {"ok": True}

@api_router.get("/auth/me")
async def me(user: dict = Depends(get_current_user)):
    return {"user": public_user(user)}

@api_router.put("/auth/profile")
async def update_profile(req: ProfileUpdateReq, user: dict = Depends(get_current_user)):
    updates = {}
    if req.display_name is not None:
        updates["display_name"] = req.display_name.strip()
    if req.bio is not None:
        updates["bio"] = req.bio.strip()
    if req.username is not None:
        new_uname = "".join(c for c in req.username.strip().lower().replace(" ", "_") if c.isalnum() or c == "_")
        if len(new_uname) < 3 or len(new_uname) > 24:
            raise HTTPException(status_code=400, detail="Username must be 3-24 characters (letters, numbers, _)")
        if new_uname != user.get("username"):
            existing = await db.users.find_one({"username": new_uname})
            if existing:
                raise HTTPException(status_code=400, detail="Username already taken")
            updates["username"] = new_uname
            # propagate denormalized username
            await db.media.update_many({"author_id": str(user["_id"])}, {"$set": {"author_username": new_uname}})
            await db.comments.update_many({"user_id": str(user["_id"])}, {"$set": {"username": new_uname}})
            await db.media.update_many({"tagged_users.id": str(user["_id"])}, {"$set": {"tagged_users.$[t].username": new_uname}},
                                       array_filters=[{"t.id": str(user["_id"])}])
    if updates:
        await db.users.update_one({"_id": user["_id"]}, {"$set": updates})
    fresh = await db.users.find_one({"_id": user["_id"]})
    return {"user": public_user(fresh)}

@api_router.post("/auth/avatar")
async def upload_avatar(file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    ct = file.content_type or ""
    if not ct.startswith("image"):
        raise HTTPException(status_code=400, detail="Avatar must be an image")
    ext = (file.filename.split(".")[-1] if "." in file.filename else "jpg").lower()
    path = f"{APP_NAME}/avatars/{str(user['_id'])}/{uuid.uuid4()}.{ext}"
    data = await file.read()
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Avatar must be under 5 MB")
    result = put_object(path, data, ct)
    await db.avatars.insert_one({
        "storage_path": result["path"], "user_id": str(user["_id"]),
        "content_type": ct, "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    url = media_url(result["path"])
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"avatar_url": url}})
    await db.comments.update_many({"user_id": str(user["_id"])}, {"$set": {"avatar_url": url}})
    fresh = await db.users.find_one({"_id": user["_id"]})
    return {"user": public_user(fresh), "avatar_url": url}


@api_router.post("/auth/cover")
async def upload_cover(file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    ct = file.content_type or ""
    if not ct.startswith("image"):
        raise HTTPException(status_code=400, detail="Cover must be an image")
    data = await file.read()
    if len(data) > 12 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Cover must be under 12 MB")
    ext = (file.filename.split(".")[-1] if "." in file.filename else "jpg").lower()
    result = put_object(f"{APP_NAME}/covers/{str(user['_id'])}/{uuid.uuid4()}.{ext}", data, ct)
    # Register the file so /api/files/{path} will serve it (it only serves known paths)
    await db.avatars.insert_one({"storage_path": result["path"], "user_id": str(user["_id"]),
                                 "content_type": ct, "is_deleted": False, "kind": "cover",
                                 "created_at": datetime.now(timezone.utc).isoformat()})
    url = media_url(result["path"])
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"cover_url": url}})
    return {"user": public_user(await db.users.find_one({"_id": user["_id"]})), "cover_url": url}


@api_router.delete("/auth/cover")
async def remove_cover(user: dict = Depends(get_current_user)):
    await db.users.update_one({"_id": user["_id"]}, {"$unset": {"cover_url": ""}})
    return {"ok": True}


def _parse_song(url: str) -> Optional[dict]:
    from urllib.parse import urlparse, parse_qs
    u = urlparse(url.strip())
    host = (u.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    if host in ("youtu.be",):
        vid = u.path.strip("/").split("/")[0]
    elif host.endswith("youtube.com"):
        vid = parse_qs(u.query).get("v", [None])[0] or (u.path.split("/")[2] if u.path.startswith(("/shorts/", "/embed/", "/live/")) else None)
    else:
        vid = None
    if vid and re.fullmatch(r"[A-Za-z0-9_-]{6,20}", vid):
        return {"provider": "youtube", "id": vid, "url": url}
    if host == "open.spotify.com":
        m = re.search(r"/(track|album|playlist|episode)/([A-Za-z0-9]{10,40})", u.path)
        if m:
            return {"provider": "spotify", "id": f"{m.group(1)}/{m.group(2)}", "url": url}
    if host in ("soundcloud.com", "on.soundcloud.com") and len(u.path) > 1:
        return {"provider": "soundcloud", "id": None, "url": f"https://{host}{u.path}"}
    return None


class SongReq(BaseModel):
    url: str
    title: Optional[str] = None


@api_router.put("/auth/profile-song")
async def set_profile_song(req: SongReq, user: dict = Depends(get_current_user)):
    song = _parse_song(req.url[:500])
    if not song:
        raise HTTPException(status_code=400, detail="Paste a Spotify, YouTube or SoundCloud link")
    song["title"] = (req.title or "").strip()[:100] or None
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"profile_song": song}})
    return {"profile_song": song}


@api_router.delete("/auth/profile-song")
async def remove_profile_song(user: dict = Depends(get_current_user)):
    await db.users.update_one({"_id": user["_id"]}, {"$unset": {"profile_song": ""}})
    return {"ok": True}

# ---------------------------------------------------------------------------
# OAuth login (Google + Discord)
# ---------------------------------------------------------------------------
async def unique_username(base: str) -> str:
    base = (base or "user").strip().lower().replace(" ", "_")
    base = "".join(c for c in base if c.isalnum() or c == "_")[:20] or "user"
    candidate = base
    i = 0
    while await db.users.find_one({"username": candidate}):
        i += 1
        candidate = f"{base}{i}"
    return candidate

async def upsert_social_user(email: str, name: str, avatar_url, provider: str, provider_id: str) -> dict:
    email = email.lower().strip()
    provider_field = "google_sub" if provider == "google" else "discord_id"
    user = await db.users.find_one({"$or": [{"email": email}, {provider_field: provider_id}]})
    now = datetime.now(timezone.utc).isoformat()
    if user:
        updates = {provider_field: provider_id}
        if not user.get("avatar_url") and avatar_url:
            updates["avatar_url"] = avatar_url
        await db.users.update_one({"_id": user["_id"]}, {"$set": updates})
        return await db.users.find_one({"_id": user["_id"]})
    username = await unique_username(name or email.split("@")[0])
    doc = {
        "email": email,
        "password_hash": None,
        "username": username,
        "display_name": name or username,
        "bio": "",
        "avatar_url": avatar_url,
        "role": "user",
        provider_field: provider_id,
        "created_at": now,
    }
    res = await db.users.insert_one(doc)
    doc["_id"] = res.inserted_id
    return doc

def oauth_success_redirect(request: Request, user: dict) -> RedirectResponse:
    token = create_access_token(str(user["_id"]), user["email"])
    resp = RedirectResponse(f"{external_base(request)}/auth/callback", status_code=302)
    resp.set_cookie(key="access_token", value=token, httponly=True,
                    secure=True, samesite="lax", max_age=604800, path="/")
    return resp

_SOCIAL_LINK_PROVIDERS = {
    "vimeo": ("https://api.vimeo.com/oauth/authorize", "public"),
    "facebook": ("https://www.facebook.com/v24.0/dialog/oauth", "public_profile"),
    "instagram": ("https://www.instagram.com/oauth/authorize", "instagram_business_basic"),
    "tiktok": ("https://www.tiktok.com/v2/auth/authorize/", "user.info.basic"),
}


def _social_link_config(provider):
    from cryptography.fernet import Fernet

    if provider not in _SOCIAL_LINK_PROVIDERS:
        return None
    client_id = os.getenv(provider.upper() + "_CLIENT_ID")
    secret = os.getenv(provider.upper() + "_CLIENT_SECRET")
    key = os.getenv("SOCIAL_LINK_ENCRYPTION_KEY")
    origin = os.getenv("PUBLIC_APP_URL")
    if not all((client_id, secret, key, origin)) or not origin.startswith("https://"):
        return None
    try:
        cipher = Fernet(key.encode("ascii"))
    except (ValueError, UnicodeError):
        return None
    return client_id, secret, cipher, f"{origin.rstrip('/')}/api/social-accounts/{provider}/callback"


@api_router.get("/social-accounts")
async def list_linked_social_accounts(response: Response, user: dict = Depends(get_current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    fields = {f"{provider}.display_name": 1 for provider in _SOCIAL_LINK_PROVIDERS}
    row = await db.social_account_links.find_one({"_id": str(user["_id"])}, fields) or {}
    return {provider: {"available": _social_link_config(provider) is not None, "account": row.get(provider)}
            for provider in _SOCIAL_LINK_PROVIDERS}


@api_router.post("/social-accounts/{provider}/start")
async def start_social_link(provider: str, response: Response, user: dict = Depends(get_current_user)):
    import hashlib
    import secrets
    from urllib.parse import urlencode

    config = _social_link_config(provider)
    if not config:
        raise HTTPException(status_code=503, detail="Account linking is unavailable for this provider.")
    client_id, _, _, callback = config
    state = secrets.token_urlsafe(32)
    state_hash = hashlib.sha256(state.encode()).hexdigest()
    await db.social_account_links.update_one({"_id": str(user["_id"])}, {"$set": {
        f"{provider}_pending": {"state_hash": state_hash, "expires_at": time.time() + 600}
    }}, upsert=True)
    response.headers["Cache-Control"] = "private, no-store"
    endpoint, scope = _SOCIAL_LINK_PROVIDERS[provider]
    client_field = "client_key" if provider == "tiktok" else "client_id"
    params = {client_field: client_id, "redirect_uri": callback, "response_type": "code",
              "scope": scope, "state": state}
    if provider == "instagram":
        params["enable_fb_login"] = "0"
    return {"url": endpoint + "?" + urlencode(params)}


async def _social_account_token(client, provider, client_id, secret, callback, code):
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": callback}
    if provider == "vimeo":
        result = await client.post("https://api.vimeo.com/oauth/access_token",
                                   data=form, auth=(client_id, secret))
        profile_url, params, name_field = "https://api.vimeo.com/me", {}, "name"
    elif provider == "facebook":
        result = await client.post("https://graph.facebook.com/v24.0/oauth/access_token",
                                   data={**form, "client_id": client_id, "client_secret": secret})
        profile_url, params, name_field = "https://graph.facebook.com/v24.0/me", {"fields": "name"}, "name"
    elif provider == "instagram":
        result = await client.post("https://api.instagram.com/oauth/access_token",
                                   data={**form, "client_id": client_id, "client_secret": secret})
        profile_url, params, name_field = "https://graph.instagram.com/v24.0/me", {"fields": "username"}, "username"
    else:
        result = await client.post("https://open.tiktokapis.com/v2/oauth/token/",
                                   data={**form, "client_key": client_id, "client_secret": secret})
        profile_url, params, name_field = "https://open.tiktokapis.com/v2/user/info/", {"fields": "display_name"}, "display_name"
    result.raise_for_status()
    token = result.json()["access_token"]
    profile = await client.get(profile_url, params=params, headers={"Authorization": "Bearer " + token})
    profile.raise_for_status()
    body = profile.json()
    if provider == "tiktok":
        body = body["data"]["user"]
    return token, str(body[name_field])[:200]


@api_router.get("/social-accounts/{provider}/callback")
async def finish_social_link(provider: str, state: str = "", code: str = "",
                             user: dict = Depends(get_current_user)):
    import hashlib
    import httpx

    def back(status):
        return RedirectResponse("/import?mode=social&connection=" + status, status_code=303,
                                headers={"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"})

    config = _social_link_config(provider)
    if not config or not code or not state or len(state) > 128 or len(code) > 4096:
        return back("failed")
    client_id, secret, cipher, callback = config
    pending = f"{provider}_pending"
    state_hash = hashlib.sha256(state.encode()).hexdigest()
    owner = {"_id": str(user["_id"]), f"{pending}.state_hash": state_hash}
    claim = await db.social_account_links.update_one(
        {**owner, f"{pending}.expires_at": {"$gt": time.time()}, f"{pending}.used": {"$ne": True}},
        {"$set": {f"{pending}.used": True}})
    if not claim.modified_count:
        return back("failed")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            token, name = await _social_account_token(client, provider, client_id, secret, callback, code)
        account = {"display_name": name, "token": cipher.encrypt(token.encode()).decode("ascii")}
        saved = await db.social_account_links.update_one(
            {**owner, f"{pending}.used": True},
            {"$set": {provider: account}, "$unset": {pending: ""}})
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        return back("failed")
    return back("linked" if saved.modified_count else "failed")


@api_router.delete("/social-accounts/{provider}")
async def unlink_social_account(provider: str, response: Response, user: dict = Depends(get_current_user)):
    if provider not in _SOCIAL_LINK_PROVIDERS:
        raise HTTPException(status_code=404, detail="Unknown social provider.")
    await db.social_account_links.update_one({"_id": str(user["_id"])},
                                            {"$unset": {provider: "", f"{provider}_pending": ""}})
    response.headers["Cache-Control"] = "private, no-store"
    return {"ok": True}


@api_router.get("/auth/{provider}/start")
async def oauth_start(provider: str, request: Request):
    if provider not in ("google", "discord") or not hasattr(oauth, provider):
        raise HTTPException(status_code=404, detail="Provider not configured")
    client = getattr(oauth, provider)
    redirect_uri = f"{external_base(request)}/api/auth/{provider}/callback"
    return await client.authorize_redirect(request, redirect_uri)

@api_router.get("/auth/google/callback")
async def google_callback(request: Request):
    try:
        token = await oauth.google.authorize_access_token(request)
        profile = token.get("userinfo") or {}
        if not profile.get("email"):
            raise ValueError("No email from Google")
        user = await upsert_social_user(
            email=profile["email"], name=profile.get("name"),
            avatar_url=profile.get("picture"), provider="google", provider_id=profile["sub"],
        )
        return oauth_success_redirect(request, user)
    except Exception as e:
        logger.error(f"Google OAuth failed: {e}")
        return RedirectResponse(f"{external_base(request)}/login?error=google", status_code=302)

@api_router.get("/auth/discord/callback")
async def discord_callback(request: Request):
    try:
        token = await oauth.discord.authorize_access_token(request)
        resp = await oauth.discord.get("users/@me", token=token)
        profile = resp.json()
        if not profile.get("email"):
            raise ValueError("No email from Discord")
        avatar = (f"https://cdn.discordapp.com/avatars/{profile['id']}/{profile['avatar']}.png"
                  if profile.get("avatar") else None)
        user = await upsert_social_user(
            email=profile["email"], name=profile.get("global_name") or profile.get("username"),
            avatar_url=avatar, provider="discord", provider_id=profile["id"],
        )
        return oauth_success_redirect(request, user)
    except Exception as e:
        logger.error(f"Discord OAuth failed: {e}")
        return RedirectResponse(f"{external_base(request)}/login?error=discord", status_code=302)

@api_router.get("/auth/token")
async def token_from_cookie(request: Request):
    token = request.cookies.get("access_token")
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {"token": token}


# ---------------------------------------------------------------------------
# Media endpoints
# ---------------------------------------------------------------------------
MIME = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif",
    "webp": "image/webp", "mp4": "video/mp4", "webm": "video/webm", "mov": "video/quicktime",
    "mkv": "video/x-matroska", "avi": "video/x-msvideo", "m4v": "video/x-m4v",
    "mpeg": "video/mpeg", "mpg": "video/mpeg", "wmv": "video/x-ms-wmv", "flv": "video/x-flv",
    "ts": "video/mp2t", "3gp": "video/3gpp", "ogv": "video/ogg", "vob": "video/mpeg",
}
# All recognised video extensions.
VIDEO_EXTS = {"mp4", "webm", "mov", "mkv", "avi", "m4v", "mpeg", "mpg",
              "wmv", "flv", "ts", "3gp", "ogv", "vob", "divx"}
# Formats browsers can't reliably play in an HTML5 <video> tag — transcode to mp4.
NEEDS_TRANSCODE_EXTS = {"wmv", "avi", "flv", "mkv", "mpeg", "mpg", "ts", "3gp", "ogv", "vob", "divx"}

@api_router.post("/media")
async def upload_media(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    title: str = Form(...),
    description: str = Form(""),
    tags: str = Form(""),
    user: dict = Depends(get_current_user),
):
    ext = (file.filename.split(".")[-1] if "." in file.filename else "bin").lower()
    content_type = file.content_type or MIME.get(ext, "application/octet-stream")
    if content_type.startswith("video") or ext in VIDEO_EXTS:
        media_type = "video"
        if not content_type.startswith("video"):
            content_type = MIME.get(ext, "video/mp4")
    else:
        media_type = "image"
    path = f"{APP_NAME}/uploads/{str(user['_id'])}/{uuid.uuid4()}.{ext}"
    # Determine size without loading into memory (UploadFile spools large files to disk)
    spooled = file.file
    spooled.seek(0, os.SEEK_END)
    size = spooled.tell()
    spooled.seek(0)
    try:
        result = await run_in_threadpool(put_object_stream, path, spooled, content_type, size)
    except Exception as e:
        logger.error(f"Upload to storage failed ({size} bytes): {e}")
        raise HTTPException(status_code=502, detail="Storage upload failed. The file may be too large.")
    tag_list = [t.strip().lower() for t in tags.split(",") if t.strip()]
    doc = {
        "title": title.strip(),
        "description": description.strip(),
        "media_type": media_type,
        "storage_path": result["path"],
        "content_type": content_type,
        "tags": tag_list,
        "author_id": str(user["_id"]),
        "author_username": user["username"],
        "likes_count": 0,
        "comments_count": 0,
        "views": 0,
        "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    res = await db.media.insert_one(doc)
    doc["_id"] = res.inserted_id
    asyncio.create_task(notify_new_post(doc))
    if media_type == "video":
        background_tasks.add_task(process_video_media, str(res.inserted_id),
                                 str(user["_id"]), result["path"], ext)
    else:
        background_tasks.add_task(process_image_media, str(res.inserted_id),
                                 str(user["_id"]), result["path"], ext)
    out = serialize_media(doc, author=user)
    out["url"] = full_media_url(doc)
    return out

def _make_asset_thumb(user_id: str, storage_path: str, media_type: str, ext: str):
    """Build + store a thumbnail for ONE set asset; returns its thumb path (or None).
    Does not touch the parent media doc (sets manage their own per-asset thumbs)."""
    try:
        local = ensure_cached(storage_path)
        with open(local, "rb") as f:
            data = f.read()
        thumb = make_image_thumb(data) if media_type == "image" else make_video_poster(data, ext)
        if not thumb:
            return None
        tpath = f"{APP_NAME}/thumbs/{user_id}/{uuid.uuid4()}.jpg"
        put_object(tpath, thumb, "image/jpeg")
        sync_db().thumbs.insert_one({"storage_path": tpath, "content_type": "image/jpeg", "is_deleted": False})
        return tpath
    except Exception as e:
        logger.error(f"Set asset thumb failed ({storage_path}): {e}")
        return None

def process_set_media(media_id: str, user_id: str, assets: list):
    """Background: thumbnail every asset in a set, set the cover thumb on the doc,
    then AI-tag the whole set from its first image (fallback: first asset)."""
    sync = sync_db()
    new_assets = []
    cover_thumb = None
    for a in assets:
        tp = _make_asset_thumb(user_id, a["storage_path"], a["media_type"], a["ext"])
        new_assets.append({**a, "thumb_path": tp})
        if cover_thumb is None and tp:
            cover_thumb = tp
    updates = {"assets": new_assets}
    if cover_thumb:
        updates["thumb_path"] = cover_thumb
    sync.media.update_one({"_id": ObjectId(media_id)}, {"$set": updates})
    ai_asset = next((a for a in assets if a["media_type"] == "image"), assets[0] if assets else None)
    if ai_asset:
        try:
            analyze_media_ai(media_id, ai_asset["storage_path"], ai_asset["media_type"], ai_asset["ext"])
        except Exception as e:
            logger.error(f"Set AI failed for {media_id}: {e}")

@api_router.post("/media/set")
async def upload_media_set(
    background_tasks: BackgroundTasks,
    files: List[UploadFile] = File(...),
    title: str = Form(...),
    description: str = Form(""),
    tags: str = Form(""),
    is_private: bool = Form(False),
    user: dict = Depends(get_current_user),
):
    """Create ONE post (album/set) from multiple images/videos. Stored as a single
    media doc with an `assets` array; the first file is the cover."""
    if not title.strip():
        raise HTTPException(status_code=400, detail="Title required")
    if len(files) < 2:
        raise HTTPException(status_code=400, detail="A set needs at least 2 files")
    if len(files) > 30:
        raise HTTPException(status_code=400, detail="A set can hold at most 30 files")
    assets = []
    for f in files:
        ext = (f.filename.split(".")[-1] if "." in (f.filename or "") else "bin").lower()
        media_type, content_type = _media_type_for(ext, f.content_type)
        path = f"{APP_NAME}/uploads/{str(user['_id'])}/{uuid.uuid4()}.{ext}"
        spooled = f.file
        spooled.seek(0, os.SEEK_END)
        size = spooled.tell()
        spooled.seek(0)
        try:
            result = await run_in_threadpool(put_object_stream, path, spooled, content_type, size)
        except Exception as e:
            logger.error(f"Set upload to storage failed ({size} bytes): {e}")
            raise HTTPException(status_code=502, detail="Storage upload failed. A file may be too large.")
        assets.append({"storage_path": result["path"], "content_type": content_type,
                       "media_type": media_type, "ext": ext, "order": len(assets), "thumb_path": None})
    cover = assets[0]
    tag_list = [t.strip().lower() for t in tags.split(",") if t.strip()]
    doc = {
        "title": title.strip(),
        "description": description.strip(),
        "media_type": cover["media_type"],
        "storage_path": cover["storage_path"],
        "content_type": cover["content_type"],
        "is_set": True,
        "assets": assets,
        "tags": tag_list,
        "author_id": str(user["_id"]),
        "author_username": user["username"],
        "likes_count": 0,
        "comments_count": 0,
        "views": 0,
        "is_deleted": False,
        "is_private": bool(is_private),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    res = await db.media.insert_one(doc)
    doc["_id"] = res.inserted_id
    asyncio.create_task(notify_new_post(doc))
    background_tasks.add_task(process_set_media, str(res.inserted_id), str(user["_id"]), assets)
    out = serialize_media(doc, author=user)
    out["url"] = full_media_url(doc)
    return out

class ChunkInitReq(BaseModel):
    filename: str
    size: int
    title: str
    description: str = ""
    tags: str = ""
    content_type: Optional[str] = None

def _media_type_for(ext: str, content_type: str):
    ct = content_type or MIME.get(ext, "application/octet-stream")
    if ct.startswith("video") or ext in VIDEO_EXTS:
        if not ct.startswith("video"):
            ct = MIME.get(ext, "video/mp4")
        return "video", ct
    return "image", ct

@api_router.post("/upload/init")
async def upload_init(req: ChunkInitReq, user: dict = Depends(get_current_user)):
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="Title required")
    upload_id = uuid.uuid4().hex
    logger.info(f"upload/init user={user['_id']} role={user.get('role','user')} file={req.filename!r} size={req.size} upload_id={upload_id}")
    await db.upload_sessions.insert_one({
        "upload_id": upload_id, "user_id": str(user["_id"]), "username": user["username"],
        "filename": req.filename, "size": int(req.size), "title": req.title,
        "description": req.description, "tags": req.tags, "content_type": req.content_type,
        "created_at": datetime.now(timezone.utc),  # BSON date for TTL cleanup
    })
    return {"upload_id": upload_id}

@api_router.post("/upload/chunk/{upload_id}")
async def upload_chunk(upload_id: str, request: Request, index: int = 0, user: dict = Depends(get_current_user)):
    # Shared session store (works across multiple backend instances)
    session = await db.upload_sessions.find_one({"upload_id": upload_id, "user_id": str(user["_id"])})
    if not session:
        raise HTTPException(status_code=404, detail="Upload session not found")
    body = await request.body()
    if body:
        await db.upload_chunks.update_one(
            {"upload_id": upload_id, "index": int(index)},
            {"$set": {"upload_id": upload_id, "index": int(index),
                      "data": Binary(body), "created_at": datetime.now(timezone.utc)}},
            upsert=True,
        )
    return {"index": int(index), "size": len(body)}

@api_router.post("/upload/complete/{upload_id}")
async def upload_complete(upload_id: str, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)):
    session = await db.upload_sessions.find_one({"upload_id": upload_id, "user_id": str(user["_id"])})
    if not session:
        raise HTTPException(status_code=404, detail="Upload session not found")
    local_part = CHUNK_DIR / f"{upload_id}.part"
    try:
        # assemble chunks (from shared DB) in order, streaming to a local temp file
        actual = 0
        with open(local_part, "wb") as f:
            cursor = db.upload_chunks.find({"upload_id": upload_id}).sort("index", 1)
            async for ch in cursor:
                data = ch.get("data")
                if data:
                    f.write(data)
                    actual += len(data)
        if actual == 0:
            raise HTTPException(status_code=400, detail="No data received")
        filename = session.get("filename") or "upload"
        ext = (filename.rsplit(".", 1)[-1] if "." in filename else "bin").lower()
        media_type, content_type = _media_type_for(ext, session.get("content_type"))
        storage_path = f"{APP_NAME}/uploads/{session['user_id']}/{uuid.uuid4()}.{ext}"
        with open(local_part, "rb") as fobj:
            try:
                result = await run_in_threadpool(put_object_stream, storage_path, fobj, content_type, actual)
            except Exception as e:
                logger.error(f"Chunked upload to storage failed ({actual} bytes): {e}")
                raise HTTPException(status_code=502, detail="Storage upload failed.")
        tag_list = [t.strip().lower() for t in (session.get("tags") or "").split(",") if t.strip()]
        return await _create_uploaded_media(session, result["path"], media_type, content_type, ext, actual, background_tasks)
    finally:
        try:
            os.remove(local_part)
        except OSError:
            pass
        await db.upload_chunks.delete_many({"upload_id": upload_id})
        await db.upload_sessions.delete_one({"upload_id": upload_id})

async def _create_uploaded_media(session: dict, storage_path: str, media_type: str, content_type: str, ext: str, size: int, background_tasks: BackgroundTasks):
    tag_list = [t.strip().lower() for t in (session.get("tags") or "").split(",") if t.strip()]
    doc = {
        "title": session["title"].strip(),
        "description": (session.get("description") or "").strip(),
        "media_type": media_type,
        "storage_path": storage_path,
        "content_type": content_type,
        "tags": tag_list,
        "author_id": session["user_id"],
        "author_username": session["username"],
        "likes_count": 0,
        "comments_count": 0,
        "views": 0,
        "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    res = await db.media.insert_one(doc)
    doc["_id"] = res.inserted_id
    asyncio.create_task(notify_new_post(doc))
    logger.info(f"upload OK user={session['user_id']} media={res.inserted_id} type={media_type} ext={ext} bytes={size}")
    proc = process_video_media if media_type == "video" else process_image_media
    background_tasks.add_task(proc, str(res.inserted_id), session["user_id"], storage_path, ext)
    out = serialize_media(doc)
    out["url"] = full_media_url(doc)
    return out

DIRECT_PART_SIZE = 16 * 1024 * 1024

@api_router.post("/upload/direct/init")
async def upload_direct_init(req: ChunkInitReq, user: dict = Depends(get_current_user)):
    """Browser uploads parts straight to R2 via presigned multipart URLs (no server hop)."""
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="Title required")
    if req.size <= 0:
        raise HTTPException(status_code=400, detail="Empty file")
    filename = req.filename or "upload"
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "bin").lower()
    media_type, content_type = _media_type_for(ext, req.content_type)
    key = f"{APP_NAME}/uploads/{user['_id']}/{uuid.uuid4()}.{ext}"
    n_parts = max(1, -(-int(req.size) // DIRECT_PART_SIZE))
    if n_parts > 10000:
        raise HTTPException(status_code=400, detail="File too large")

    def _init():
        client = init_storage()
        bucket = os.environ["R2_BUCKET_NAME"]
        mp = client.create_multipart_upload(Bucket=bucket, Key=key, ContentType=content_type)
        urls = [client.generate_presigned_url("upload_part", Params={"Bucket": bucket, "Key": key, "UploadId": mp["UploadId"], "PartNumber": i},
                                              ExpiresIn=6 * 3600) for i in range(1, n_parts + 1)]
        return mp["UploadId"], urls
    r2_upload_id, urls = await run_in_threadpool(_init)
    upload_id = uuid.uuid4().hex
    await db.upload_sessions.insert_one({
        "upload_id": upload_id, "direct": True, "key": key, "r2_upload_id": r2_upload_id,
        "user_id": str(user["_id"]), "username": user["username"], "filename": filename, "size": int(req.size),
        "title": req.title, "description": req.description, "tags": req.tags,
        "content_type": content_type, "media_type": media_type, "ext": ext,
        "created_at": datetime.now(timezone.utc),
    })
    return {"upload_id": upload_id, "part_size": DIRECT_PART_SIZE, "urls": urls}

class DirectPart(BaseModel):
    PartNumber: int
    ETag: str

class DirectCompleteReq(BaseModel):
    parts: List[DirectPart]

@api_router.post("/upload/direct/complete/{upload_id}")
async def upload_direct_complete(upload_id: str, req: DirectCompleteReq, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)):
    session = await db.upload_sessions.find_one({"upload_id": upload_id, "user_id": str(user["_id"]), "direct": True})
    if not session:
        raise HTTPException(status_code=404, detail="Upload session not found")
    parts = sorted(({"PartNumber": p.PartNumber, "ETag": p.ETag} for p in req.parts), key=lambda p: p["PartNumber"])

    def _complete():
        init_storage().complete_multipart_upload(
            Bucket=os.environ["R2_BUCKET_NAME"], Key=session["key"], UploadId=session["r2_upload_id"],
            MultipartUpload={"Parts": parts})
    try:
        await run_in_threadpool(_complete)
    except Exception as e:
        logger.error(f"direct upload complete failed {upload_id}: {e}")
        raise HTTPException(status_code=502, detail="Storage couldn't assemble the file — retry")
    await db.upload_sessions.delete_one({"upload_id": upload_id})
    return await _create_uploaded_media(session, session["key"], session["media_type"], session["content_type"],
                                        session["ext"], session["size"], background_tasks)

@api_router.post("/upload/direct/abort/{upload_id}")
async def upload_direct_abort(upload_id: str, user: dict = Depends(get_current_user)):
    session = await db.upload_sessions.find_one({"upload_id": upload_id, "user_id": str(user["_id"]), "direct": True})
    if session:
        try:
            await run_in_threadpool(lambda: init_storage().abort_multipart_upload(
                Bucket=os.environ["R2_BUCKET_NAME"], Key=session["key"], UploadId=session["r2_upload_id"]))
        except Exception:
            pass
        await db.upload_sessions.delete_one({"upload_id": upload_id})
    return {"ok": True}

def _ensure_bucket_cors():
    try:
        init_storage().put_bucket_cors(Bucket=os.environ["R2_BUCKET_NAME"], CORSConfiguration={"CORSRules": [{
            "AllowedOrigins": ["*"], "AllowedMethods": ["GET", "HEAD", "PUT"],
            "AllowedHeaders": ["*"], "ExposeHeaders": ["ETag", "Content-Length", "Content-Range"], "MaxAgeSeconds": 86400}]})
        logger.info("R2 bucket CORS configured for direct uploads")
    except Exception as e:
        logger.warning(f"R2 CORS setup failed (direct uploads will fall back): {e}")

# ---------------------------------------------------------------------------
# Universal media scraper (yt-dlp): preview any URL, bulk-import selected media
# ---------------------------------------------------------------------------
class ScrapePreviewReq(BaseModel):
    url: str
    cookies: Optional[str] = None
    limit: int = 30
    username: Optional[str] = None
    password: Optional[str] = None

class ScrapeImportItem(BaseModel):
    index: Optional[int] = None
    source: str
    source_id: Optional[str] = None
    webpage_url: Optional[str] = None
    title: Optional[str] = ""
    description: Optional[str] = ""
    uploader: Optional[str] = None
    thumbnail: Optional[str] = None
    media_type: str = "video"
    duration: Optional[float] = None

class ScrapeImportReq(BaseModel):
    items: List[ScrapeImportItem]
    cookies: Optional[str] = None
    tags: Optional[str] = ""
    private: bool = False
    username: Optional[str] = None
    password: Optional[str] = None

@api_router.post("/scrape/preview")
async def scrape_preview(req: ScrapePreviewReq, user: dict = Depends(get_current_user)):
    res = await run_in_threadpool(scraper.preview, req.url, req.cookies, min(req.limit, 300),
                                  req.username, req.password)
    return res

@api_router.post("/scrape/parse-html")
async def scrape_parse_html(files: List[UploadFile] = File(...), user: dict = Depends(get_current_user)):
    """Parse one or more uploaded saved-webpage .html files for video links.
    Returns selectable items that feed straight into the yt-dlp import pipeline."""
    if not files:
        raise HTTPException(status_code=400, detail="No file uploaded")
    combined, seen = [], set()
    for f in files:
        name = (f.filename or "").lower()
        if not (name.endswith(".html") or name.endswith(".htm")):
            continue
        raw = await f.read()
        if len(raw) > 30 * 1024 * 1024:
            continue
        try:
            html = raw.decode("utf-8", errors="ignore")
        except Exception:
            continue
        res = await run_in_threadpool(scraper.parse_video_links_from_html, html, 300)
        for it in res.get("items", []):
            u = it.get("webpage_url")
            if u and u not in seen:
                seen.add(u)
                it["index"] = len(combined) + 1
                combined.append(it)
    if not combined:
        return {"status": "no_data", "reason": "No video links found in the uploaded HTML file(s).",
                "count": 0, "items": []}
    return {"status": "ok", "count": len(combined), "items": combined[:300]}

@api_router.post("/scrape/import")
async def scrape_import(req: ScrapeImportReq, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)):
    items = [i.model_dump() for i in req.items][:200]
    if not items:
        raise HTTPException(status_code=400, detail="No items selected")
    now = datetime.now(timezone.utc).isoformat()
    job = {
        "user_id": str(user["_id"]),
        "source": "url_import",
        "playlist_title": (req.tags or "").strip()[:120],
        "total": len(items),
        "done": 0,
        "failed": 0,
        "status": "running",
        "private": bool(req.private),
        "items": [{"title": (it.get("title") or "Untitled")[:200], "status": "queued",
                   "media_id": None, "error": None} for it in items],
        "created_at": now,
        "updated_at": now,
    }
    res = await db.import_jobs.insert_one(job)
    job_id = str(res.inserted_id)
    background_tasks.add_task(_scrape_import_job, items, req.cookies, req.tags or "",
                             str(user["_id"]), user["username"], bool(req.private),
                             req.username, req.password, job_id)
    return {"ok": True, "queued": len(items), "job_id": job_id}

def _serialize_job(j):
    return {
        "id": str(j["_id"]),
        "source": j.get("source"),
        "total": j.get("total", 0),
        "done": j.get("done", 0),
        "failed": j.get("failed", 0),
        "status": j.get("status"),
        "private": j.get("private", False),
        "items": j.get("items", []),
        "created_at": j.get("created_at"),
        "updated_at": j.get("updated_at"),
    }

@api_router.get("/import-jobs/{job_id}")
async def get_import_job(job_id: str, user: dict = Depends(get_current_user)):
    try:
        j = await db.import_jobs.find_one({"_id": ObjectId(job_id)})
    except Exception:
        j = None
    if not j or j.get("user_id") != str(user["_id"]):
        raise HTTPException(status_code=404, detail="Import job not found")
    return _serialize_job(j)

@api_router.get("/import-jobs")
async def list_import_jobs(user: dict = Depends(get_current_user), limit: int = 5):
    cur = db.import_jobs.find({"user_id": str(user["_id"])}).sort("created_at", -1).limit(min(limit, 20))
    return [_serialize_job(j) async for j in cur]

@api_router.post("/import-jobs/{job_id}/cancel")
async def cancel_import_job(job_id: str, user: dict = Depends(get_current_user)):
    """Force-stop a running import. The worker checks this flag between items and
    aborts; yt-dlp's socket timeout ensures a single stuck download can't hang."""
    try:
        j = await db.import_jobs.find_one({"_id": ObjectId(job_id)})
    except Exception:
        j = None
    if not j:
        raise HTTPException(status_code=404, detail="Import job not found")
    if j.get("user_id") != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    if j.get("status") in ("completed", "cancelled", "failed"):
        return {"ok": True, "status": j.get("status")}
    # If the job hasn't updated in a while its worker is stuck/dead — finalize it
    # directly. Otherwise flag it and let the live worker stop after the current item.
    stale = False
    try:
        last = datetime.fromisoformat(j.get("updated_at") or j.get("created_at"))
        stale = (datetime.now(timezone.utc) - last).total_seconds() > 120
    except Exception:
        stale = True
    new_status = "cancelled" if stale else "cancelling"
    await db.import_jobs.update_one({"_id": ObjectId(job_id)},
        {"$set": {"cancel_requested": True, "status": new_status,
                  "updated_at": datetime.now(timezone.utc).isoformat()}})
    return {"ok": True, "status": new_status}

@api_router.post("/admin/import-jobs/stop-all")
async def admin_stop_all_imports(admin: dict = Depends(require_admin)):
    """Admin: flag every running/queued import for cancellation (frees resources)."""
    r = await db.import_jobs.update_many(
        {"status": {"$in": ["running", "cancelling"]}},
        {"$set": {"cancel_requested": True, "status": "cancelling",
                  "updated_at": datetime.now(timezone.utc).isoformat()}})
    return {"ok": True, "flagged": r.modified_count}

class PageScanReq(BaseModel):
    url: str
    cookies: Optional[str] = None

class PageImportReq(BaseModel):
    urls: List[str]
    cookies: Optional[str] = None
    tags: Optional[str] = ""
    private: bool = False
    source_url: Optional[str] = None

@api_router.post("/scrape/scan")
async def scrape_scan_page(req: PageScanReq, user: dict = Depends(get_current_user)):
    """List every image + video on an arbitrary web page (server-side fetch)."""
    return await run_in_threadpool(scraper.scan_page, req.url, req.cookies, 120)

@api_router.post("/scrape/import-urls")
async def scrape_import_urls(req: PageImportReq, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)):
    urls = [u for u in req.urls if u][:1000]
    if not urls:
        raise HTTPException(status_code=400, detail="No items selected")
    background_tasks.add_task(_page_import_job, urls, req.cookies, req.tags or "",
                              str(user["_id"]), user["username"], bool(req.private), req.source_url)
    return {"ok": True, "queued": len(urls)}


class CrawlReq(BaseModel):
    url: str
    cookies: Optional[str] = None
    max_media: int = 10000
    max_pages: int = 300
    depth: int = 2


async def _crawl_job(job_oid, url, cookies, max_media, max_pages, depth):
    def _now():
        return datetime.now(timezone.utc).isoformat()

    async def _progress(pages, seen, found):
        await db.crawl_jobs.update_one({"_id": job_oid}, {"$set": {
            "pages_visited": pages, "pages_seen": seen, "found": found, "updated_at": _now()}})

    async def _cancelled():
        j = await db.crawl_jobs.find_one({"_id": job_oid}, {"cancel_requested": 1})
        return bool(j and j.get("cancel_requested"))

    cookie_header = None
    if cookies:
        d = await run_in_threadpool(scraper._scan_cookies, cookies)
        if d:
            cookie_header = "; ".join(f"{k}={v}" for k, v in d.items())
    try:
        res = await crawler.crawl(url, cookie_header, max_media=max_media, max_pages=max_pages,
                                  depth=depth, should_cancel=_cancelled, on_progress=_progress)
        status = "cancelled" if await _cancelled() else (
            "completed" if res.get("status") in ("ok", "no_data") else "failed")
        await db.crawl_jobs.update_one({"_id": job_oid}, {"$set": {
            "status": status, "items": (res.get("items") or [])[:8000], "count": res.get("count", 0),
            "title": res.get("page_title", ""), "pages_visited": res.get("pages_visited", 0),
            "reason": res.get("reason", ""), "updated_at": _now()}})
    except Exception as e:
        logger.error(f"crawl job failed: {e}")
        await db.crawl_jobs.update_one({"_id": job_oid}, {"$set": {
            "status": "failed", "reason": str(e)[:300], "updated_at": _now()}})


@api_router.post("/scrape/crawl")
async def scrape_crawl_start(req: CrawlReq, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)):
    """Start a deep crawl: renders + auto-scrolls each page and follows same-site
    links (branching) to collect every image/video. Runs in the background."""
    if not req.url.strip():
        raise HTTPException(status_code=400, detail="Paste a page URL to crawl")
    now = datetime.now(timezone.utc).isoformat()
    job = {"user_id": str(user["_id"]), "url": req.url.strip(), "status": "running",
           "pages_visited": 0, "pages_seen": 0, "found": 0, "count": 0, "items": [],
           "cancel_requested": False, "created_at": now, "updated_at": now}
    res = await db.crawl_jobs.insert_one(job)
    background_tasks.add_task(_crawl_job, res.inserted_id, req.url.strip(), req.cookies,
                             max(1, min(req.max_media, 20000)), max(1, min(req.max_pages, 2000)),
                             max(0, min(req.depth, 4)))
    return {"ok": True, "job_id": str(res.inserted_id)}


@api_router.get("/scrape/crawl/{job_id}")
async def scrape_crawl_status(job_id: str, user: dict = Depends(get_current_user)):
    try:
        j = await db.crawl_jobs.find_one({"_id": ObjectId(job_id)})
    except Exception:
        j = None
    if not j or j.get("user_id") != str(user["_id"]):
        raise HTTPException(status_code=404, detail="Crawl not found")
    return {"id": job_id, "status": j.get("status"), "url": j.get("url"),
            "pages_visited": j.get("pages_visited", 0), "pages_seen": j.get("pages_seen", 0),
            "found": j.get("found", 0), "count": j.get("count", 0), "title": j.get("title", ""),
            "reason": j.get("reason", ""), "items": j.get("items", [])}


@api_router.post("/scrape/crawl/{job_id}/cancel")
async def scrape_crawl_cancel(job_id: str, user: dict = Depends(get_current_user)):
    try:
        j = await db.crawl_jobs.find_one({"_id": ObjectId(job_id)})
    except Exception:
        j = None
    if not j or (j.get("user_id") != str(user["_id"]) and user.get("role") not in ("admin", "moderator")):
        raise HTTPException(status_code=404, detail="Crawl not found")
    await db.crawl_jobs.update_one({"_id": ObjectId(job_id)}, {"$set": {"cancel_requested": True}})
    return {"ok": True}

def _page_import_job(urls, cookies, tags, user_id, username, private, source_url):
    import shutil
    sync = sync_db()
    tag_list = [t.strip().lower() for t in (tags or "").split(",") if t.strip()]
    for u in urls:
        tmpdir = tempfile.mkdtemp(prefix="pageimp_")
        try:
            dl = scraper.download_url(u, cookies, tmpdir)
            local_path, ext, mtype = dl["path"], dl["ext"], dl["media_type"]
            size = os.path.getsize(local_path)
            content_type = MIME.get(ext, "video/mp4" if mtype == "video" else "image/jpeg")
            storage_path = f"{APP_NAME}/uploads/{user_id}/{uuid.uuid4()}.{ext}"
            with open(local_path, "rb") as fobj:
                result = put_object_stream(storage_path, fobj, content_type, size)
            doc = {
                "title": (u.split("?")[0].rsplit("/", 1)[-1] or "Imported media")[:200],
                "description": "",
                "media_type": mtype,
                "storage_path": result["path"],
                "content_type": content_type,
                "tags": list(tag_list),
                "author_id": user_id,
                "author_username": username,
                "likes_count": 0,
                "comments_count": 0,
                "views": 0,
                "is_deleted": False,
                "is_private": bool(private),
                "source": "page_import",
                "source_url": source_url or u,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            res = sync.media.insert_one(doc)
            mid = str(res.inserted_id)
            if mtype == "video":
                try:
                    process_video_media(mid, user_id, result["path"], ext)
                except Exception as e:
                    logger.error(f"Page import video processing failed for {mid}: {e}")
            else:
                try:
                    process_image_media(mid, user_id, result["path"], ext)
                except Exception as e:
                    logger.error(f"Page import image processing failed for {mid}: {e}")
            logger.info(f"Page import OK: {mid} ({mtype}) from {u}")
        except Exception as e:
            logger.error(f"Page import failed for {u}: {e}")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


# ---------------- Interactive remote browser (sign in, then grab media) ----------------
class BrowserStartReq(BaseModel):
    url: Optional[str] = "https://www.google.com"

class BrowserSidReq(BaseModel):
    session_id: str

class BrowserNavReq(BaseModel):
    session_id: str
    url: str

class BrowserClickReq(BaseModel):
    session_id: str
    x: float
    y: float

class BrowserScrollReq(BaseModel):
    session_id: str
    dy: float

class BrowserTypeReq(BaseModel):
    session_id: str
    text: str

class BrowserKeyReq(BaseModel):
    session_id: str
    key: str

class BrowserImportReq(BaseModel):
    session_id: str
    urls: List[str]
    tags: Optional[str] = ""
    private: bool = True

def _own_session(session_id: str, user: dict):
    s = remote_browser._sessions.get(session_id)
    if not s or s["owner"] != str(user["_id"]):
        raise HTTPException(status_code=404, detail="Browser session not found")

@api_router.post("/browser/start")
async def browser_start(req: BrowserStartReq, user: dict = Depends(get_current_user)):
    try:
        sid = await remote_browser.start_session(str(user["_id"]), req.url or "https://www.google.com")
    except Exception as ex:
        logger.error(f"browser start failed: {ex}", exc_info=True)
        raise HTTPException(
            status_code=503,
            detail="The live browser is still warming up on this server (installing its engine). Give it up to a minute and tap Retry.",
        )
    frame = await remote_browser.screenshot(sid)
    return {"session_id": sid, **frame}

@api_router.post("/browser/frame")
async def browser_frame(req: BrowserSidReq, user: dict = Depends(get_current_user)):
    _own_session(req.session_id, user)
    return await remote_browser.screenshot(req.session_id)

@api_router.post("/browser/navigate")
async def browser_navigate(req: BrowserNavReq, user: dict = Depends(get_current_user)):
    _own_session(req.session_id, user)
    return await remote_browser.navigate(req.session_id, req.url)

@api_router.post("/browser/back")
async def browser_back(req: BrowserSidReq, user: dict = Depends(get_current_user)):
    _own_session(req.session_id, user)
    return await remote_browser.go_back(req.session_id)

@api_router.post("/browser/forward")
async def browser_forward(req: BrowserSidReq, user: dict = Depends(get_current_user)):
    _own_session(req.session_id, user)
    return await remote_browser.go_forward(req.session_id)

@api_router.post("/browser/reload")
async def browser_reload(req: BrowserSidReq, user: dict = Depends(get_current_user)):
    _own_session(req.session_id, user)
    return await remote_browser.reload(req.session_id)

@api_router.post("/browser/click")
async def browser_click(req: BrowserClickReq, user: dict = Depends(get_current_user)):
    _own_session(req.session_id, user)
    await remote_browser.click(req.session_id, req.x, req.y)
    return await remote_browser.screenshot(req.session_id)

@api_router.post("/browser/scroll")
async def browser_scroll(req: BrowserScrollReq, user: dict = Depends(get_current_user)):
    _own_session(req.session_id, user)
    await remote_browser.scroll(req.session_id, req.dy)
    return await remote_browser.screenshot(req.session_id)

@api_router.post("/browser/type")
async def browser_type(req: BrowserTypeReq, user: dict = Depends(get_current_user)):
    _own_session(req.session_id, user)
    await remote_browser.type_text(req.session_id, req.text)
    return {"ok": True}

@api_router.post("/browser/key")
async def browser_key(req: BrowserKeyReq, user: dict = Depends(get_current_user)):
    _own_session(req.session_id, user)
    await remote_browser.press_key(req.session_id, req.key)
    return await remote_browser.screenshot(req.session_id)

@api_router.post("/browser/scan")
async def browser_scan(req: BrowserSidReq, user: dict = Depends(get_current_user)):
    _own_session(req.session_id, user)
    return await remote_browser.scan_media(req.session_id, 200)

@api_router.post("/browser/import")
async def browser_import(req: BrowserImportReq, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)):
    _own_session(req.session_id, user)
    urls = [u for u in req.urls if u][:120]
    if not urls:
        raise HTTPException(status_code=400, detail="No items selected")
    source_url = ""
    try:
        source_url = remote_browser._sessions[req.session_id]["page"].url
    except Exception:
        pass
    cookies = await remote_browser.cookie_header(req.session_id)
    background_tasks.add_task(_page_import_job, urls, cookies, req.tags or "",
                              str(user["_id"]), user["username"], bool(req.private), source_url)
    return {"ok": True, "queued": len(urls)}

@api_router.post("/browser/stop")
async def browser_stop(req: BrowserSidReq, user: dict = Depends(get_current_user)):
    _own_session(req.session_id, user)
    await remote_browser.stop_session(req.session_id)
    return {"ok": True}


def _scrape_import_job(items, cookies, tags, user_id, username, private=False, site_user=None, site_pass=None, job_id=None):
    import shutil
    sync = sync_db()
    tag_list = [t.strip().lower() for t in (tags or "").split(",") if t.strip()]
    job_oid = None
    if job_id:
        try:
            job_oid = ObjectId(job_id)
        except Exception:
            job_oid = None

    def _job_set(fields):
        if job_oid:
            fields["updated_at"] = datetime.now(timezone.utc).isoformat()
            sync.import_jobs.update_one({"_id": job_oid}, {"$set": fields})

    def _job_item(i, status, media_id=None, error=None, inc=None):
        if not job_oid:
            return
        upd = {"$set": {f"items.{i}.status": status,
                        "updated_at": datetime.now(timezone.utc).isoformat()}}
        if media_id is not None:
            upd["$set"][f"items.{i}.media_id"] = media_id
        if error is not None:
            upd["$set"][f"items.{i}.error"] = error[:200]
        if inc:
            upd["$inc"] = inc
        sync.import_jobs.update_one({"_id": job_oid}, upd)

    def _is_cancelled():
        if not job_oid:
            return False
        j = sync.import_jobs.find_one({"_id": job_oid}, {"cancel_requested": 1, "status": 1})
        return bool(j and (j.get("cancel_requested") or j.get("status") in ("cancelling", "cancelled")))

    for i, it in enumerate(items):
        if _is_cancelled():
            _job_set({"status": "cancelled"})
            logger.info(f"URL import job {job_id} cancelled at item {i}/{len(items)}")
            return
        tmpdir = tempfile.mkdtemp(prefix="urlimp_")
        _job_item(i, "downloading")
        try:
            dl = scraper.download_media(it, cookies, tmpdir, site_user, site_pass)
            local_path, ext, mtype = dl["path"], dl["ext"], dl["media_type"]
            size = os.path.getsize(local_path)
            default_ct = "video/mp4" if mtype == "video" else "image/jpeg"
            content_type = MIME.get(ext, default_ct)
            storage_path = f"{APP_NAME}/uploads/{user_id}/{uuid.uuid4()}.{ext}"
            with open(local_path, "rb") as fobj:
                result = put_object_stream(storage_path, fobj, content_type, size)
            doc = {
                "title": (dl.get("title") or it.get("title") or "Imported media").strip()[:200],
                "description": (dl.get("description") or it.get("description") or "").strip()[:2000],
                "media_type": mtype,
                "storage_path": result["path"],
                "content_type": content_type,
                "tags": list(tag_list),
                "author_id": user_id,
                "author_username": username,
                "likes_count": 0,
                "comments_count": 0,
                "views": 0,
                "is_deleted": False,
                "is_private": bool(private),
                "source": "url_import",
                "source_url": it.get("webpage_url") or it.get("source"),
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            res = sync.media.insert_one(doc)
            mid = str(res.inserted_id)
            try:
                if mtype == "video":
                    process_video_media(mid, user_id, result["path"], ext)
                else:
                    process_image_media(mid, user_id, result["path"], ext)
            except Exception as e:
                logger.error(f"URL import processing failed for {mid}: {e}")
            logger.info(f"URL import OK: {mid} ({mtype}) from {it.get('webpage_url') or it.get('source')}")
            _job_item(i, "done", media_id=mid, inc={"done": 1})
        except Exception as e:
            logger.error(f"URL import failed for item {it.get('source_id')}: {e}")
            _job_item(i, "failed", error=str(e), inc={"failed": 1})
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
    _job_set({"status": "completed"})


# ---------------------------------------------------------------------------
# Google Drive folder import (public "anyone with the link" folders, API key)
# ---------------------------------------------------------------------------
GDRIVE_API_KEY = os.environ.get("GDRIVE_API_KEY")

class DrivePreviewReq(BaseModel):
    url: str

class DriveImportItem(BaseModel):
    file_id: str
    name: Optional[str] = ""
    mime_type: Optional[str] = ""
    media_type: str = "image"
    thumbnail: Optional[str] = None
    size: Optional[int] = None

class DriveImportReq(BaseModel):
    items: List[DriveImportItem]
    tags: Optional[str] = ""
    private: bool = True

@api_router.post("/drive/preview")
async def drive_preview(req: DrivePreviewReq, user: dict = Depends(get_current_user)):
    if not GDRIVE_API_KEY:
        raise HTTPException(status_code=503, detail="Google Drive import isn't configured yet.")
    return await run_in_threadpool(gdrive.list_media_files, req.url, GDRIVE_API_KEY, True, 500)

@api_router.post("/drive/import")
async def drive_import(req: DriveImportReq, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)):
    if not GDRIVE_API_KEY:
        raise HTTPException(status_code=503, detail="Google Drive import isn't configured yet.")
    items = [i.model_dump() for i in req.items][:500]
    if not items:
        raise HTTPException(status_code=400, detail="No items selected")
    now = datetime.now(timezone.utc).isoformat()
    job = {
        "user_id": str(user["_id"]),
        "source": "gdrive_import",
        "playlist_title": (req.tags or "").strip()[:120],
        "total": len(items),
        "done": 0,
        "failed": 0,
        "status": "running",
        "private": bool(req.private),
        "items": [{"title": (it.get("name") or "Drive media")[:200], "status": "queued",
                   "media_id": None, "error": None, "pct": 0} for it in items],
        "created_at": now,
        "updated_at": now,
    }
    res = await db.import_jobs.insert_one(job)
    job_id = str(res.inserted_id)
    background_tasks.add_task(_drive_import_job, items, req.tags or "",
                              str(user["_id"]), user["username"], bool(req.private), job_id)
    return {"ok": True, "queued": len(items), "job_id": job_id}

def _drive_import_job(items, tags, user_id, username, private=False, job_id=None):
    import shutil
    sync = sync_db()
    job_oid = ObjectId(job_id) if job_id else None
    tag_list = [t.strip().lower() for t in (tags or "").split(",") if t.strip()]

    def _job_set(fields):
        if job_oid:
            fields["updated_at"] = datetime.now(timezone.utc).isoformat()
            sync.import_jobs.update_one({"_id": job_oid}, {"$set": fields})

    def _job_item(i, status, media_id=None, error=None, pct=None, inc=None):
        if not job_oid:
            return
        upd = {"$set": {f"items.{i}.status": status, "updated_at": datetime.now(timezone.utc).isoformat()}}
        if media_id is not None:
            upd["$set"][f"items.{i}.media_id"] = media_id
        if error is not None:
            upd["$set"][f"items.{i}.error"] = error[:300]
        if pct is not None:
            upd["$set"][f"items.{i}.pct"] = pct
        if inc:
            upd["$inc"] = inc
        sync.import_jobs.update_one({"_id": job_oid}, upd)

    def _cancelled():
        if not job_oid:
            return False
        j = sync.import_jobs.find_one({"_id": job_oid}, {"cancel_requested": 1})
        return bool(j and j.get("cancel_requested"))

    for i, it in enumerate(items):
        if _cancelled():
            _job_set({"status": "cancelled"})
            return
        tmpdir = tempfile.mkdtemp(prefix="gdrive_")
        try:
            _job_item(i, "downloading", pct=0)

            def _prog(done, total):
                _job_item(i, "downloading", pct=int(done * 100 / total) if total else 0)

            dl = gdrive.download_file(it, GDRIVE_API_KEY, tmpdir, progress=_prog)
            local_path, ext, mtype = dl["path"], dl["ext"], dl["media_type"]
            size = os.path.getsize(local_path)
            default_ct = "video/mp4" if mtype == "video" else "image/jpeg"
            content_type = MIME.get(ext, it.get("mime_type") or default_ct)
            storage_path = f"{APP_NAME}/uploads/{user_id}/{uuid.uuid4()}.{ext}"
            _job_item(i, "processing", pct=100)
            with open(local_path, "rb") as fobj:
                result = put_object_stream(storage_path, fobj, content_type, size)
            doc = {
                "title": (dl.get("title") or it.get("name") or "Drive media").strip()[:200],
                "description": "",
                "media_type": mtype,
                "storage_path": result["path"],
                "content_type": content_type,
                "tags": list(tag_list),
                "author_id": user_id,
                "author_username": username,
                "likes_count": 0,
                "comments_count": 0,
                "views": 0,
                "is_deleted": False,
                "is_private": bool(private),
                "source": "gdrive_import",
                "source_url": f"https://drive.google.com/file/d/{it.get('file_id')}",
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            res = sync.media.insert_one(doc)
            mid = str(res.inserted_id)
            try:
                if mtype == "video":
                    process_video_media(mid, user_id, result["path"], ext)
                else:
                    process_image_media(mid, user_id, result["path"], ext)
            except Exception as e:
                logger.error(f"Drive import processing failed for {mid}: {e}")
            _job_item(i, "done", media_id=mid, pct=100, inc={"done": 1})
            logger.info(f"Drive import OK: {mid} ({mtype}) from {it.get('file_id')}")
        except Exception as e:
            logger.error(f"Drive import failed for {it.get('file_id')}: {e}")
            _job_item(i, "failed", error=str(e), inc={"failed": 1})
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    _job_set({"status": "cancelled" if _cancelled() else "completed"})


# ---------------------------------------------------------------------------
# Seedr.cc import (owner's torrent cloud -> archive)
# ---------------------------------------------------------------------------
import seedr as seedr_mod

class SeedrImportItem(BaseModel):
    file_id: Optional[str] = None
    folder_id: Optional[str] = None
    type: str = "file"
    name: Optional[str] = ""
    media_type: str = "image"
    size: Optional[int] = None

    @field_validator("file_id", "folder_id", mode="before")
    @classmethod
    def _coerce_id(cls, v):
        return str(v) if v is not None else None

class SeedrImportReq(BaseModel):
    items: List[SeedrImportItem]
    tags: Optional[str] = ""
    private: bool = True

@api_router.get("/seedr/status")
async def seedr_status(staff: dict = Depends(require_staff)):
    return {"configured": seedr_mod.enabled()}

@api_router.get("/seedr/browse")
async def seedr_browse(folder_id: Optional[str] = None, staff: dict = Depends(require_staff)):
    if not seedr_mod.enabled():
        raise HTTPException(status_code=503, detail="Seedr isn't connected yet. Add your Seedr login in Settings.")
    try:
        return await run_in_threadpool(seedr_mod.list_folder, folder_id)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))

@api_router.post("/seedr/import")
async def seedr_import(req: SeedrImportReq, background_tasks: BackgroundTasks, staff: dict = Depends(require_staff)):
    if not seedr_mod.enabled():
        raise HTTPException(status_code=503, detail="Seedr isn't connected yet. Add your Seedr login in Settings.")
    raw_items = [i.model_dump() for i in req.items]
    # expand any whole folders (recursively) into their media files
    items = []
    try:
        for it in raw_items:
            if it.get("type") == "folder" and it.get("folder_id"):
                items += await run_in_threadpool(seedr_mod.collect_folder_media, it["folder_id"])
            elif it.get("file_id"):
                items.append(it)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))
    items = items[:1000]
    if not items:
        raise HTTPException(status_code=400, detail="No photos or videos found to import")
    now = datetime.now(timezone.utc).isoformat()
    job = {
        "user_id": str(staff["_id"]),
        "source": "seedr_import",
        "playlist_title": (req.tags or "").strip()[:120],
        "total": len(items),
        "done": 0,
        "failed": 0,
        "status": "running",
        "private": bool(req.private),
        "items": [{"title": (it.get("name") or "Seedr file")[:200], "status": "queued",
                   "media_id": None, "error": None, "pct": 0} for it in items],
        "created_at": now,
        "updated_at": now,
    }
    res = await db.import_jobs.insert_one(job)
    job_id = str(res.inserted_id)
    background_tasks.add_task(_seedr_import_job, items, req.tags or "",
                             str(staff["_id"]), staff["username"], bool(req.private), job_id)
    return {"ok": True, "queued": len(items), "job_id": job_id}

def _seedr_import_job(items, tags, user_id, username, private, job_id):
    import shutil
    sync = sync_db()
    job_oid = ObjectId(job_id)
    tag_list = [t.strip().lower() for t in (tags or "").split(",") if t.strip()]

    def _job_set(fields):
        fields["updated_at"] = datetime.now(timezone.utc).isoformat()
        sync.import_jobs.update_one({"_id": job_oid}, {"$set": fields})

    def _job_item(i, status, media_id=None, error=None, pct=None, inc=None):
        upd = {"$set": {f"items.{i}.status": status, "updated_at": datetime.now(timezone.utc).isoformat()}}
        if media_id is not None:
            upd["$set"][f"items.{i}.media_id"] = media_id
        if error is not None:
            upd["$set"][f"items.{i}.error"] = error[:300]
        if pct is not None:
            upd["$set"][f"items.{i}.pct"] = pct
        if inc:
            upd["$inc"] = inc
        sync.import_jobs.update_one({"_id": job_oid}, upd)

    def _cancelled():
        j = sync.import_jobs.find_one({"_id": job_oid}, {"cancel_requested": 1})
        return bool(j and j.get("cancel_requested"))

    for i, it in enumerate(items):
        if _cancelled():
            _job_set({"status": "cancelled"})
            return
        tmpdir = tempfile.mkdtemp(prefix="seedr_")
        try:
            _job_item(i, "downloading", pct=0)

            def _prog(done, total):
                _job_item(i, "downloading", pct=int(done * 100 / total) if total else 0)

            dl = seedr_mod.download_file(it, tmpdir, progress=_prog)
            local_path, ext, mtype = dl["path"], dl["ext"], dl["media_type"]
            size = os.path.getsize(local_path)
            default_ct = "video/mp4" if mtype == "video" else "image/jpeg"
            content_type = MIME.get(ext, default_ct)
            storage_path = f"{APP_NAME}/uploads/{user_id}/{uuid.uuid4()}.{ext}"
            _job_item(i, "processing", pct=100)
            with open(local_path, "rb") as fobj:
                result = put_object_stream(storage_path, fobj, content_type, size)
            doc = {
                "title": (dl.get("title") or it.get("name") or "Seedr file").strip()[:200],
                "description": "",
                "media_type": mtype,
                "storage_path": result["path"],
                "content_type": content_type,
                "tags": list(tag_list),
                "author_id": user_id,
                "author_username": username,
                "likes_count": 0,
                "comments_count": 0,
                "views": 0,
                "is_deleted": False,
                "is_private": bool(private),
                "source": "seedr_import",
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            res = sync.media.insert_one(doc)
            mid = str(res.inserted_id)
            try:
                if mtype == "video":
                    process_video_media(mid, user_id, result["path"], ext)
                else:
                    process_image_media(mid, user_id, result["path"], ext)
            except Exception as e:
                logger.error(f"Seedr import processing failed for {mid}: {e}")
            _job_item(i, "done", media_id=mid, pct=100, inc={"done": 1})
            logger.info(f"Seedr import OK: {mid} ({mtype}) from {it.get('file_id')}")
        except Exception as e:
            logger.error(f"Seedr import failed for {it.get('file_id')}: {e}")
            _job_item(i, "failed", error=str(e), inc={"failed": 1})
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    _job_set({"status": "cancelled" if _cancelled() else "completed"})





async def _archive_query(request: Request, user: Optional[str]):
    query = {"is_deleted": {"$ne": True}, "hidden": {"$ne": True}}
    cu = await optional_user(request)
    if user:
        query["author_username"] = user.lower()
    own = bool(user and cu and user.lower() == (cu.get("username") or "").lower())
    if not (own or (cu and cu.get("role") in ("admin", "moderator"))):
        query["is_private"] = {"$ne": True}
    return query, cu


@api_router.get("/archive/months")
async def archive_months(request: Request, user: Optional[str] = None):
    query, _ = await _archive_query(request, user)
    ckey = ("archive_months", user or "", "is_private" in query)
    hit = _cache_get(ckey, 120)
    if hit is not None:
        return hit
    rows = await db.media.aggregate([
        {"$match": query},
        {"$group": {"_id": {"$substrBytes": ["$created_at", 0, 7]}, "count": {"$sum": 1}}},
        {"$sort": {"_id": -1}},
    ]).to_list(1000)
    out = [{"year": int(r["_id"][:4]), "month": int(r["_id"][5:7]), "count": r["count"]}
           for r in rows if r["_id"] and len(r["_id"]) == 7]
    return _cache_set(ckey, out)


@api_router.get("/archive/items")
async def archive_items(request: Request, user: Optional[str] = None, year: Optional[int] = None,
                        month: Optional[int] = None, q: Optional[str] = None, sort: str = "desc",
                        skip: int = 0, limit: int = 60):
    query, cu = await _archive_query(request, user)
    if year:
        prefix = f"{year:04d}-{month:02d}" if month else f"{year:04d}"
        query["created_at"] = {"$regex": f"^{prefix}"}
    if q and q.strip():
        rx = {"$regex": re.escape(q.strip()[:80]), "$options": "i"}
        query["$or"] = [{"title": rx}, {"description": rx}, {"tags": q.strip().lower()}]
    docs = await db.media.find(query).sort("created_at", 1 if sort == "asc" else -1).skip(max(skip, 0)).limit(max(1, min(limit, 100))).to_list(100)
    return await _attach_liked(docs, cu)


@api_router.get("/media")
async def list_media(
    request: Request,
    q: Optional[str] = None,
    tag: Optional[str] = None,
    media_type: Optional[str] = None,
    sort: str = "recent",
    author: Optional[str] = None,
    following: bool = False,
    verified: bool = False,
    tagged: Optional[str] = None,
    limit: int = 60,
    skip: int = 0,
):
    query = {"is_deleted": {"$ne": True}, "hidden": {"$ne": True}}
    cu = await optional_user(request)
    if following:
        if not cu:
            return []
        follows = await db.follows.find({"follower_id": str(cu["_id"])}).to_list(5000)
        followed_ids = [f["following_id"] for f in follows]
        if not followed_ids:
            return []
        query["author_id"] = {"$in": followed_ids}
    if tag:
        query["tags"] = tag.lower()
    if media_type in ("image", "video"):
        query["media_type"] = media_type
    if author:
        query["author_username"] = author.lower()
    if tagged:
        query["tagged_users.username"] = tagged.lower()
    if verified:
        vusers = await db.users.find({"$or": [{"verified": True}, {"role": {"$in": ["admin", "moderator"]}}]}, {"_id": 1}).to_list(5000)
        vids = {str(u["_id"]) for u in vusers}
        if "author_id" in query:
            vids &= set(query["author_id"]["$in"])
        if not vids:
            return []
        query["author_id"] = {"$in": list(vids)}

    # Private "drafts" are hidden from public discovery. Owners (viewing their
    # own gallery via ?author=) and staff can still see them.
    viewing_own = bool(author and cu and author.lower() == (cu.get("username") or "").lower())
    is_staff = bool(cu and cu.get("role") in ("admin", "moderator"))
    if not (viewing_own or is_staff):
        query["is_private"] = {"$ne": True}

    # --- Semantic search: rank by CLIP similarity when a text query is present ---
    if q:
        ranked = await _semantic_or_text_search(q, query, skip, min(limit, 100))
        return await _attach_liked(ranked, cu)

    # --- Personalized "For You" ranking ---
    if sort == "foryou" and cu:
        ranked = await _foryou_rank(cu, query, skip, min(limit, 100))
        if ranked is not None:
            return await _attach_liked(ranked, cu)
        sort = "recent"  # fallback when user has no taste signal yet

    if sort == "popular":
        sort_field = [("featured", -1), ("likes_count", -1)]
    else:
        sort_field = [("featured", -1), ("created_at", -1)]
    cur = db.media.find(query).sort(sort_field).skip(skip).limit(min(limit, 100))
    items = await cur.to_list(length=min(limit, 100))
    return await _attach_liked(items, cu)

async def _fill_authors(out: list) -> list:
    """Batch-attach current author avatar / display name / username to serialized items."""
    ids = list({o.get("author_id") for o in out if o.get("author_id") and ObjectId.is_valid(o.get("author_id"))})
    if not ids:
        return out
    users = await db.users.find({"_id": {"$in": [ObjectId(i) for i in ids]}},
                                {"username": 1, "display_name": 1, "avatar_url": 1, "role": 1, "verified": 1, "donor_tier": 1, "donated_total": 1}).to_list(len(ids))
    by_id = {str(u["_id"]): u for u in users}
    for o in out:
        u = by_id.get(o.get("author_id"))
        if u:
            o["author_username"] = u.get("username") or o.get("author_username")
            o["author_avatar"] = u.get("avatar_url")
            o["author_display_name"] = u.get("display_name") or u.get("username")
            o["author_verified"] = is_verified(u)
            o["author_donor_tier"] = donor_tier_of(u)
    return out

async def _blocked_pair_ids(uid: str) -> set:
    """User ids that `uid` blocked or that blocked `uid` (hidden both ways)."""
    rows = await db.blocks.find({"$or": [{"user_id": uid}, {"blocked_id": uid}]}).to_list(5000)
    return {(r["blocked_id"] if r["user_id"] == uid else r["user_id"]) for r in rows}


async def _attach_liked(items, cu):
    liked_ids = set()
    saved_ids = set()
    followed_ids = set()
    reblogged_ids = set()
    blocked = set()
    if cu and items:
        uid = str(cu["_id"])
        ids = [str(i["_id"]) for i in items]
        likes = await db.likes.find({"user_id": uid, "media_id": {"$in": ids}}).to_list(2000)
        liked_ids = {l["media_id"] for l in likes}
        saved = await db.saved.find({"user_id": uid, "media_id": {"$in": ids}}).to_list(2000)
        saved_ids = {s["media_id"] for s in saved}
        rb = await db.reblogs.find({"user_id": uid, "media_id": {"$in": ids}}).to_list(2000)
        reblogged_ids = {r["media_id"] for r in rb}
        blocked = await _blocked_pair_ids(uid)
        author_ids = list({i.get("author_id") for i in items if i.get("author_id")})
        if author_ids:
            fol = await db.follows.find({"follower_id": uid, "following_id": {"$in": author_ids}}).to_list(2000)
            followed_ids = {f["following_id"] for f in fol}
    out = []
    for m in items:
        if m.get("author_id") in blocked:
            continue
        s = serialize_media(m, liked=str(m["_id"]) in liked_ids, saved=str(m["_id"]) in saved_ids)
        s["url"] = full_media_url(m)
        s["author_followed"] = m.get("author_id") in followed_ids
        s["reblogged"] = str(m["_id"]) in reblogged_ids
        out.append(s)
    return await _fill_authors(out)

async def _candidate_pool(base_query, cap=2000):
    cur = db.media.find(base_query).sort([("created_at", -1)]).limit(cap)
    return await cur.to_list(cap)

_WORD_RE = _re.compile(r"[a-z0-9]+")

def _tokens(text: str) -> list:
    return _WORD_RE.findall((text or "").lower())

def _media_text(m: dict) -> str:
    return " ".join([
        m.get("title", "") or "",
        m.get("description", "") or "",
        m.get("ai_caption", "") or "",
        " ".join(m.get("tags", []) or []),
        m.get("category", "") or "",
    ]).lower()

async def _semantic_or_text_search(q, base_query, skip, limit):
    """Tag/keyword-overlap ranking over title/description/tags/caption/category.
    Lightweight replacement for CLIP vector search (uses AI-generated tags)."""
    pool = await _candidate_pool(base_query)
    ql = q.strip().lower()
    q_tokens = set(_tokens(q))
    scored = []
    for m in pool:
        blob = _media_text(m)
        tags = set(t.lower() for t in (m.get("tags", []) or []))
        score = 0.0
        if ql and ql in blob:
            score += 3.0                      # exact phrase match dominates
        if q_tokens:
            blob_tokens = set(_tokens(blob))
            overlap = q_tokens & blob_tokens
            score += len(overlap)             # token overlap
            score += 1.5 * len(q_tokens & tags)  # direct tag hits weighted higher
        if score <= 0:
            continue
        # tiny boosts for engagement/recency signal
        score += 0.05 if m.get("featured") else 0.0
        score += min(m.get("likes_count", 0), 20) * 0.01
        scored.append((score, m))
    scored.sort(key=lambda x: (x[0], x[1].get("created_at", "")), reverse=True)
    ranked = [m for _, m in scored]
    return ranked[skip: skip + limit]

# ---------------------------------------------------------------------------
# Gemini-powered user features: AI search, rich descriptions, chat, image gen
# ---------------------------------------------------------------------------
class AiSearchReq(BaseModel):
    query: str


@api_router.post("/ksi/search")
async def public_ksi_search(req: AiSearchReq, request: Request):
    """KSI-powered public search: semantic (embeddings) + ontology concepts, with a
    keyword fallback so coverage stays complete while the library finishes indexing."""
    cu = await optional_user(request)
    q = (req.query or "").strip()
    if not q:
        return {"items": [], "stories": [], "concepts": []}
    results, expanded = await run_in_threadpool(ksi.search, sync_db(), q, 60)
    docs, seen = [], set()
    for r in results:
        try:
            d = await db.media.find_one({"_id": ObjectId(r["media_id"]), "is_deleted": {"$ne": True},
                                         "is_private": {"$ne": True}})
        except Exception:
            d = None
        if d:
            docs.append(d)
            seen.add(str(d["_id"]))
    if len(docs) < 40:
        kw = [t for t in re.split(r"\W+", q.lower()) if len(t) > 2]
        or_terms = [{"title": {"$regex": re.escape(q), "$options": "i"}},
                    {"ai_caption": {"$regex": re.escape(q), "$options": "i"}}]
        if kw:
            or_terms.append({"tags": {"$in": kw}})
        cur = await db.media.find({"is_deleted": {"$ne": True}, "is_private": {"$ne": True},
                                   "$or": or_terms}).sort("created_at", -1).limit(60).to_list(60)
        for d in cur:
            if str(d["_id"]) not in seen:
                docs.append(d)
                seen.add(str(d["_id"]))
    items = await _attach_liked(docs[:60], cu)
    stories = await _search_stories(q, limit=12)
    return {"items": items, "stories": stories, "concepts": expanded,
            "interpreted": {"tags": expanded, "keywords": []}, "count": len(items)}


@api_router.post("/ai/search")
async def ai_search(req: AiSearchReq, request: Request):
    """Natural-language search: Gemini expands the query into kink tags/keywords,
    then we rank public media against the enriched terms."""
    if not (req.query or "").strip():
        raise HTTPException(status_code=400, detail="Type what you're looking for")
    cu = await optional_user(request)
    interp = await gemini_features.expand_search_query(req.query)
    base = {"is_deleted": {"$ne": True}, "hidden": {"$ne": True}, "is_private": {"$ne": True}}
    terms = [req.query, *interp.get("tags", []), *interp.get("keywords", [])]
    ranked = await _semantic_or_text_search(" ".join(terms), base, 0, 60)
    # Backfill with same-category media if the ranking is thin.
    if len(ranked) < 12 and interp.get("category"):
        seen = {str(m["_id"]) for m in ranked}
        extra = await db.media.find({**base, "category": interp["category"]}).sort(
            [("likes_count", -1)]).limit(24).to_list(24)
        ranked += [m for m in extra if str(m["_id"]) not in seen]
    items = await _attach_liked(ranked[:60], cu)
    story_terms = " ".join([req.query, *interp.get("tags", []), *interp.get("keywords", [])])
    stories = await _search_stories(story_terms, limit=12)
    return {"interpreted": interp, "count": len(items), "items": items, "stories": stories}

# ---------------------------------------------------------------------------
# Stories: upload erotic fiction / personal histories (.txt/.pdf/.docx or pasted
# text), AI-scan (title/summary/tags/category + safety flag), read & browse.
# CSAM/minors are hard-blocked (never stored as a story); borderline items are
# saved hidden and queued for admin review.
# ---------------------------------------------------------------------------
STORY_EXTS = {"txt", "md", "text", "pdf", "docx", "html", "htm"}
_MAX_STORY_BYTES = 15 * 1024 * 1024  # 15MB/doc


def serialize_story(s: dict, author: Optional[dict] = None, liked: bool = False, full: bool = False) -> dict:
    out = {
        "id": str(s["_id"]),
        "title": s.get("title", "Untitled"),
        "summary": s.get("summary", ""),
        "tags": s.get("tags", []),
        "category": s.get("category"),
        "word_count": s.get("word_count", 0),
        "reading_minutes": max(1, round((s.get("word_count", 0) or 0) / 220)),
        "status": s.get("status", "published"),
        "safety_flag": s.get("safety_flag", "ok"),
        "author_id": s.get("author_id"),
        "author_username": s.get("author_username"),
        "author_avatar": (author or {}).get("avatar_url") if author else s.get("author_avatar"),
        "author_display_name": ((author or {}).get("display_name") or (author or {}).get("username")) if author else None,
        "author_verified": is_verified(author),
        "likes_count": s.get("likes_count", 0),
        "views": s.get("views", 0),
        "liked": liked,
        "source": s.get("source"),
        "original_filename": s.get("original_filename"),
        "created_at": s.get("created_at"),
    }
    if full:
        out["text_content"] = s.get("text_content", "")
        out["safety_reason"] = s.get("safety_reason", "")
    return out


async def _attach_story_likes(items, cu):
    liked_ids = set()
    if cu and items:
        ids = [str(i["_id"]) for i in items]
        likes = await db.story_likes.find({"user_id": str(cu['_id']), "story_id": {"$in": ids}}).to_list(2000)
        liked_ids = {l["story_id"] for l in likes}
    return await _fill_authors([serialize_story(s, liked=str(s["_id"]) in liked_ids) for s in items])


async def _search_stories(query: str, limit: int = 12):
    """Lightweight keyword/tag-overlap ranking over public stories."""
    base = {"is_deleted": {"$ne": True}, "status": "published", "hidden": {"$ne": True}}
    pool = await db.stories.find(base).sort("created_at", -1).limit(2000).to_list(2000)
    q_tokens = set(_tokens(query))
    ql = (query or "").strip().lower()
    scored = []
    for s in pool:
        blob = " ".join([s.get("title", ""), s.get("summary", ""),
                         " ".join(s.get("tags", []) or []), s.get("category", "") or ""]).lower()
        tags = set(t.lower() for t in (s.get("tags", []) or []))
        score = 0.0
        if ql and ql in blob:
            score += 3.0
        if q_tokens:
            score += len(q_tokens & set(_tokens(blob)))
            score += 1.5 * len(q_tokens & tags)
        if score <= 0:
            continue
        score += min(s.get("likes_count", 0), 20) * 0.01
        scored.append((score, s))
    scored.sort(key=lambda x: (x[0], x[1].get("created_at", "")), reverse=True)
    return await _fill_authors([serialize_story(s) for _, s in scored[:limit]])


def _ingest_story_text(sync, text, *, source, original_filename, fallback_title,
                       user_id, username, extra_tags):
    """Scan one story's text (AI + safety) and persist it. Returns a result dict
    {status, title, story_id, safety, safety_reason}. Shared by manual uploads and
    the Discord importer. block -> not stored as a story (logged only)."""
    wc = story_ai.word_count(text)
    try:
        result = story_ai.analyze_story(text)
    except Exception as e:
        logger.error(f"story scan failed: {e}")
        result = {"title": "", "summary": "", "tags": [], "category": "Other",
                  "safety": story_ai.SAFETY_REVIEW, "safety_reason": "Scan error — held for review."}
    safety = result["safety"]
    title = result["title"] or fallback_title or "Untitled Story"
    if safety == story_ai.SAFETY_BLOCK:
        sync.stories_blocked.insert_one({
            "title": title, "safety_reason": result.get("safety_reason", ""),
            "author_id": user_id, "author_username": username,
            "source": source, "original_filename": original_filename,
            "word_count": wc, "created_at": datetime.now(timezone.utc).isoformat(),
        })
        return {"status": "blocked", "title": title, "story_id": None,
                "safety": safety, "safety_reason": result.get("safety_reason", "")}
    merged_tags = list(dict.fromkeys([*(result.get("tags") or []), *(extra_tags or [])]))
    status = "review" if safety == story_ai.SAFETY_REVIEW else "published"
    doc = {
        "title": title,
        "summary": result.get("summary", ""),
        "text_content": text,
        "word_count": wc,
        "tags": merged_tags,
        "category": result.get("category") or "Other",
        "safety_flag": safety,
        "safety_reason": result.get("safety_reason", ""),
        "status": status,
        "hidden": status != "published",
        "author_id": user_id,
        "author_username": username,
        "source": source,
        "original_filename": original_filename,
        "likes_count": 0,
        "comments_count": 0,
        "views": 0,
        "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    res = sync.stories.insert_one(doc)
    return {"status": status, "title": title, "story_id": str(res.inserted_id),
            "safety": safety, "safety_reason": result.get("safety_reason", "")}


def _story_scan_job(job_id: str, items: list, user_id: str, username: str, shared_tags: str):
    """Background: for each queued item AI-scan the (already extracted) text.
    block -> not stored; review -> stored hidden+queued; ok -> published."""
    sync = sync_db()
    extra_tags = [t.strip().lower() for t in (shared_tags or "").split(",") if t.strip()]
    for idx, it in enumerate(items):
        r = _ingest_story_text(
            sync, it.get("text") or "", source=it.get("source"),
            original_filename=it.get("original_filename"),
            fallback_title=it.get("fallback_title"),
            user_id=user_id, username=username, extra_tags=extra_tags,
        )
        item_patch = {
            f"items.{idx}.title": r["title"],
            f"items.{idx}.safety": r["safety"],
            f"items.{idx}.safety_reason": r["safety_reason"],
            f"items.{idx}.status": r["status"],
            f"items.{idx}.story_id": r["story_id"],
        }
        inc = {"done": 1}
        inc[r["status"] if r["status"] in ("published", "review", "blocked") else "review"] = 1
        sync.story_jobs.update_one({"_id": ObjectId(job_id)}, {"$set": item_patch, "$inc": inc})
    sync.story_jobs.update_one({"_id": ObjectId(job_id)},
                               {"$set": {"status": "completed",
                                         "updated_at": datetime.now(timezone.utc).isoformat()}})


@api_router.post("/stories/upload")
async def stories_upload(
    background_tasks: BackgroundTasks,
    files: List[UploadFile] = File(default=[]),
    text: str = Form(""),
    title: str = Form(""),
    tags: str = Form(""),
    user: dict = Depends(get_current_user),
):
    """Bulk or single upload. Accepts multiple .txt/.pdf/.docx files and/or one
    pasted text block. Extracts text now, then AI-scans in the background."""
    items = []
    for f in (files or []):
        name = (f.filename or "").strip()
        ext = (name.rsplit(".", 1)[-1] if "." in name else "").lower()
        if ext not in STORY_EXTS:
            continue
        raw = await f.read()
        if not raw or len(raw) > _MAX_STORY_BYTES:
            continue
        try:
            extracted = await run_in_threadpool(story_ai.extract_text, name, raw)
        except Exception as e:
            logger.error(f"text extraction failed for {name}: {e}")
            extracted = ""
        if not extracted or story_ai.word_count(extracted) < 20:
            continue
        base = name.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()
        items.append({"text": extracted[:200000], "source": "file",
                      "original_filename": name, "fallback_title": base[:120] or "Untitled Story"})
    if (text or "").strip() and story_ai.word_count(text) >= 20:
        items.append({"text": text.strip()[:200000], "source": "paste",
                      "original_filename": None, "fallback_title": (title or "").strip()[:120] or "Untitled Story"})
    if not items:
        raise HTTPException(status_code=400,
                            detail="No readable story found. Upload .txt/.pdf/.docx or paste at least ~20 words of text.")
    now = datetime.now(timezone.utc).isoformat()
    job = {
        "user_id": str(user["_id"]),
        "total": len(items),
        "done": 0, "published": 0, "review": 0, "blocked": 0,
        "status": "running",
        "items": [{"title": it["fallback_title"], "status": "scanning",
                   "story_id": None, "safety": None, "safety_reason": ""} for it in items],
        "created_at": now, "updated_at": now,
    }
    res = await db.story_jobs.insert_one(job)
    job_id = str(res.inserted_id)
    background_tasks.add_task(_story_scan_job, job_id, items, str(user["_id"]),
                             user["username"], tags or "")
    return {"ok": True, "job_id": job_id, "queued": len(items)}


def _serialize_story_job(j):
    return {
        "id": str(j["_id"]),
        "total": j.get("total", 0),
        "done": j.get("done", 0),
        "published": j.get("published", 0),
        "review": j.get("review", 0),
        "blocked": j.get("blocked", 0),
        "status": j.get("status"),
        "items": j.get("items", []),
        "created_at": j.get("created_at"),
        "updated_at": j.get("updated_at"),
    }


@api_router.get("/story-jobs/{job_id}")
async def get_story_job(job_id: str, user: dict = Depends(get_current_user)):
    try:
        j = await db.story_jobs.find_one({"_id": ObjectId(job_id)})
    except Exception:
        j = None
    if not j or j.get("user_id") != str(user["_id"]):
        raise HTTPException(status_code=404, detail="Job not found")
    return _serialize_story_job(j)


@api_router.get("/stories")
async def list_stories(
    request: Request,
    q: Optional[str] = None,
    tag: Optional[str] = None,
    category: Optional[str] = None,
    author: Optional[str] = None,
    sort: str = "recent",
    limit: int = 40,
    skip: int = 0,
):
    cu = await optional_user(request)
    if q:
        return {"items": await _search_stories(q, limit=min(limit, 60)),
                "categories": story_ai.STORY_CATEGORIES}
    query = {"is_deleted": {"$ne": True}}
    viewing_own = bool(author and cu and author.lower() == (cu.get("username") or "").lower())
    is_staff = bool(cu and cu.get("role") in ("admin", "moderator"))
    if not (viewing_own or is_staff):
        query["status"] = "published"
        query["hidden"] = {"$ne": True}
    if tag:
        query["tags"] = tag.lower()
    if category:
        query["category"] = category
    if author:
        query["author_username"] = author.lower()
    sort_field = [("likes_count", -1)] if sort == "popular" else [("created_at", -1)]
    docs = await db.stories.find(query).sort(sort_field).skip(skip).limit(min(limit, 60)).to_list(min(limit, 60))
    items = await _attach_story_likes(docs, cu)
    return {"items": items, "categories": story_ai.STORY_CATEGORIES}


@api_router.get("/stories/categories")
async def story_categories():
    return {"categories": story_ai.STORY_CATEGORIES}


@api_router.get("/stories/{story_id}")
async def get_story(story_id: str, request: Request):
    try:
        s = await db.stories.find_one({"_id": ObjectId(story_id), "is_deleted": {"$ne": True}})
    except Exception:
        s = None
    if not s:
        raise HTTPException(status_code=404, detail="Story not found")
    cu = await optional_user(request)
    is_owner = bool(cu and s.get("author_id") == str(cu["_id"]))
    is_staff = bool(cu and cu.get("role") in ("admin", "moderator"))
    if s.get("status") != "published" and not (is_owner or is_staff):
        raise HTTPException(status_code=404, detail="Story not found")
    await db.stories.update_one({"_id": s["_id"]}, {"$inc": {"views": 1}})
    liked = bool(cu and await db.story_likes.find_one({"user_id": str(cu["_id"]), "story_id": story_id}))
    author = await db.users.find_one({"_id": ObjectId(s["author_id"])}) if s.get("author_id") else None
    return serialize_story(s, author=author, liked=liked, full=True)


@api_router.post("/stories/{story_id}/like")
async def toggle_story_like(story_id: str, user: dict = Depends(get_current_user)):
    try:
        s = await db.stories.find_one({"_id": ObjectId(story_id)})
    except Exception:
        s = None
    if not s:
        raise HTTPException(status_code=404, detail="Story not found")
    existing = await db.story_likes.find_one({"user_id": str(user["_id"]), "story_id": story_id})
    if existing:
        await db.story_likes.delete_one({"_id": existing["_id"]})
        await db.stories.update_one({"_id": s["_id"]}, {"$inc": {"likes_count": -1}})
        liked = False
    else:
        await db.story_likes.insert_one({"user_id": str(user["_id"]), "story_id": story_id,
                                         "created_at": datetime.now(timezone.utc).isoformat()})
        await db.stories.update_one({"_id": s["_id"]}, {"$inc": {"likes_count": 1}})
        liked = True
    fresh = await db.stories.find_one({"_id": s["_id"]})
    return {"liked": liked, "likes_count": fresh.get("likes_count", 0)}


@api_router.delete("/stories/{story_id}")
async def delete_story(story_id: str, user: dict = Depends(get_current_user)):
    try:
        s = await db.stories.find_one({"_id": ObjectId(story_id)})
    except Exception:
        s = None
    if not s:
        raise HTTPException(status_code=404, detail="Story not found")
    if s.get("author_id") != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    await db.stories.update_one({"_id": s["_id"]}, {"$set": {"is_deleted": True}})
    return {"ok": True}


# ---- Admin: story review queue (borderline items held for a human) ----
@api_router.get("/admin/stories/review")
async def admin_stories_review(staff: dict = Depends(require_staff)):
    docs = await db.stories.find(
        {"is_deleted": {"$ne": True}, "status": "review"}
    ).sort("created_at", -1).limit(200).to_list(200)
    return [serialize_story(s, full=True) for s in docs]


@api_router.post("/admin/stories/{story_id}/approve")
async def admin_story_approve(story_id: str, staff: dict = Depends(require_staff)):
    r = await db.stories.update_one(
        {"_id": ObjectId(story_id)},
        {"$set": {"status": "published", "hidden": False, "safety_flag": "ok"}})
    if not r.matched_count:
        raise HTTPException(status_code=404, detail="Story not found")
    return {"ok": True}


@api_router.post("/admin/stories/{story_id}/reject")
async def admin_story_reject(story_id: str, staff: dict = Depends(require_staff)):
    r = await db.stories.update_one(
        {"_id": ObjectId(story_id)},
        {"$set": {"is_deleted": True, "status": "rejected"}})
    if not r.matched_count:
        raise HTTPException(status_code=404, detail="Story not found")
    return {"ok": True}


# ---------------------------------------------------------------------------
# Discord importer (Admin): pull a channel's full attachment history and archive
# it — documents (.txt/.pdf/.docx) -> Stories (AI-scanned), images/videos -> Media.
# Bot token lives server-side in .env and is never exposed to the client.
# ---------------------------------------------------------------------------
DOC_EXTS = {"txt", "md", "text", "pdf", "docx", "html", "htm"}
IMG_EXTS = {"jpg", "jpeg", "png", "gif", "webp"}


class DiscordImportReq(BaseModel):
    channel_id: str
    tags: Optional[str] = ""


def _discord_import_job(job_id: str, channel_id: str, user_id: str, username: str, tags: str):
    sync = sync_db()
    extra_tags = [t.strip().lower() for t in (tags or "").split(",") if t.strip()]

    def bump(**inc):
        sync.discord_jobs.update_one(
            {"_id": ObjectId(job_id)},
            {"$inc": inc, "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}})

    try:
        for att in discord_import.iter_attachments(channel_id):
            fn = att.get("filename") or "file"
            ext = fn.rsplit(".", 1)[-1].lower() if "." in fn else ""
            ct = (att.get("content_type") or "").lower()
            bump(scanned=1)
            try:
                if ext in DOC_EXTS:
                    data = discord_import.download(att["url"])
                    text = story_ai.extract_text(fn, data)
                    if not text or story_ai.word_count(text) < 20:
                        bump(skipped=1)
                        continue
                    base = fn.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()[:120]
                    r = _ingest_story_text(
                        sync, text[:200000], source="discord", original_filename=fn,
                        fallback_title=base or "Untitled Story", user_id=user_id,
                        username=username, extra_tags=extra_tags)
                    bump(**({"stories_blocked": 1} if r["status"] == "blocked" else {"stories": 1}))
                elif ext in IMG_EXTS or ext in VIDEO_EXTS or ct.startswith("image") or ct.startswith("video"):
                    data = discord_import.download(att["url"])
                    media_type = "video" if (ext in VIDEO_EXTS or ct.startswith("video")) else "image"
                    if not ext:
                        ext = "mp4" if media_type == "video" else "jpg"
                    content_type = MIME.get(ext, ct or ("video/mp4" if media_type == "video" else "image/jpeg"))
                    storage_path = f"{APP_NAME}/uploads/{user_id}/{uuid.uuid4()}.{ext}"
                    put_object(storage_path, data, content_type)
                    doc = {
                        "title": (fn.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()[:200]) or "Discord media",
                        "description": "",
                        "media_type": media_type,
                        "storage_path": storage_path,
                        "content_type": content_type,
                        "tags": list(extra_tags),
                        "author_id": user_id,
                        "author_username": username,
                        "likes_count": 0, "comments_count": 0, "views": 0,
                        "is_deleted": False, "is_private": False,
                        "source": "discord_import",
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    }
                    res = sync.media.insert_one(doc)
                    mid = str(res.inserted_id)
                    try:
                        if media_type == "video":
                            process_video_media(mid, user_id, storage_path, ext)
                        else:
                            process_image_media(mid, user_id, storage_path, ext)
                    except Exception as e:
                        logger.error(f"Discord media processing failed for {mid}: {e}")
                    bump(media=1)
                else:
                    bump(skipped=1)
            except Exception as e:
                logger.error(f"Discord attachment failed ({fn}): {e}")
                bump(failed=1)
    except Exception as e:
        logger.error(f"Discord import job {job_id} error: {e}")
        sync.discord_jobs.update_one({"_id": ObjectId(job_id)}, {"$set": {"error": str(e)[:300]}})
    sync.discord_jobs.update_one(
        {"_id": ObjectId(job_id)},
        {"$set": {"status": "completed", "updated_at": datetime.now(timezone.utc).isoformat()}})


@api_router.get("/admin/discord/status")
async def discord_config_status(staff: dict = Depends(require_staff)):
    return {"configured": bool(os.environ.get("DISCORD_BOT_TOKEN", "").strip())}


@api_router.post("/admin/discord/check")
async def discord_check_channel(req: DiscordImportReq, staff: dict = Depends(require_staff)):
    if not os.environ.get("DISCORD_BOT_TOKEN", "").strip():
        raise HTTPException(status_code=503, detail="Discord bot token isn't configured on the server.")
    try:
        info = await run_in_threadpool(discord_import.check_channel, req.channel_id.strip())
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Can't access that channel: {str(e)[:160]}")
    return info


@api_router.post("/admin/discord/import")
async def discord_import_start(req: DiscordImportReq, background_tasks: BackgroundTasks, staff: dict = Depends(require_staff)):
    if not os.environ.get("DISCORD_BOT_TOKEN", "").strip():
        raise HTTPException(status_code=503, detail="Discord bot token isn't configured on the server.")
    channel_id = req.channel_id.strip()
    try:
        info = await run_in_threadpool(discord_import.check_channel, channel_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Can't access that channel: {str(e)[:160]}")
    now = datetime.now(timezone.utc).isoformat()
    job = {
        "channel_id": channel_id, "channel_name": info.get("name"),
        "user_id": str(staff["_id"]),
        "scanned": 0, "stories": 0, "stories_blocked": 0, "media": 0, "skipped": 0, "failed": 0,
        "status": "running", "error": None, "created_at": now, "updated_at": now,
    }
    res = await db.discord_jobs.insert_one(job)
    job_id = str(res.inserted_id)
    background_tasks.add_task(_discord_import_job, job_id, channel_id,
                             str(staff["_id"]), staff["username"], req.tags or "")
    return {"ok": True, "job_id": job_id, "channel_name": info.get("name")}


@api_router.get("/admin/discord/import/{job_id}")
async def discord_import_status(job_id: str, staff: dict = Depends(require_staff)):
    try:
        j = await db.discord_jobs.find_one({"_id": ObjectId(job_id)})
    except Exception:
        j = None
    if not j:
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "id": str(j["_id"]), "channel_id": j.get("channel_id"), "channel_name": j.get("channel_name"),
        "scanned": j.get("scanned", 0), "stories": j.get("stories", 0),
        "stories_blocked": j.get("stories_blocked", 0), "media": j.get("media", 0),
        "skipped": j.get("skipped", 0), "failed": j.get("failed", 0),
        "status": j.get("status"), "error": j.get("error"),
        "created_at": j.get("created_at"), "updated_at": j.get("updated_at"),
    }


# ---- Internal endpoints for the Discord bot (shared-secret auth, not for browsers) ----
def _require_bot_secret(x_bot_secret: str = Header(default="")):
    expected = os.environ.get("DISCORD_BOT_API_SECRET", "").strip()
    if not expected or x_bot_secret != expected:
        raise HTTPException(status_code=401, detail="Invalid bot secret")
    return True


async def _system_actor() -> dict:
    """The user imports are attributed to — first admin, else any user."""
    u = await db.users.find_one({"role": "admin"}) or await db.users.find_one({})
    if not u:
        raise HTTPException(status_code=500, detail="No user to attribute the import to")
    return u


class BotArchiveReq(BaseModel):
    channel_id: str
    channel_name: Optional[str] = None
    tags: Optional[str] = ""
    invoked_by: Optional[str] = None


@api_router.post("/integrations/discord/archive")
async def bot_archive_channel(req: BotArchiveReq, background_tasks: BackgroundTasks, _ok: bool = Depends(_require_bot_secret)):
    if not os.environ.get("DISCORD_BOT_TOKEN", "").strip():
        raise HTTPException(status_code=503, detail="Discord bot token isn't configured.")
    channel_id = req.channel_id.strip()
    try:
        info = await run_in_threadpool(discord_import.check_channel, channel_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Can't access that channel: {str(e)[:160]}")
    actor = await _system_actor()
    now = datetime.now(timezone.utc).isoformat()
    job = {
        "channel_id": channel_id, "channel_name": req.channel_name or info.get("name"),
        "user_id": str(actor["_id"]), "invoked_by": req.invoked_by, "via": "discord_bot",
        "scanned": 0, "stories": 0, "stories_blocked": 0, "media": 0, "skipped": 0, "failed": 0,
        "status": "running", "error": None, "created_at": now, "updated_at": now,
    }
    res = await db.discord_jobs.insert_one(job)
    job_id = str(res.inserted_id)
    background_tasks.add_task(_discord_import_job, job_id, channel_id,
                             str(actor["_id"]), actor["username"], req.tags or "")
    return {"ok": True, "job_id": job_id, "channel_name": req.channel_name or info.get("name")}


@api_router.get("/integrations/discord/job/{job_id}")
async def bot_job_status(job_id: str, _ok: bool = Depends(_require_bot_secret)):
    try:
        j = await db.discord_jobs.find_one({"_id": ObjectId(job_id)})
    except Exception:
        j = None
    if not j:
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "id": str(j["_id"]), "channel_name": j.get("channel_name"),
        "scanned": j.get("scanned", 0), "stories": j.get("stories", 0),
        "stories_blocked": j.get("stories_blocked", 0), "media": j.get("media", 0),
        "skipped": j.get("skipped", 0), "failed": j.get("failed", 0),
        "status": j.get("status"), "error": j.get("error"),
    }


# ---------------------------------------------------------------------------
# AI settings (admin): per-feature Gemini model switcher + key health probe.
# Stored in `settings` (doc _id="ai_config") so it changes at runtime, no redeploy.
# ---------------------------------------------------------------------------
async def _load_ai_overrides():
    doc = await db.settings.find_one({"_id": "ai_config"})
    own_gemini.set_model_overrides((doc or {}).get("models", {}))


class AiConfigReq(BaseModel):
    models: dict


@api_router.get("/admin/ai/config")
async def admin_ai_config(staff: dict = Depends(require_staff)):
    doc = await db.settings.find_one({"_id": "ai_config"})
    return {
        "features": own_gemini.FEATURES,
        "models": (doc or {}).get("models", {}),
        "defaults": {"text": own_gemini.TEXT_MODEL, "image": own_gemini.IMAGE_MODEL},
    }


@api_router.put("/admin/ai/config")
async def admin_ai_config_save(req: AiConfigReq, staff: dict = Depends(require_staff)):
    models = {k: str(v).strip() for k, v in (req.models or {}).items()
              if k in own_gemini.FEATURES and str(v).strip()}
    await db.settings.update_one({"_id": "ai_config"}, {"$set": {"models": models}}, upsert=True)
    own_gemini.set_model_overrides(models)
    return {"ok": True, "models": models}


@api_router.get("/admin/ai/models")
async def admin_ai_models(staff: dict = Depends(require_staff)):
    if not own_gemini.enabled():
        return {"text": [], "image": [], "error": "GEMINI_API_KEY is not set."}
    try:
        return await run_in_threadpool(own_gemini.list_models)
    except Exception as e:
        return {"text": [], "image": [], "error": str(e)[:240]}


@api_router.get("/admin/ai/health")
async def admin_ai_health(staff: dict = Depends(require_staff)):
    return await run_in_threadpool(own_gemini.health)


# ---- KSI (KinkVault Semantic Index) — Phase 3a, shadow mode ----
def _ksi_first_frame(media):
    """Return one PIL image for a media item (cover), or None."""
    try:
        from PIL import Image
        local = ensure_cached(media["storage_path"])
        ext = media["storage_path"].rsplit(".", 1)[-1].lower()
        if media.get("media_type") == "video":
            with open(local, "rb") as f:
                data = f.read()
            poster = make_video_poster(data, ext)
            return Image.open(io.BytesIO(poster)) if poster else None
        return Image.open(local)
    except Exception as e:
        logger.warning(f"KSI frame load failed for {media.get('_id')}: {e}")
        return None


def _ksi_reindex_job(limit: int, only_unindexed: bool):
    sync = sync_db()
    ksi.ensure_ontology(sync)
    q = {"is_deleted": {"$ne": True}}
    done = {c["media_id"] for c in sync.ksi_content.find({}, {"media_id": 1})} if only_unindexed else set()
    total_target = sync.media.count_documents(q)
    sync.ksi_progress.update_one({"_id": "state"}, {"$set": {
        "_id": "state", "running": True, "processed": 0, "indexed": 0, "review": 0,
        "failed": 0, "target": min(limit, total_target),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
    n_ok = n_review = n_fail = n_proc = 0
    cursor = sync.media.find(q, no_cursor_timeout=True).sort("created_at", -1)
    try:
        for m in cursor:
            if n_proc >= limit:
                break
            if str(m["_id"]) in done:
                continue
            # cooperative cancel
            st = sync.ksi_progress.find_one({"_id": "state"})
            if st and st.get("cancel"):
                break
            try:
                r = ksi.index_media(sync, m, _ksi_first_frame(m))
                if r["status"] == "needs_review":
                    n_review += 1
                else:
                    n_ok += 1
            except Exception as e:
                logger.error(f"KSI index failed for {m.get('_id')}: {e}")
                n_fail += 1
            n_proc += 1
            if n_proc % 5 == 0 or n_proc == 1:
                sync.ksi_progress.update_one({"_id": "state"}, {"$set": {
                    "processed": n_proc, "indexed": n_ok, "review": n_review, "failed": n_fail,
                    "updated_at": datetime.now(timezone.utc).isoformat()}})
    finally:
        cursor.close()
    sync.ksi_progress.update_one({"_id": "state"}, {"$set": {
        "running": False, "cancel": False, "processed": n_proc, "indexed": n_ok,
        "review": n_review, "failed": n_fail, "finished_at": datetime.now(timezone.utc).isoformat()}})
    sync.ksi_runs.insert_one({"limit": limit, "indexed": n_ok, "review": n_review, "failed": n_fail,
                              "processed": n_proc, "finished_at": datetime.now(timezone.utc).isoformat()})


@api_router.post("/admin/ksi/reindex")
async def ksi_reindex(background_tasks: BackgroundTasks, staff: dict = Depends(require_staff),
                      limit: int = 200, only_unindexed: bool = True, all: bool = False):
    if not own_gemini.enabled():
        raise HTTPException(status_code=503, detail="GEMINI_API_KEY not configured")
    st = await db.ksi_progress.find_one({"_id": "state"})
    if st and st.get("running"):
        raise HTTPException(status_code=409, detail="An index run is already in progress")
    eff_limit = 10_000_000 if all else min(limit, 5000)
    background_tasks.add_task(_ksi_reindex_job, eff_limit, only_unindexed)
    return {"ok": True, "queued": "all" if all else eff_limit}


@api_router.get("/admin/ksi/progress")
async def ksi_progress(staff: dict = Depends(require_staff)):
    st = await db.ksi_progress.find_one({"_id": "state"})
    if not st:
        return {"running": False, "processed": 0}
    st.pop("_id", None)
    return st


@api_router.post("/admin/ksi/cancel")
async def ksi_cancel(staff: dict = Depends(require_staff)):
    """Stop a running index. If the worker is alive it halts after the current item;
    if the run is stale (worker died — no heartbeat for >90s), clear it immediately so
    a new run can start."""
    st = await db.ksi_progress.find_one({"_id": "state"})
    stale = True
    if st and st.get("running"):
        try:
            beat = st.get("updated_at") or st.get("started_at")
            stale = (datetime.now(timezone.utc) - datetime.fromisoformat(beat)).total_seconds() > 90
        except Exception:
            stale = True
    if stale:
        await db.ksi_progress.update_one({"_id": "state"}, {"$set": {
            "running": False, "cancel": False,
            "finished_at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
        return {"ok": True, "cleared": True}
    await db.ksi_progress.update_one({"_id": "state"}, {"$set": {"cancel": True}}, upsert=True)
    return {"ok": True, "cleared": False}


@api_router.post("/admin/ksi/purge-tags")
async def ksi_purge_tags(staff: dict = Depends(require_staff)):
    """Permanently remove the legacy flat `tags` field from all media. Existing tags
    that were already imported into KSI as evidence are preserved in ksi_evidence."""
    r = await db.media.update_many({"tags": {"$exists": True}}, {"$unset": {"tags": ""}})
    return {"ok": True, "cleared": r.modified_count}


@api_router.post("/admin/ksi/review/accept-all")
async def ksi_review_accept_all(staff: dict = Depends(require_staff)):
    """Bulk-accept the KSI manual review queue: mark every needs_review item as indexed
    (accept the AI's tags as-is) and clear the queue. For libraries with thousands queued."""
    r1 = await db.ksi_content.update_many({"status": "needs_review"}, {"$set": {
        "status": "indexed", "review_accepted": True,
        "updated_at": datetime.now(timezone.utc).isoformat()}})
    r2 = await db.ksi_review_queue.update_many({"resolved": {"$ne": True}},
                                               {"$set": {"resolved": True}})
    return {"ok": True, "accepted": r1.modified_count, "queue_cleared": r2.modified_count}


# ---------------- Content safety scan (remove minors / women) ----------------
SAFETY_MINOR_TH = 0.35   # aggressive: remove on moderate suspicion
SAFETY_WOMAN_TH = 0.45


def _classify_safety(pil):
    """Return {minor, woman, reason} in 0..1, or None if the model couldn't judge."""
    if pil is None or not own_gemini.enabled():
        return None
    system = ("You are a strict content-safety classifier for an adult (18+) gay men's "
              "fetish archive. Judge ONLY what is visibly depicted in the image. Return the "
              "requested JSON only, no prose.")
    prompt = ("Return ONLY minified JSON: {\"minor\":0-1,\"woman\":0-1,\"reason\":\"short\"}. "
              "minor = likelihood that ANY visible person appears to be UNDER 18 "
              "(judge by face/body development; if childlike or ambiguous youth, score high). "
              "woman = likelihood that ANY visible person appears to be a woman / female. "
              "If only clearly-adult men are visible, both are near 0.")
    try:
        raw = own_gemini.generate_vision(system, prompt, [pil], True, "tagging").strip()
        a, b = raw.find("{"), raw.rfind("}")
        if a < 0:
            return None
        d = json.loads(raw[a:b + 1])
        return {"minor": float(d.get("minor") or 0), "woman": float(d.get("woman") or 0),
                "reason": str(d.get("reason") or "")[:160]}
    except Exception as e:
        logger.warning(f"safety classify failed: {e}")
        return None


def _safety_scan_job(limit, only_unscanned):
    sync = sync_db()
    q = {"is_deleted": {"$ne": True}}
    if only_unscanned:
        q["safety_scanned"] = {"$ne": True}
    total_target = min(limit, sync.media.count_documents(q))
    now = lambda: datetime.now(timezone.utc).isoformat()
    sync.safety_progress.update_one({"_id": "state"}, {"$set": {
        "_id": "state", "running": True, "cancel": False, "processed": 0, "flagged": 0,
        "minors": 0, "women": 0, "failed": 0, "target": total_target,
        "started_at": now(), "updated_at": now()}}, upsert=True)
    n_proc = n_flag = n_minor = n_woman = n_fail = 0
    cursor = sync.media.find(q, no_cursor_timeout=True).sort("created_at", -1)
    try:
        for m in cursor:
            if n_proc >= limit:
                break
            st = sync.safety_progress.find_one({"_id": "state"})
            if st and st.get("cancel"):
                break
            try:
                res = _classify_safety(_ksi_first_frame(m))
            except Exception as e:
                logger.error(f"safety scan frame failed {m.get('_id')}: {e}")
                res = None
            if res is None:
                n_fail += 1
            else:
                is_minor = res["minor"] >= SAFETY_MINOR_TH
                is_woman = res["woman"] >= SAFETY_WOMAN_TH
                if is_minor or is_woman:
                    reason = "minor" if is_minor else "woman"
                    conf = res["minor"] if is_minor else res["woman"]
                    sync.media.update_one({"_id": m["_id"]}, {"$set": {
                        "is_deleted": True, "moderation_removed": True,
                        "moderation_reason": reason, "moderation_confidence": round(conf, 3),
                        "moderation_note": res.get("reason", ""), "moderation_at": now()}})
                    n_flag += 1
                    n_minor += 1 if is_minor else 0
                    n_woman += 1 if (is_woman and not is_minor) else 0
            sync.media.update_one({"_id": m["_id"]}, {"$set": {"safety_scanned": True}})
            n_proc += 1
            if n_proc % 3 == 0 or n_proc == 1:
                sync.safety_progress.update_one({"_id": "state"}, {"$set": {
                    "processed": n_proc, "flagged": n_flag, "minors": n_minor,
                    "women": n_woman, "failed": n_fail, "updated_at": now()}})
    finally:
        cursor.close()
    sync.safety_progress.update_one({"_id": "state"}, {"$set": {
        "running": False, "cancel": False, "processed": n_proc, "flagged": n_flag,
        "minors": n_minor, "women": n_woman, "failed": n_fail, "finished_at": now()}})


@api_router.post("/admin/safety/scan")
async def safety_scan(background_tasks: BackgroundTasks, admin: dict = Depends(require_admin),
                      limit: int = 500, only_unscanned: bool = True, all: bool = False):
    if not own_gemini.enabled():
        raise HTTPException(status_code=503, detail="GEMINI_API_KEY not configured")
    st = await db.safety_progress.find_one({"_id": "state"})
    if st and st.get("running"):
        raise HTTPException(status_code=409, detail="A safety scan is already in progress")
    eff = 10_000_000 if all else min(limit, 20000)
    background_tasks.add_task(_safety_scan_job, eff, only_unscanned)
    return {"ok": True, "queued": "all" if all else eff}


@api_router.get("/admin/safety/progress")
async def safety_progress(admin: dict = Depends(require_admin)):
    st = await db.safety_progress.find_one({"_id": "state"})
    if not st:
        return {"running": False, "processed": 0}
    st.pop("_id", None)
    return st


@api_router.post("/admin/safety/cancel")
async def safety_cancel(admin: dict = Depends(require_admin)):
    st = await db.safety_progress.find_one({"_id": "state"})
    stale = True
    if st and st.get("running"):
        try:
            beat = st.get("updated_at") or st.get("started_at")
            stale = (datetime.now(timezone.utc) - datetime.fromisoformat(beat)).total_seconds() > 120
        except Exception:
            stale = True
    if stale:
        await db.safety_progress.update_one({"_id": "state"}, {"$set": {
            "running": False, "cancel": False, "finished_at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
        return {"ok": True, "cleared": True}
    await db.safety_progress.update_one({"_id": "state"}, {"$set": {"cancel": True}}, upsert=True)
    return {"ok": True, "cleared": False}


@api_router.get("/admin/safety/flagged")
async def safety_flagged(admin: dict = Depends(require_admin), limit: int = 200):
    docs = await db.media.find({"moderation_removed": True}).sort("moderation_at", -1).limit(min(limit, 500)).to_list(500)
    total = await db.media.count_documents({"moderation_removed": True})
    out = [{"id": str(d["_id"]), "title": d.get("title", ""), "media_type": d.get("media_type"),
            "reason": d.get("moderation_reason"), "confidence": d.get("moderation_confidence"),
            "note": d.get("moderation_note", ""),
            "thumb_url": media_url(d["thumb_path"]) if d.get("thumb_path") else None,
            "url": media_url(d["storage_path"]) if d.get("storage_path") else None} for d in docs]
    return {"total": total, "items": out}


@api_router.post("/admin/safety/{media_id}/restore")
async def safety_restore(media_id: str, admin: dict = Depends(require_admin)):
    r = await db.media.update_one({"_id": ObjectId(media_id)}, {"$set": {"is_deleted": False},
        "$unset": {"moderation_removed": "", "moderation_reason": "", "moderation_confidence": "",
                   "moderation_note": "", "moderation_at": ""}})
    if not r.matched_count:
        raise HTTPException(status_code=404, detail="Not found")
    return {"ok": True}


@api_router.post("/admin/safety/{media_id}/purge")
async def safety_purge(media_id: str, admin: dict = Depends(require_admin)):
    m = await db.media.find_one({"_id": ObjectId(media_id)})
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    for a in (m.get("assets") or []):
        if a.get("storage_path"):
            await run_in_threadpool(delete_object, a["storage_path"])
    if m.get("storage_path"):
        await run_in_threadpool(delete_object, m["storage_path"])
    await db.media.delete_one({"_id": m["_id"]})
    return {"ok": True}


@api_router.post("/admin/safety/purge-all")
async def safety_purge_all(admin: dict = Depends(require_admin)):
    docs = await db.media.find({"moderation_removed": True}).to_list(100000)
    n = 0
    for m in docs:
        for a in (m.get("assets") or []):
            if a.get("storage_path"):
                await run_in_threadpool(delete_object, a["storage_path"])
        if m.get("storage_path"):
            await run_in_threadpool(delete_object, m["storage_path"])
        await db.media.delete_one({"_id": m["_id"]})
        n += 1
    return {"ok": True, "purged": n}


_TTL_CACHE: dict = {}

def _cache_get(key, ttl):
    hit = _TTL_CACHE.get(key)
    return hit[1] if hit and time.time() - hit[0] < ttl else None

def _cache_set(key, value):
    if len(_TTL_CACHE) > 2000:
        _TTL_CACHE.clear()
    _TTL_CACHE[key] = (time.time(), value)
    return value

async def _media_by_ids(ids: list) -> list:
    """Fetch public media for ids in ONE query, preserving the given order."""
    oids = [ObjectId(i) for i in ids if ObjectId.is_valid(i)]
    if not oids:
        return []
    rows = await db.media.find({"_id": {"$in": oids}, "is_deleted": {"$ne": True},
                                "is_private": {"$ne": True}}).to_list(len(oids))
    by_id = {str(r["_id"]): r for r in rows}
    return [by_id[i] for i in ids if i in by_id]

async def _concept_counts() -> dict:
    """{concept_key: item count} via one aggregation, cached 10 minutes."""
    hit = _cache_get("concept_counts", 600)
    if hit is not None:
        return hit
    rows = await db.ksi_content_concept.aggregate([
        {"$match": {"state": {"$in": ["CONFIRMED", "PROBABLE", "POSSIBLE"]}}},
        {"$group": {"_id": "$concept_key", "n": {"$sum": 1}}},
    ]).to_list(None)
    return _cache_set("concept_counts", {r["_id"]: r["n"] for r in rows})

@api_router.get("/foryou")
async def for_you(request: Request, limit: int = 30, skip: int = 0, refresh: bool = False):
    user = await get_current_user(request)
    uid = str(user["_id"])
    limit, skip = max(1, min(limit, 50)), max(0, skip)
    liked = [l["media_id"] for l in await db.likes.find({"user_id": uid}, {"media_id": 1}).to_list(500)]
    saved = [s["media_id"] for s in await db.saved.find({"user_id": uid}, {"media_id": 1}).to_list(500)]
    ckey = ("foryou", uid, len(liked), len(saved))
    cached = None if (refresh and skip == 0) else _cache_get(ckey, 900)
    if cached is None:
        cached = _cache_set(ckey, await run_in_threadpool(ksi.recommend, sync_db(), liked, saved, [], 600))
    recs, interest = cached
    by_mid = {r["media_id"]: r for r in recs}
    docs = await _media_by_ids([r["media_id"] for r in recs[skip:skip + limit]])
    reasons = {str(d["_id"]): by_mid[str(d["_id"])] for d in docs}
    if len(docs) < limit:  # recs exhausted -> continue with recent public media
        rec_oids = []
        for r in recs:
            try:
                rec_oids.append(ObjectId(r["media_id"]))
            except Exception:
                pass
        offset = max(0, skip - len(recs))
        docs += await db.media.find({"is_deleted": {"$ne": True}, "is_private": {"$ne": True}, "hidden": {"$ne": True},
                                     "_id": {"$nin": rec_oids}}).sort("created_at", -1).skip(offset).limit(limit - len(docs)).to_list(limit)
    items = await _attach_liked(docs, user)
    for it in items:
        it["why"] = reasons.get(it["id"])
    return {"items": items, "interest": interest, "count": len(items),
            "personalized": bool(reasons), "has_more": len(items) >= limit}


@api_router.get("/concepts")
async def public_concepts():
    hit = _cache_get("concepts_list", 600)
    if hit is not None:
        return hit
    counts = await _concept_counts()
    docs = await db.ksi_concepts.find({"active": True}, {"label": 1, "kind": 1}).to_list(5000)
    out = [{"key": d["_id"], "label": d["label"], "kind": d["kind"], "count": counts.get(d["_id"], 0)} for d in docs]
    out.sort(key=lambda x: -x["count"])
    return _cache_set("concepts_list", {"concepts": out})


@api_router.get("/c/{key}")
async def concept_page(key: str, request: Request):
    cu = await optional_user(request)
    concept = await db.ksi_concepts.find_one({"_id": key, "active": True})
    if not concept:
        raise HTTPException(status_code=404, detail="Concept not found")
    ccs = await db.ksi_content_concept.find(
        {"concept_key": key, "state": {"$in": ["CONFIRMED", "PROBABLE", "POSSIBLE"]}}, {"media_id": 1}
    ).sort("confidence", -1).limit(60).to_list(60)
    docs = await _media_by_ids(list(dict.fromkeys(cc["media_id"] for cc in ccs)))
    items = await _attach_liked(docs, cu)
    following = bool(cu and await db.concept_follows.find_one({"user_id": str(cu["_id"]), "concept_key": key}))
    return {"concept": {"key": key, "label": concept["label"], "kind": concept["kind"],
                        "synonyms": concept.get("synonyms", []), "following": following}, "items": items, "count": len(items)}


@api_router.get("/home/collections")
async def home_collections(request: Request, limit: int = 6, per: int = 14):
    """Top KSI concepts as Netflix-style themed rows for the Home page."""
    cu = await optional_user(request)
    states = {"$in": ["CONFIRMED", "PROBABLE", "POSSIBLE"]}
    counts = await _concept_counts()
    concepts = await db.ksi_concepts.find({"active": True}, {"label": 1, "kind": 1}).to_list(5000)
    scored = sorted([(counts.get(d["_id"], 0), d) for d in concepts if counts.get(d["_id"], 0) >= 2],
                    key=lambda x: -x[0])
    out = []
    for cnt, d in scored[: max(1, min(limit, 10))]:
        ccs = await db.ksi_content_concept.find(
            {"concept_key": d["_id"], "state": states}, {"media_id": 1}
        ).sort("confidence", -1).limit(per * 3).to_list(per * 3)
        docs = (await _media_by_ids(list(dict.fromkeys(cc["media_id"] for cc in ccs))))[:per]
        if len(docs) < 2:
            continue
        items = await _attach_liked(docs, cu)
        out.append({"key": d["_id"], "label": d["label"], "kind": d["kind"], "count": cnt, "items": items})
    return {"collections": out}


@api_router.get("/admin/ksi/stats")
async def ksi_stats(staff: dict = Depends(require_staff)):
    total = await db.media.count_documents({"is_deleted": {"$ne": True}})
    indexed = await db.ksi_content.count_documents({"status": "indexed"})
    review = await db.ksi_content.count_documents({"status": "needs_review"})
    concepts = await db.ksi_concepts.count_documents({"active": True})
    suggestions = await db.ksi_concept_suggestions.count_documents({"status": "pending"})
    last = await db.ksi_runs.find_one(sort=[("finished_at", -1)])
    if last:
        last.pop("_id", None)
    return {"media_total": total, "ksi_indexed": indexed, "ksi_needs_review": review,
            "ontology_concepts": concepts, "pending_suggestions": suggestions, "last_run": last}


@api_router.get("/admin/ksi/ontology")
async def ksi_ontology(staff: dict = Depends(require_staff)):
    docs = await db.ksi_concepts.find({"active": True}).to_list(1000)
    return {"concepts": [{"key": d["_id"], "label": d["label"], "kind": d["kind"],
                          "parents": d.get("parents", []), "synonyms": d.get("synonyms", [])} for d in docs]}


@api_router.get("/admin/ksi/review")
async def ksi_review(staff: dict = Depends(require_staff)):
    items = await db.ksi_review_queue.find({"resolved": {"$ne": True}}).limit(100).to_list(100)
    out = []
    for it in items:
        m = await db.media.find_one({"_id": ObjectId(it["media_id"])}, {"title": 1, "storage_path": 1, "media_type": 1})
        out.append({"media_id": it["media_id"], "reasons": it.get("reasons", []),
                    "title": (m or {}).get("title"), "media_type": (m or {}).get("media_type")})
    return out


@api_router.get("/admin/ksi/content/{media_id}")
async def ksi_content_detail(media_id: str, staff: dict = Depends(require_staff)):
    """The 'Why was this tagged?' view: arbitrated concepts + full evidence breakdown."""
    content = await db.ksi_content.find_one({"media_id": media_id})
    if not content:
        raise HTTPException(status_code=404, detail="Not indexed yet")
    content.pop("_id", None)
    concepts = await db.ksi_content_concept.find({"media_id": media_id}).to_list(500)
    concepts.sort(key=lambda c: c.get("confidence", 0), reverse=True)
    for c in concepts:
        c.pop("_id", None)
    m = await db.media.find_one({"_id": ObjectId(media_id)})
    return {"content": content, "concepts": concepts,
            "media": {"title": (m or {}).get("title"), "existing_tags": (m or {}).get("tags", []),
                      "url": media_url((m or {}).get("storage_path", "")) if m else None,
                      "thumb_url": media_url((m or {}).get("thumb_path")) if m and m.get("thumb_path") else None}}


class KsiSearchReq(BaseModel):
    query: str
    limit: int = 20


@api_router.post("/admin/ksi/search")
async def ksi_search(req: KsiSearchReq, staff: dict = Depends(require_staff)):
    """Shadow hybrid search (semantic vector + ontology concepts). Does NOT touch the
    production search engine — for evaluation only."""
    if not own_gemini.enabled():
        raise HTTPException(status_code=503, detail="GEMINI_API_KEY not configured")
    results, expanded = await run_in_threadpool(ksi.search, sync_db(), req.query, min(req.limit, 50))
    out = []
    for r in results:
        m = await db.media.find_one({"_id": ObjectId(r["media_id"])},
                                    {"title": 1, "storage_path": 1, "thumb_path": 1, "media_type": 1})
        if not m:
            continue
        out.append({**r, "title": m.get("title"), "media_type": m.get("media_type"),
                    "thumb_url": media_url(m["thumb_path"]) if m.get("thumb_path") else None})
    return {"query": req.query, "expanded_concepts": expanded, "count": len(out), "results": out}


class KsiCorrectionReq(BaseModel):
    concept_key: str
    action: str  # confirm | add | remove
    reason: str = ""


@api_router.post("/admin/ksi/content/{media_id}/correct")
async def ksi_correct(media_id: str, req: KsiCorrectionReq, staff: dict = Depends(require_staff)):
    if req.action not in ("confirm", "add", "remove"):
        raise HTTPException(status_code=400, detail="action must be confirm|add|remove")
    concept = await db.ksi_concepts.find_one({"_id": req.concept_key, "active": True})
    if not concept:
        raise HTTPException(status_code=404, detail="Unknown concept key")
    return await run_in_threadpool(ksi.apply_correction, sync_db(), media_id,
                                   req.concept_key, req.action, req.reason, staff["username"])


class KsiConceptReq(BaseModel):
    key: str
    label: str
    kind: str
    parents: List[str] = []
    synonyms: List[str] = []


@api_router.post("/admin/ksi/ontology")
async def ksi_ontology_upsert(req: KsiConceptReq, staff: dict = Depends(require_staff)):
    key = req.key.strip().lower().replace(" ", "_")
    await db.ksi_concepts.update_one({"_id": key}, {"$set": {
        "label": req.label.strip() or key, "kind": req.kind.strip() or "concept",
        "parents": [p.strip().lower().replace(" ", "_") for p in req.parents if p.strip()],
        "synonyms": sorted({s.strip().lower() for s in req.synonyms if s.strip()}),
        "active": True, "ontology_version": ksi.ONTOLOGY_VERSION}}, upsert=True)
    return {"ok": True, "key": key}


@api_router.post("/admin/ksi/ontology/{key}/deactivate")
async def ksi_ontology_deactivate(key: str, staff: dict = Depends(require_staff)):
    r = await db.ksi_concepts.update_one({"_id": key}, {"$set": {"active": False}})
    if not r.matched_count:
        raise HTTPException(status_code=404, detail="Concept not found")
    return {"ok": True}


class KsiMergeReq(BaseModel):
    from_key: str
    into_key: str


@api_router.post("/admin/ksi/ontology/merge")
async def ksi_ontology_merge(req: KsiMergeReq, staff: dict = Depends(require_staff)):
    src = await db.ksi_concepts.find_one({"_id": req.from_key})
    dst = await db.ksi_concepts.find_one({"_id": req.into_key, "active": True})
    if not src or not dst:
        raise HTTPException(status_code=404, detail="Concept not found")
    merged_syn = sorted(set(dst.get("synonyms", []) + src.get("synonyms", []) + [src["_id"], src.get("label", "").lower()]))
    await db.ksi_concepts.update_one({"_id": req.into_key}, {"$set": {"synonyms": merged_syn}})
    await db.ksi_concepts.update_one({"_id": req.from_key}, {"$set": {"active": False, "merged_into": req.into_key}})
    return {"ok": True, "into": req.into_key, "synonyms": merged_syn}


@api_router.get("/admin/ksi/suggestions")
async def ksi_suggestions(staff: dict = Depends(require_staff)):
    """Concepts the index DISCOVERED in media but that aren't in the ontology yet.
    Pending ones await approval; approved ones were auto-added (frequent + confident)."""
    pending = await db.ksi_concept_suggestions.find({"status": "pending"}).to_list(500)
    pending.sort(key=lambda s: (s.get("count", 0), s.get("max_confidence", 0)), reverse=True)
    approved = await db.ksi_concept_suggestions.find(
        {"status": "approved"}).sort("approved_at", -1).limit(30).to_list(30)

    async def _thumb(s):
        for mid in (s.get("sample_media_ids") or [])[:1]:
            try:
                m = await db.media.find_one({"_id": ObjectId(mid)}, {"thumb_path": 1})
                if m and m.get("thumb_path"):
                    return media_url(m["thumb_path"])
            except Exception:
                pass
        return None

    out_pending = []
    for s in pending:
        out_pending.append({"key": s["_id"], "label": s.get("label"), "kind": s.get("kind"),
                            "count": s.get("count", 0), "max_confidence": s.get("max_confidence", 0),
                            "thumb_url": await _thumb(s)})
    out_approved = [{"key": s["_id"], "label": s.get("label"), "kind": s.get("kind"),
                     "approved_by": s.get("approved_by")} for s in approved]
    return {"pending": out_pending, "approved": out_approved}


@api_router.post("/admin/ksi/suggestions/{key}/approve")
async def ksi_suggestion_approve(key: str, staff: dict = Depends(require_staff)):
    res = await run_in_threadpool(ksi.approve_suggestion, sync_db(), key, staff["username"])
    return {"ok": True, **res}


@api_router.post("/admin/ksi/suggestions/{key}/reject")
async def ksi_suggestion_reject(key: str, staff: dict = Depends(require_staff)):
    res = await run_in_threadpool(ksi.reject_suggestion, sync_db(), key, staff["username"])
    return {"ok": True, **res}







@api_router.post("/media/{media_id}/describe")
async def ai_describe_media(media_id: str, user: dict = Depends(get_current_user)):
    """Generate a rich AI description for a media post (owner or staff)."""
    try:
        m = await db.media.find_one({"_id": ObjectId(media_id)})
    except Exception:
        m = None
    if not m or m.get("is_deleted"):
        raise HTTPException(status_code=404, detail="Media not found")
    if m.get("author_id") != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    ext = m["storage_path"].rsplit(".", 1)[-1].lower()
    def _grab():
        if m.get("media_type") == "video":
            return _video_frames(m["storage_path"], ext, 2)
        img = _pil_for_media(m["storage_path"], "image", ext)
        return [img] if img is not None else []
    frames = await run_in_threadpool(_grab)
    hint = ", ".join((m.get("tags") or [])[:8])
    desc = await gemini_features.generate_description(frames, hint)
    if not desc:
        raise HTTPException(status_code=502, detail="Couldn't generate a description for this one — try again.")
    await db.media.update_one({"_id": ObjectId(media_id)},
                              {"$set": {"description": desc, "ai_description": desc}})
    return {"ok": True, "description": desc}

async def _foryou_rank(cu, base_query, skip, limit):
    """Personalized ranking from the user's liked tags/categories."""
    likes = await db.likes.find({"user_id": str(cu["_id"])}).limit(300).to_list(300)
    liked_ids = [l["media_id"] for l in likes]
    if not liked_ids:
        return None
    oids = []
    for i in liked_ids:
        try:
            oids.append(ObjectId(i))
        except Exception:
            pass
    liked_media = await db.media.find({"_id": {"$in": oids}}).to_list(300)
    tag_weights = {}
    cat_weights = {}
    for m in liked_media:
        for t in (m.get("tags", []) or []):
            tag_weights[t.lower()] = tag_weights.get(t.lower(), 0) + 1
        c = m.get("category")
        if c:
            cat_weights[c] = cat_weights.get(c, 0) + 1
    if not tag_weights and not cat_weights:
        return None
    liked_set = {str(o) for o in oids}
    pool = await _candidate_pool(base_query)
    scored = []
    for m in pool:
        if str(m["_id"]) in liked_set:
            continue  # don't re-surface already-liked items at the top
        score = 0.0
        for t in (m.get("tags", []) or []):
            score += tag_weights.get(t.lower(), 0)
        score += 2.0 * cat_weights.get(m.get("category"), 0)
        score += 0.05 if m.get("featured") else 0.0
        scored.append((score, m))
    scored.sort(key=lambda x: (x[0], x[1].get("created_at", "")), reverse=True)
    ranked = [m for _, m in scored]
    return ranked[skip: skip + limit]

def _diversify(items, limit):
    """Greedy reorder so the same author doesn't appear back-to-back."""
    pending = list(items)
    out = []
    last_author = None
    while pending and len(out) < limit:
        idx = next((i for i, m in enumerate(pending) if m.get("author_id") != last_author), 0)
        pick = pending.pop(idx)
        out.append(pick)
        last_author = pick.get("author_id")
    return out

async def _feed_rank(cu, exclude_ids, limit, extra_query):
    """TikTok-style For-You ranking: trending + recency + taste + variety.
    Logged-out (or no likes) => trending-first feed."""
    import math
    import random
    query = {"is_deleted": {"$ne": True}, "hidden": {"$ne": True}, "is_private": {"$ne": True}}
    query.update(extra_query)
    if exclude_ids:
        oids = []
        for i in exclude_ids:
            try:
                oids.append(ObjectId(i))
            except Exception:
                pass
        if oids:
            query["_id"] = {"$nin": oids}
    pool = await _candidate_pool(query, cap=1500)
    if not pool:
        return []
    # taste profile from the user's likes
    tag_weights, cat_weights = {}, {}
    watched = {}  # media_id -> max dwell_ms (recent watch history)
    if cu:
        likes = await db.likes.find({"user_id": str(cu["_id"])}).limit(300).to_list(300)
        lids = []
        for l in likes:
            try:
                lids.append(ObjectId(l["media_id"]))
            except Exception:
                pass
        if lids:
            liked_media = await db.media.find({"_id": {"$in": lids}}).to_list(300)
            for m in liked_media:
                for t in (m.get("tags") or []):
                    tag_weights[t.lower()] = tag_weights.get(t.lower(), 0) + 2.0
                c = m.get("category")
                if c:
                    cat_weights[c] = cat_weights.get(c, 0) + 3.0
        # watch signals: engaged watches boost taste, skips dampen it
        events = await db.watch_events.find({"viewer_id": str(cu["_id"])}).sort("updated_at", -1).limit(400).to_list(400)
        for ev in events:
            watched[ev["media_id"]] = max(watched.get(ev["media_id"], 0), ev.get("dwell_ms", 0) or 0)
            dwell = ev.get("dwell_ms", 0) or 0
            evt_tags = ev.get("tags") or []
            evt_cat = ev.get("category")
            if dwell >= 4000:
                for t in evt_tags:
                    tag_weights[t.lower()] = tag_weights.get(t.lower(), 0) + 1.0
                if evt_cat:
                    cat_weights[evt_cat] = cat_weights.get(evt_cat, 0) + 1.5
            elif dwell and dwell < 1500:
                for t in evt_tags:
                    tag_weights[t.lower()] = tag_weights.get(t.lower(), 0) - 0.6
    now = datetime.now(timezone.utc)
    scored = []
    for m in pool:
        views = m.get("views", 0) or 0
        likes_c = m.get("likes_count", 0) or 0
        comments = m.get("comments_count", 0) or 0
        trending = math.log1p(views) + 1.6 * math.log1p(likes_c) + 1.2 * math.log1p(comments)
        # recency: strong, decays over ~2 weeks so fresh uploads surface prominently
        rec = 0.0
        try:
            created = datetime.fromisoformat(m.get("created_at"))
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            age_days = max(0.0, (now - created).total_seconds() / 86400.0)
            rec = 5.0 * math.exp(-age_days / 14.0)
        except Exception:
            pass
        # taste: interest match from likes + engaged watches (capped so it blends, not dominates)
        taste = 0.0
        for t in (m.get("tags") or []):
            taste += tag_weights.get(t.lower(), 0)
        taste += 2.0 * cat_weights.get(m.get("category"), 0)
        taste = max(-4.0, min(taste, 12.0))
        featured = 0.6 if m.get("featured") else 0.0
        # already-seen penalty (refreshes feed across sessions; suppresses skipped content hard)
        seen_penalty = 0.0
        dwell_seen = watched.get(str(m["_id"]))
        if dwell_seen is not None:
            seen_penalty = 6.0 if dwell_seen < 1500 else 2.5
        # Combined ranking: recency + interests lead, trending supports.
        score = 2.2 * rec + 1.6 * taste + 1.0 * trending + featured - seen_penalty
        scored.append((score, m))

    # Weighted random sampling (Efraimidis-Spirakis) so the feed reshuffles every
    # visit while staying biased toward high-scoring (recent + on-taste) content.
    T = 3.0
    keyed = []
    for s, m in scored:
        w = math.exp(min(s, 60.0) / T)
        u = random.random() or 1e-12
        keyed.append((u ** (1.0 / w), m))
    keyed.sort(key=lambda x: x[0], reverse=True)
    head = [m for _, m in keyed[: max(limit * 5, 20)]]
    return _diversify(head, limit)

@api_router.get("/feed")
async def get_feed(request: Request, exclude: str = "", limit: int = 8,
                   media_type: Optional[str] = None, tag: Optional[str] = None,
                   following: bool = False):
    cu = await optional_user(request)
    extra = {}
    if media_type in ("image", "video"):
        extra["media_type"] = media_type
    if tag:
        extra["tags"] = tag.lower()
    if following:
        if not cu:
            return []
        follows = await db.follows.find({"follower_id": str(cu["_id"])}).to_list(5000)
        fids = [f["following_id"] for f in follows]
        if not fids:
            return []
        extra["author_id"] = {"$in": fids}
    exclude_ids = [x for x in exclude.split(",") if x.strip()]
    ranked = await _feed_rank(cu, exclude_ids, min(max(limit, 1), 20), extra)
    return await _attach_liked(ranked, cu)


def _public_discovery_media():
    return {field: {"$ne": True} for field in ("is_deleted", "hidden", "is_private")}


@api_router.get("/search/suggest")
async def search_suggest(q: str = "", limit: int = 8):
    q = q.strip().lower()[:80]
    if len(q) < 1:
        return {"tags": [], "titles": []}
    limit = max(1, min(limit, 25))
    pattern = re.escape(q)
    tag_rows = await db.media.aggregate([
        {"$match": {**_public_discovery_media(), "tags": {"$regex": f"^{pattern}", "$options": "i"}}},
        {"$unwind": "$tags"},
        {"$match": {"tags": {"$regex": f"^{pattern}", "$options": "i"}}},
        {"$group": {"_id": "$tags", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
        {"$limit": limit},
    ]).to_list(limit)
    title_rows = await db.media.find(
        {**_public_discovery_media(), "title": {"$regex": pattern, "$options": "i"}},
        {"title": 1},
    ).limit(limit).to_list(limit)
    return {
        "tags": [{"tag": r["_id"], "count": r["count"]} for r in tag_rows],
        "titles": list(dict.fromkeys([r["title"] for r in title_rows]))[:limit],
    }

@api_router.get("/tags/popular")
async def popular_tags(limit: int = 30):
    limit = max(1, min(limit, 50))
    pipeline = [
        {"$match": _public_discovery_media()},
        {"$unwind": "$tags"},
        {"$group": {"_id": "$tags", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
        {"$limit": limit},
    ]
    rows = await db.media.aggregate(pipeline).to_list(limit)
    return [{"tag": r["_id"], "count": r["count"]} for r in rows]

@api_router.get("/media/{media_id}")
async def get_media(media_id: str, request: Request):
    try:
        m = await db.media.find_one({"_id": ObjectId(media_id), "is_deleted": {"$ne": True}})
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    cu = await optional_user(request)
    # Private drafts are only visible to their owner or staff.
    if m.get("is_private"):
        is_owner = cu and str(cu["_id"]) == m.get("author_id")
        is_staff = cu and cu.get("role") in ("admin", "moderator")
        if not (is_owner or is_staff):
            raise HTTPException(status_code=404, detail="Not found")
    import asyncio
    if cu:
        uid = str(cu["_id"])
        author, liked_doc, saved_doc, reblog_doc = await asyncio.gather(
            db.users.find_one({"_id": ObjectId(m["author_id"])}),
            db.likes.find_one({"user_id": uid, "media_id": media_id}),
            db.saved.find_one({"user_id": uid, "media_id": media_id}),
            db.reblogs.find_one({"user_id": uid, "media_id": media_id}),
        )
    else:
        author = await db.users.find_one({"_id": ObjectId(m["author_id"])})
        liked_doc = saved_doc = reblog_doc = None
    await db.media.update_one({"_id": m["_id"]}, {"$inc": {"views": 1}})
    liked = bool(liked_doc)
    saved = bool(saved_doc)
    s = serialize_media(m, author=author, liked=liked, saved=saved)
    s["reblogged"] = bool(reblog_doc)
    s["views"] = m.get("views", 0) + 1
    s["url"] = full_media_url(m)
    if author:
        s["author_display_name"] = author.get("display_name")
        s["author_verified"] = is_verified(author)
    return s

@api_router.put("/media/{media_id}")
async def edit_media(media_id: str, req: MediaEditReq, user: dict = Depends(get_current_user)):
    try:
        m = await db.media.find_one({"_id": ObjectId(media_id)})
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    if m["author_id"] != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    updates = {}
    if req.title is not None and req.title.strip():
        updates["title"] = req.title.strip()
    if req.description is not None:
        updates["description"] = req.description.strip()
    if req.tags is not None:
        updates["tags"] = [t.strip().lower() for t in req.tags.split(",") if t.strip()]
    if updates:
        await db.media.update_one({"_id": m["_id"]}, {"$set": updates})
    fresh = await db.media.find_one({"_id": m["_id"]})
    await _sync_post_people(fresh, user)
    s = serialize_media(fresh)
    s["url"] = full_media_url(fresh)
    return s

MENTION_RX = re.compile(r"@([a-zA-Z0-9_]{3,24})")

async def _sync_post_people(m: dict, actor: dict, usernames: Optional[List[str]] = None) -> dict:
    """Optionally replace a post's tagged people, then notify anyone newly tagged or @mentioned in its caption."""
    author_id = m.get("author_id")
    if usernames is not None:
        wanted = list(dict.fromkeys(u.strip().lstrip("@").lower() for u in usernames if u and u.strip()))[:20]
        users = await db.users.find({"username": {"$in": wanted}, "banned": {"$ne": True}}, {"username": 1}).to_list(len(wanted) or 1)
        order = {u: i for i, u in enumerate(wanted)}
        tagged = sorted([{"id": str(u["_id"]), "username": u["username"]} for u in users if str(u["_id"]) != author_id],
                        key=lambda t: order.get(t["username"], 0))
        await db.media.update_one({"_id": m["_id"]}, {"$set": {"tagged_users": tagged}})
        m["tagged_users"] = tagged
    if m.get("is_private"):
        return m
    notified = set(m.get("people_notified") or [])
    new_ids = []
    for t in m.get("tagged_users") or []:
        if t["id"] not in notified and t["id"] != author_id:
            await create_notification(t["id"], "tag", actor, media_id=str(m["_id"]), text="tagged you in a post")
            notified.add(t["id"]); new_ids.append(t["id"])
    names = {n.lower() for n in MENTION_RX.findall(f"{m.get('title', '')} {m.get('description', '')}")}
    if names:
        for mu in await db.users.find({"username": {"$in": list(names)}}, {"_id": 1}).to_list(len(names)):
            uid = str(mu["_id"])
            if uid not in notified and uid != author_id:
                await create_notification(uid, "mention", actor, media_id=str(m["_id"]), text="mentioned you in a post")
                notified.add(uid); new_ids.append(uid)
    if new_ids:
        await db.media.update_one({"_id": m["_id"]}, {"$set": {"people_notified": list(notified)}})
    return m

class PeopleReq(BaseModel):
    usernames: List[str] = Field(default_factory=list)

@api_router.get("/presence")
async def presence(u: str = ""):
    names = [n for n in u.split(",") if n][:100]
    if not names:
        return {}
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()
    out = {}
    async for x in db.users.find({"username": {"$in": names}}, {"username": 1, "last_active": 1, "show_activity": 1}):
        if x.get("show_activity", True) is False:
            out[x["username"]] = None
        else:
            out[x["username"]] = {"online": (x.get("last_active") or "") > cutoff, "last_active": x.get("last_active")}
    return out


class ToggleReq(BaseModel):
    value: bool


@api_router.put("/me/activity-status")
async def set_activity_status(req: ToggleReq, user: dict = Depends(get_current_user)):
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"show_activity": req.value}})
    return {"ok": True, "show_activity": req.value}


@api_router.put("/media/{media_id}/downloads")
async def set_media_downloads(media_id: str, req: ToggleReq, user: dict = Depends(get_current_user)):
    m = await db.media.find_one({"_id": ObjectId(media_id)}) if ObjectId.is_valid(media_id) else None
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    if m["author_id"] != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    await db.media.update_one({"_id": m["_id"]}, {"$set": {"allow_download": req.value}})
    return {"ok": True, "allow_download": req.value}


@api_router.get("/media/{media_id}/download")
async def download_media(media_id: str, asset: int = 0, user: dict = Depends(get_current_user)):
    m = await db.media.find_one({"_id": ObjectId(media_id), "is_deleted": {"$ne": True}}) if ObjectId.is_valid(media_id) else None
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    owner = m["author_id"] == str(user["_id"]) or user.get("role") in ("admin", "moderator")
    if (m.get("is_private") or m.get("hidden")) and not owner:
        raise HTTPException(status_code=404, detail="Not found")
    if m.get("allow_download", True) is False and not owner:
        raise HTTPException(status_code=403, detail="The creator has turned off downloads for this post")
    assets = m.get("assets") or []
    key = assets[asset]["storage_path"] if 0 <= asset < len(assets) else m["storage_path"]
    ext = os.path.splitext(key)[1] or ""
    base = re.sub(r"[^A-Za-z0-9 _-]+", "", m.get("title") or "kinkvault").strip()[:60] or "kinkvault"
    fname = f"{base}{'-' + str(asset + 1) if len(assets) > 1 else ''}{ext}"
    url = init_storage().generate_presigned_url("get_object", Params={
        "Bucket": os.environ["R2_BUCKET_NAME"], "Key": key,
        "ResponseContentDisposition": f'attachment; filename="{fname}"'}, ExpiresIn=600)
    return {"url": url, "filename": fname}


@api_router.put("/media/{media_id}/people")
async def set_media_people(media_id: str, req: PeopleReq, user: dict = Depends(get_current_user)):
    if not ObjectId.is_valid(media_id):
        raise HTTPException(status_code=404, detail="Not found")
    m = await db.media.find_one({"_id": ObjectId(media_id), "is_deleted": {"$ne": True}})
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    if m["author_id"] != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    m = await _sync_post_people(m, user, req.usernames)
    return {"tagged_users": m.get("tagged_users", [])}

@api_router.delete("/media/{media_id}/people/me")
async def remove_me_from_media(media_id: str, user: dict = Depends(get_current_user)):
    if not ObjectId.is_valid(media_id):
        raise HTTPException(status_code=404, detail="Not found")
    res = await db.media.find_one_and_update(
        {"_id": ObjectId(media_id), "is_deleted": {"$ne": True}}, {"$pull": {"tagged_users": {"id": str(user["_id"])}}}, return_document=True)
    if not res:
        raise HTTPException(status_code=404, detail="Not found")
    return {"tagged_users": res.get("tagged_users", [])}

class VisibilityReq(BaseModel):
    is_private: bool

@api_router.post("/media/{media_id}/visibility")
async def set_media_visibility(media_id: str, req: VisibilityReq, user: dict = Depends(get_current_user)):
    """Publish a draft (is_private=false) or turn a post back into a private draft.
    Owner or staff only."""
    try:
        m = await db.media.find_one({"_id": ObjectId(media_id)})
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    if m["author_id"] != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    await db.media.update_one({"_id": m["_id"]}, {"$set": {"is_private": bool(req.is_private)}, "$unset": {"publish_at": ""}})
    if not req.is_private:
        m["is_private"] = False
        await _sync_post_people(m, user)
    return {"ok": True, "is_private": bool(req.is_private)}

class CoverReq(BaseModel):
    index: int

@api_router.post("/media/{media_id}/cover")
async def set_media_cover(media_id: str, req: CoverReq, user: dict = Depends(get_current_user)):
    """Choose which asset in a photo set is the album cover. Owner or staff only.
    Points the doc's cover fields (used for feed cards/thumbnails) at the chosen asset."""
    try:
        m = await db.media.find_one({"_id": ObjectId(media_id)})
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    if m["author_id"] != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    assets = m.get("assets") or []
    if not m.get("is_set") or len(assets) < 2:
        raise HTTPException(status_code=400, detail="This post is not a photo set")
    if req.index < 0 or req.index >= len(assets):
        raise HTTPException(status_code=400, detail="Invalid cover index")
    a = assets[req.index]
    await db.media.update_one({"_id": m["_id"]}, {"$set": {
        "storage_path": a["storage_path"],
        "content_type": a.get("content_type"),
        "media_type": a.get("media_type", "image"),
        "thumb_path": a.get("thumb_path"),
        "cover_index": req.index,
    }})
    return {"ok": True, "cover_index": req.index}

@api_router.delete("/media/{media_id}")
async def delete_media(media_id: str, user: dict = Depends(get_current_user)):
    m = await db.media.find_one({"_id": ObjectId(media_id)})
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    if m["author_id"] != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    await db.media.update_one({"_id": m["_id"]}, {"$set": {"is_deleted": True}})
    await db.notifications.delete_many({"media_id": media_id, "type": {"$in": ["tag", "mention"]}})
    if m.get("storage_path"):
        await run_in_threadpool(delete_object, m["storage_path"])
    return {"ok": True}

class BulkIdsReq(BaseModel):
    ids: List[str]

@api_router.post("/admin/delete-media")
async def admin_bulk_delete(req: BulkIdsReq, staff: dict = Depends(require_staff)):
    """Soft-delete many media items at once (used by the skipped-list cleanup)."""
    oids = []
    for i in (req.ids or []):
        try:
            oids.append(ObjectId(i))
        except Exception:
            pass
    if not oids:
        return {"ok": True, "deleted": 0}
    docs = await db.media.find({"_id": {"$in": oids}}, {"storage_path": 1}).to_list(len(oids))
    res = await db.media.update_many({"_id": {"$in": oids}}, {"$set": {"is_deleted": True}})
    for d in docs:
        if d.get("storage_path"):
            await run_in_threadpool(delete_object, d["storage_path"])
    return {"ok": True, "deleted": res.modified_count}

@api_router.post("/media/{media_id}/ai-data-config")
async def ai_data_config_media(media_id: str, user: dict = Depends(get_current_user)):
    """AI Data Config for a single item: regenerate the thumbnail and re-run AI
    names/tags/category/description in the background. Owner or staff only."""
    try:
        m = await db.media.find_one({"_id": ObjectId(media_id)})
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    if not m or m.get("is_deleted"):
        raise HTTPException(status_code=404, detail="Not found")
    if m["author_id"] != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    if not own_gemini.enabled():
        raise HTTPException(status_code=400, detail="GEMINI_API_KEY is not set")
    sp = m["storage_path"]
    ext = sp.rsplit(".", 1)[-1].lower()
    mt = m.get("media_type", "image")
    aid = m.get("author_id")

    def _run():
        try:
            generate_and_store_thumb(media_id, aid, mt, sp, ext)
        except Exception as e:
            logger.warning(f"data-config thumb failed {media_id}: {e}")
        try:
            analyze_media_ai(media_id, sp, mt, ext)
        except Exception as e:
            logger.warning(f"data-config AI failed {media_id}: {e}")
    threading.Thread(target=_run, daemon=True).start()
    return {"ok": True}

@api_router.post("/media/{media_id}/reanalyze")
async def reanalyze_media(media_id: str, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)):
    """Re-run AI auto-tagging on a single media item. Owner or staff only."""
    try:
        m = await db.media.find_one({"_id": ObjectId(media_id)})
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    if m["author_id"] != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    ext = m["storage_path"].rsplit(".", 1)[-1].lower()
    background_tasks.add_task(analyze_media_ai, media_id, m["storage_path"],
                              m.get("media_type", "image"), ext)
    return {"ok": True}


@api_router.post("/media/{media_id}/like")
async def toggle_like(media_id: str, user: dict = Depends(get_current_user)):
    existing = await db.likes.find_one({"user_id": str(user["_id"]), "media_id": media_id})
    if existing:
        await db.likes.delete_one({"_id": existing["_id"]})
        await db.media.update_one({"_id": ObjectId(media_id)}, {"$inc": {"likes_count": -1}})
        liked = False
    else:
        await db.likes.insert_one({"user_id": str(user["_id"]), "media_id": media_id,
                                   "created_at": datetime.now(timezone.utc).isoformat()})
        await db.media.update_one({"_id": ObjectId(media_id)}, {"$inc": {"likes_count": 1}})
        liked = True
    m = await db.media.find_one({"_id": ObjectId(media_id)})
    if liked and m:
        await create_notification(m.get("author_id"), "like", user, media_id=media_id, text="liked your post")
    return {"liked": liked, "likes_count": m.get("likes_count", 0)}


@api_router.post("/media/{media_id}/save")
async def toggle_save(media_id: str, user: dict = Depends(get_current_user)):
    """Bookmark a post into the user's private 'Saved for later' collection."""
    try:
        m = await db.media.find_one({"_id": ObjectId(media_id), "is_deleted": {"$ne": True}})
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    existing = await db.saved.find_one({"user_id": str(user["_id"]), "media_id": media_id})
    if existing:
        await db.saved.delete_one({"_id": existing["_id"]})
        saved = False
    else:
        await db.saved.insert_one({"user_id": str(user["_id"]), "media_id": media_id,
                                   "created_at": datetime.now(timezone.utc).isoformat()})
        saved = True
    return {"saved": saved}


@api_router.get("/saved")
async def list_saved(user: dict = Depends(get_current_user), limit: int = 100, skip: int = 0):
    """The current user's private saved collection, newest-saved first."""
    rows = await db.saved.find({"user_id": str(user["_id"])}).sort("created_at", -1).skip(skip).limit(min(limit, 200)).to_list(min(limit, 200))
    order = {}
    oids = []
    for idx, r in enumerate(rows):
        order[r["media_id"]] = idx
        try:
            oids.append(ObjectId(r["media_id"]))
        except Exception:
            pass
    if not oids:
        return []
    docs = await db.media.find({"_id": {"$in": oids}, "is_deleted": {"$ne": True}}).to_list(len(oids))
    docs.sort(key=lambda d: order.get(str(d["_id"]), 9999))
    out = await _attach_liked(docs, user)
    for s in out:
        s["saved"] = True
    return out

class ViewReq(BaseModel):
    dwell_ms: int = 0

@api_router.post("/media/{media_id}/view")
async def track_view(media_id: str, req: ViewReq, request: Request):
    """Record a watch: increments views once per viewer and stores a watch
    signal (dwell time) used by the For-You algorithm to personalize/skip."""
    try:
        oid = ObjectId(media_id)
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    m = await db.media.find_one({"_id": oid})
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    cu = await optional_user(request)
    dwell = max(0, int(req.dwell_ms or 0))
    if cu:
        viewer_id = str(cu["_id"])
        existing = await db.watch_events.find_one({"viewer_id": viewer_id, "media_id": media_id})
        now_iso = datetime.now(timezone.utc).isoformat()
        if existing:
            await db.watch_events.update_one(
                {"_id": existing["_id"]},
                {"$max": {"dwell_ms": dwell}, "$set": {"updated_at": now_iso}})
        else:
            await db.watch_events.insert_one({
                "viewer_id": viewer_id, "media_id": media_id, "dwell_ms": dwell,
                "tags": m.get("tags", []), "category": m.get("category"),
                "created_at": now_iso, "updated_at": now_iso,
            })
            await db.media.update_one({"_id": oid}, {"$inc": {"views": 1}})
    else:
        await db.media.update_one({"_id": oid}, {"$inc": {"views": 1}})
    return {"ok": True}


@api_router.get("/media/{media_id}/comments")
async def get_comments(media_id: str, request: Request):
    cu = await optional_user(request)
    uid = str(cu["_id"]) if cu else None
    blocked = await _blocked_pair_ids(uid) if uid else set()
    rows = await db.comments.find({"media_id": media_id}).sort([("created_at", -1)]).to_list(1000)
    rows = [r for r in rows if r.get("user_id") not in blocked]
    out = [{
        "id": str(r["_id"]),
        "text": r["text"],
        "user_id": r["user_id"],
        "author_id": r["user_id"],
        "username": r.get("username"),
        "avatar_url": r.get("avatar_url"),
        "parent_id": r.get("parent_id"),
        "likes_count": len(r.get("likes", [])),
        "liked": bool(uid and uid in r.get("likes", [])),
        "created_at": r.get("created_at"),
    } for r in rows]
    await _fill_authors(out)
    for o in out:
        o["username"] = o.pop("author_username", None) or o["username"]
        o["avatar_url"] = o.pop("author_avatar", o["avatar_url"])
        o["display_name"] = o.pop("author_display_name", None) or o["username"]
        o["verified"] = o.pop("author_verified", False)
        o["donor_tier"] = o.pop("author_donor_tier", None)
    return out

@api_router.post("/media/{media_id}/comments")
async def add_comment(media_id: str, req: CommentReq, user: dict = Depends(get_current_user)):
    media = await db.media.find_one({"_id": ObjectId(media_id)})
    if not media:
        raise HTTPException(status_code=404, detail="Not found")
    if media.get("comments_locked") and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Comments are locked on this post")
    parent_id = None
    if req.parent_id:
        parent = await db.comments.find_one({"_id": ObjectId(req.parent_id), "media_id": media_id})
        if not parent:
            raise HTTPException(status_code=404, detail="Parent comment not found")
        # only one level of nesting: a reply to a reply attaches to the top-level thread
        parent_id = parent.get("parent_id") or req.parent_id
    doc = {
        "media_id": media_id,
        "user_id": str(user["_id"]),
        "username": user["username"],
        "avatar_url": user.get("avatar_url"),
        "text": req.text.strip(),
        "parent_id": parent_id,
        "likes": [],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    res = await db.comments.insert_one(doc)
    await db.media.update_one({"_id": ObjectId(media_id)}, {"$inc": {"comments_count": 1}})
    await create_notification(media.get("author_id"), "comment", user, media_id=media_id, text="commented on your post")
    if req.parent_id:
        await create_notification(parent["user_id"], "reply", user, media_id=media_id,
                                  comment_id=str(res.inserted_id), text="replied to your comment")
    # @mentions — notify tagged users (skip self, author and parent author already notified)
    notified = {str(user["_id"]), media.get("author_id")}
    if req.parent_id:
        notified.add(parent["user_id"])
    names = list({u.lower() for u in MENTION_RX.findall(req.text)})
    for mu in (await db.users.find({"username": {"$in": names}}, {"_id": 1}).to_list(len(names)) if names else []):
        if str(mu["_id"]) not in notified:
            notified.add(str(mu["_id"]))
            await create_notification(str(mu["_id"]), "mention", user, media_id=media_id,
                                      comment_id=str(res.inserted_id), text="mentioned you in a comment")
    return {"id": str(res.inserted_id), "text": doc["text"], "user_id": doc["user_id"],
            "username": doc["username"], "avatar_url": doc["avatar_url"],
            "display_name": user.get("display_name") or user["username"], "verified": is_verified(user), "donor_tier": donor_tier_of(user),
            "parent_id": parent_id, "likes_count": 0, "liked": False, "created_at": doc["created_at"]}

@api_router.post("/comments/{comment_id}/like")
async def like_comment(comment_id: str, user: dict = Depends(get_current_user)):
    c = await db.comments.find_one({"_id": ObjectId(comment_id)})
    if not c:
        raise HTTPException(status_code=404, detail="Not found")
    uid = str(user["_id"])
    likes = c.get("likes", [])
    if uid in likes:
        await db.comments.update_one({"_id": c["_id"]}, {"$pull": {"likes": uid}})
        liked = False
        count = len(likes) - 1
    else:
        await db.comments.update_one({"_id": c["_id"]}, {"$addToSet": {"likes": uid}})
        liked = True
        count = len(likes) + 1
        await create_notification(c["user_id"], "comment_like", user,
                                  media_id=c.get("media_id"), comment_id=comment_id, text="liked your comment")
    return {"liked": liked, "likes_count": max(0, count)}

@api_router.delete("/comments/{comment_id}")
async def delete_comment(comment_id: str, user: dict = Depends(get_current_user)):
    c = await db.comments.find_one({"_id": ObjectId(comment_id)})
    if not c:
        raise HTTPException(status_code=404, detail="Not found")
    if c["user_id"] != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    await db.comments.delete_one({"_id": c["_id"]})
    await db.media.update_one({"_id": ObjectId(c["media_id"])}, {"$inc": {"comments_count": -1}})
    return {"ok": True}

# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------
async def create_notification(recipient_id, ntype: str, actor: dict, media_id=None, comment_id=None, text=""):
    """Create a notification for `recipient_id` about an action by `actor`.
    No-op when the actor would be notifying themselves."""
    if not recipient_id or recipient_id == str(actor["_id"]):
        return
    await db.notifications.insert_one({
        "user_id": recipient_id,
        "type": ntype,
        "actor_id": str(actor["_id"]),
        "actor_username": actor.get("username"),
        "actor_avatar": actor.get("avatar_url"),
        "media_id": media_id,
        "comment_id": comment_id,
        "text": text,
        "read": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    asyncio.create_task(push.push_to_users(db, [recipient_id], push.payload_for(ntype, actor.get("username") or "someone", text, media_id)))


async def notify_new_post(doc: dict):
    """Tell followers (in-app + push) that someone they follow posted something public."""
    if doc.get("is_private") or doc.get("hidden"):
        return
    author = await db.users.find_one({"_id": ObjectId(doc["author_id"])}) if ObjectId.is_valid(doc.get("author_id", "")) else None
    if not author:
        return
    fids = [f["follower_id"] async for f in db.follows.find({"following_id": doc["author_id"]}, {"follower_id": 1}).limit(5000)]
    if not fids:
        return
    now = datetime.now(timezone.utc).isoformat()
    await db.notifications.insert_many([{"user_id": f, "type": "new_post", "actor_id": doc["author_id"], "actor_username": author.get("username"),
                                         "actor_avatar": author.get("avatar_url"), "media_id": str(doc["_id"]), "comment_id": None,
                                         "text": "shared a new post", "read": False, "created_at": now} for f in fids])
    await push.push_to_users(db, fids, push.payload_for("new_post", author.get("username"), "shared a new post", str(doc["_id"])))


class PushSubReq(BaseModel):
    endpoint: str
    keys: dict


@api_router.get("/push/public-key")
async def push_public_key():
    return {"key": os.environ["VAPID_PUBLIC_KEY"]}


@api_router.put("/push/subscriptions")
async def push_subscribe(req: PushSubReq, user: dict = Depends(get_current_user)):
    if not req.endpoint.startswith("https://") or not req.keys.get("p256dh") or not req.keys.get("auth"):
        raise HTTPException(status_code=400, detail="Invalid subscription")
    await db.push_subscriptions.update_one({"endpoint": req.endpoint}, {"$set": {
        "user_id": str(user["_id"]), "endpoint": req.endpoint,
        "keys": {"p256dh": req.keys["p256dh"][:256], "auth": req.keys["auth"][:256]},
        "updated_at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
    return {"ok": True}


@api_router.post("/push/unsubscribe")
async def push_unsubscribe(req: PushSubReq, user: dict = Depends(get_current_user)):
    await db.push_subscriptions.delete_one({"endpoint": req.endpoint, "user_id": str(user["_id"])})
    return {"ok": True}


@api_router.post("/push/test")
async def push_test(user: dict = Depends(get_current_user)):
    n = await db.push_subscriptions.count_documents({"user_id": str(user["_id"])})
    await push.push_to_users(db, [str(user["_id"])], {"title": "KinkVault", "body": "Notifications are working", "url": "/", "tag": "test"})
    return {"devices": n}

def _serialize_notification(r: dict) -> dict:
    return {
        "id": str(r["_id"]), "type": r.get("type"), "actor_id": r.get("actor_id"),
        "actor_username": r.get("actor_username"), "actor_avatar": r.get("actor_avatar"),
        "media_id": r.get("media_id"), "comment_id": r.get("comment_id"),
        "text": r.get("text", ""), "read": r.get("read", False), "created_at": r.get("created_at"),
    }

@api_router.get("/notifications")
async def list_notifications(user: dict = Depends(get_current_user), limit: int = 40):
    rows = await db.notifications.find({"user_id": str(user["_id"])}).sort([("created_at", -1)]).limit(limit).to_list(limit)
    return [_serialize_notification(r) for r in rows]

@api_router.get("/notifications/unread-count")
async def notifications_unread_count(user: dict = Depends(get_current_user)):
    return {"count": await db.notifications.count_documents({"user_id": str(user["_id"]), "read": False})}

@api_router.post("/notifications/read-all")
async def notifications_read_all(user: dict = Depends(get_current_user)):
    await db.notifications.update_many({"user_id": str(user["_id"]), "read": False}, {"$set": {"read": True}})
    return {"ok": True}

@api_router.post("/notifications/{nid}/read")
async def notifications_read_one(nid: str, user: dict = Depends(get_current_user)):
    await db.notifications.update_one({"_id": ObjectId(nid), "user_id": str(user["_id"])}, {"$set": {"read": True}})
    return {"ok": True}

# ---------------------------------------------------------------------------
# Related media ("More like this")
# ---------------------------------------------------------------------------
def _keywords(m: dict) -> set:
    blob = f"{m.get('title','')} {m.get('description','')} {m.get('ai_caption','')}"
    return set(re.findall(r"[a-z]{4,}", blob.lower()))

@api_router.get("/media/{media_id}/related")
async def related_media(media_id: str, request: Request, limit: int = 12):
    try:
        src = await db.media.find_one({"_id": ObjectId(media_id)})
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    if not src:
        raise HTTPException(status_code=404, detail="Not found")
    from collections import Counter
    tags = src.get("tags", []) or []
    cat = src.get("category")
    src_words = _keywords(src)

    # personalization: build a taste profile from the viewer's likes + engaged watches
    taste_tags, taste_cats = Counter(), Counter()
    cu = await optional_user(request)
    if cu:
        uid = str(cu["_id"])
        liked = await db.likes.find({"user_id": uid}).limit(200).to_list(200)
        watched = await db.watch_events.find({"viewer_id": uid, "dwell_ms": {"$gte": 3000}}).sort("updated_at", -1).limit(200).to_list(200)
        oids = []
        for x in {*(l["media_id"] for l in liked), *(w["media_id"] for w in watched)}:
            try:
                oids.append(ObjectId(x))
            except Exception:
                pass
        if oids:
            for tm in await db.media.find({"_id": {"$in": oids}}, {"tags": 1, "category": 1}).to_list(400):
                for t in (tm.get("tags") or []):
                    taste_tags[t] += 1
                if tm.get("category"):
                    taste_cats[tm["category"]] += 1
    taste_tag_set = {t for t, _ in taste_tags.most_common(40)}
    taste_cat_set = {c for c, _ in taste_cats.most_common(8)}

    base = {"_id": {"$ne": src["_id"]}, "is_deleted": {"$ne": True},
            "is_private": {"$ne": True}, "hidden": {"$ne": True}}
    ors = []
    if tags:
        ors.append({"tags": {"$in": tags}})
    if cat:
        ors.append({"category": cat})
    candidates = await db.media.find({**base, "$or": ors}).limit(150).to_list(150) if ors else []
    # semantic neighbours from the KSI vector index
    sem = {}
    try:
        vec = await run_in_threadpool(ksi.VECTORS.vectors, sync_db(), [media_id])
        if vec:
            sims = await run_in_threadpool(ksi.VECTORS.similarities, sync_db(), vec[0].tolist())
            sims.pop(media_id, None)
            sem = dict(sorted(sims.items(), key=lambda x: -x[1])[:60])
    except Exception as e:
        logger.warning(f"related semantic lookup failed: {e}")
    have = {str(c["_id"]) for c in candidates}
    # shared KSI concepts (weighted by confidence on both sides)
    kstates = {"$in": ["CONFIRMED", "PROBABLE", "POSSIBLE"]}
    src_cc = {cc["concept_key"]: cc.get("confidence", 0) for cc in
              await db.ksi_content_concept.find({"media_id": media_id, "state": kstates}, {"concept_key": 1, "confidence": 1}).to_list(100)}
    concept_score, concept_hits = {}, {}
    if src_cc:
        async for cc in db.ksi_content_concept.find({"concept_key": {"$in": list(src_cc)}, "state": kstates, "media_id": {"$ne": media_id}},
                                                    {"media_id": 1, "concept_key": 1, "confidence": 1}).limit(1500):
            concept_score[cc["media_id"]] = concept_score.get(cc["media_id"], 0) + src_cc[cc["concept_key"]] * cc.get("confidence", 0)
            concept_hits.setdefault(cc["media_id"], {})[cc["concept_key"]] = src_cc[cc["concept_key"]] * cc.get("confidence", 0)
    new_ids = [ObjectId(m) for m in {*sem, *sorted(concept_score, key=concept_score.get, reverse=True)[:60]}
               if m not in have and ObjectId.is_valid(m)]
    if new_ids:
        candidates += await db.media.find({**base, "_id": {"$in": new_ids}}).to_list(len(new_ids))
    if len(candidates) < limit:
        seen = {str(c["_id"]) for c in candidates}
        extra = await db.media.find(base).sort([("likes_count", -1), ("views", -1)]).limit(limit * 4).to_list(limit * 4)
        for e in extra:
            if str(e["_id"]) not in seen:
                candidates.append(e)
                seen.add(str(e["_id"]))
    def score(m):
        s = 0.0
        mtags = set(m.get("tags", []) or [])
        # content similarity to THIS post (primary)
        s += 3 * len(mtags.intersection(tags))
        if cat and m.get("category") == cat:
            s += 2
        s += len(_keywords(m).intersection(src_words))
        # KSI is the primary signal: shared concepts + vector similarity
        s += 6 * min(concept_score.get(str(m["_id"]), 0.0), 3)
        s += 15 * max(0.0, sem.get(str(m["_id"]), 0.0))
        # personalization: match the viewer's taste (secondary)
        s += 1.5 * len(mtags.intersection(taste_tag_set))
        if m.get("category") in taste_cat_set:
            s += 1
        s += min(m.get("likes_count", 0), 20) * 0.1 + min(m.get("views", 0), 100) * 0.01
        return s
    candidates.sort(key=score, reverse=True)
    top = candidates[:limit]
    want = {k for m in top for k in sorted(concept_hits.get(str(m["_id"]), {}), key=concept_hits.get(str(m["_id"]), {}).get, reverse=True)[:3]}
    labels = {c["_id"]: c["label"] for c in await db.ksi_concepts.find({"_id": {"$in": list(want)}}, {"label": 1}).to_list(len(want) or 1)} if want else {}
    out = []
    for m in top:
        s = serialize_media(m)
        s["url"] = full_media_url(m)
        hits = concept_hits.get(str(m["_id"]), {})
        s["why_concepts"] = [{"key": k, "label": labels[k]} for k in sorted(hits, key=hits.get, reverse=True)[:3] if k in labels]
        out.append(s)
    return await _fill_authors(out)


@api_router.get("/recommendations")
async def recommendations(request: Request, limit: int = 10):
    """A personalized 'Recommended for you' row for the home feed.
    Uses the viewer's likes + engaged watches to build a taste profile;
    falls back to popular public media for guests / cold-start."""
    from collections import Counter
    cu = await optional_user(request)
    base = {"is_deleted": {"$ne": True}, "is_private": {"$ne": True}, "hidden": {"$ne": True}}

    taste_tags, taste_cats = Counter(), Counter()
    liked_ids, self_id = set(), None
    saved_ids = set()
    if cu:
        self_id = str(cu["_id"])
        liked = await db.likes.find({"user_id": self_id}).limit(300).to_list(300)
        liked_ids = {l["media_id"] for l in liked}
        sv = await db.saved.find({"user_id": self_id}).limit(500).to_list(500)
        saved_ids = {s["media_id"] for s in sv}
        watched = await db.watch_events.find({"viewer_id": self_id, "dwell_ms": {"$gte": 3000}}).sort("updated_at", -1).limit(200).to_list(200)
        oids = []
        for x in {*liked_ids, *(w["media_id"] for w in watched)}:
            try:
                oids.append(ObjectId(x))
            except Exception:
                pass
        if oids:
            for tm in await db.media.find({"_id": {"$in": oids}}, {"tags": 1, "category": 1}).to_list(500):
                for t in (tm.get("tags") or []):
                    taste_tags[t] += 1
                if tm.get("category"):
                    taste_cats[tm["category"]] += 1

    taste_tag_set = {t for t, _ in taste_tags.most_common(40)}
    taste_cat_set = {c for c, _ in taste_cats.most_common(8)}

    if taste_tag_set or taste_cat_set:
        q = {**base, "$or": [{"tags": {"$in": list(taste_tag_set)}}, {"category": {"$in": list(taste_cat_set)}}]}
        candidates = await db.media.find(q).sort([("likes_count", -1), ("views", -1)]).limit(200).to_list(200)
    else:
        candidates = await db.media.find(base).sort([("likes_count", -1), ("views", -1)]).limit(limit * 3).to_list(limit * 3)

    def score(m):
        s = 0.0
        mtags = set(m.get("tags", []) or [])
        s += 2.0 * len(mtags.intersection(taste_tag_set))
        if m.get("category") in taste_cat_set:
            s += 1.5
        s += min(m.get("likes_count", 0), 30) * 0.05 + min(m.get("views", 0), 200) * 0.005
        return s

    out = []
    seen = set()
    for m in sorted(candidates, key=score, reverse=True):
        mid = str(m["_id"])
        if mid in seen or mid in liked_ids:
            continue
        if self_id and m.get("author_id") == self_id:
            continue
        seen.add(mid)
        s = serialize_media(m, liked=mid in liked_ids, saved=mid in saved_ids)
        s["url"] = full_media_url(m)
        out.append(s)
        if len(out) >= limit:
            break
    return await _fill_authors(out)


@api_router.get("/users/suggested")
async def suggested_users(request: Request, limit: int = 5):
    """'People to follow' — active creators the viewer isn't following yet,
    ranked by follower count then post count."""
    cu = await optional_user(request)
    following, self_id = set(), None
    if cu:
        self_id = str(cu["_id"])
        fol = await db.follows.find({"follower_id": self_id}).to_list(5000)
        following = {f["following_id"] for f in fol}

    # authors that have public media
    author_ids = await db.media.distinct("author_id", {"is_deleted": {"$ne": True}, "is_private": {"$ne": True}, "hidden": {"$ne": True}})
    cand = [a for a in author_ids if a and a != self_id and a not in following]
    out = []
    for aid in cand:
        try:
            u = await db.users.find_one({"_id": ObjectId(aid)})
        except Exception:
            u = None
        if not u or u.get("banned"):
            continue
        followers = await db.follows.count_documents({"following_id": aid})
        posts = await db.media.count_documents({"author_id": aid, "is_deleted": {"$ne": True}, "is_private": {"$ne": True}, "hidden": {"$ne": True}})
        out.append({
            "id": aid,
            "username": u.get("username"),
            "display_name": u.get("display_name") or u.get("username"),
            "avatar_url": u.get("avatar_url"),
            "followers": followers,
            "posts": posts,
        })
    out.sort(key=lambda x: (x["followers"], x["posts"]), reverse=True)
    return out[:limit]

# ---------------------------------------------------------------------------
# Members directory
# ---------------------------------------------------------------------------
@api_router.get("/members")
async def members_directory(request: Request, q: Optional[str] = None, sort: str = "active", skip: int = 0, limit: int = 40):
    cu = await optional_user(request)
    limit, skip = max(1, min(limit, 60)), max(0, skip)
    query = {"banned": {"$ne": True}}
    if q and q.strip():
        rx = {"$regex": re.escape(q.strip()[:40]), "$options": "i"}
        query["$or"] = [{"username": rx}, {"display_name": rx}]
    proj = {"username": 1, "display_name": 1, "avatar_url": 1, "verified": 1, "role": 1, "bio": 1, "cover_url": 1,
            "created_at": 1, "last_active": 1, "show_activity": 1, "donor_tier": 1, "donated_total": 1, "donor_total": 1}
    fcount = _cache_get(("member_fcounts",), 60)
    if fcount is None:
        fcount = _cache_set(("member_fcounts",), {r["_id"]: r["n"] for r in await db.follows.aggregate(
            [{"$group": {"_id": "$following_id", "n": {"$sum": 1}}}]).to_list(100000)})
    if sort == "popular":
        users = await db.users.find(query, proj).to_list(20000)
        users.sort(key=lambda u: fcount.get(str(u["_id"]), 0), reverse=True)
        page = users[skip:skip + limit]
    else:
        key = [("created_at", -1)] if sort == "newest" else [("last_active", -1), ("created_at", -1)]
        page = await db.users.find(query, proj).sort(key).skip(skip).limit(limit).to_list(limit)
    ids = [str(u["_id"]) for u in page]
    posts = {r["_id"]: r["n"] for r in await db.media.aggregate([
        {"$match": {"author_id": {"$in": ids}, "is_deleted": {"$ne": True}, "is_private": {"$ne": True}, "hidden": {"$ne": True}}},
        {"$group": {"_id": "$author_id", "n": {"$sum": 1}}}]).to_list(len(ids) or 1)}
    following = set()
    if cu:
        following = {f["following_id"] for f in await db.follows.find({"follower_id": str(cu["_id"]), "following_id": {"$in": ids}}, {"following_id": 1}).to_list(len(ids) or 1)}
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()
    out = []
    for u in page:
        uid = str(u["_id"])
        vis = u.get("show_activity", True) is not False
        out.append({"id": uid, "username": u["username"], "display_name": u.get("display_name") or u["username"],
                    "avatar_url": u.get("avatar_url"), "cover_url": u.get("cover_url"), "bio": (u.get("bio") or "")[:140],
                    "verified": bool(u.get("verified")) or u.get("role") in ("admin", "moderator"), "donor_tier": donor_tier_of(u),
                    "followers": fcount.get(uid, 0), "posts": posts.get(uid, 0), "is_following": uid in following,
                    "is_me": bool(cu and uid == str(cu["_id"])), "joined": u.get("created_at"),
                    "online": vis and (u.get("last_active") or "") > cutoff})
    return {"items": out, "has_more": len(page) == limit}


# ---------------------------------------------------------------------------
# Profiles & follow
# ---------------------------------------------------------------------------
@api_router.get("/users/{username}")
async def get_profile(username: str, request: Request):
    u = await db.users.find_one({"username": username.lower()})
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    media_count = await db.media.count_documents({"author_id": str(u["_id"]), "is_deleted": {"$ne": True}})
    followers = await db.follows.count_documents({"following_id": str(u["_id"])})
    following = await db.follows.count_documents({"follower_id": str(u["_id"])})
    cu = await optional_user(request)
    is_following = False
    if cu:
        is_following = bool(await db.follows.find_one({"follower_id": str(cu["_id"]), "following_id": str(u["_id"])}))
    p = public_user(u)
    p.update({"media_count": media_count, "followers": followers,
              "following": following, "is_following": is_following})
    return p

@api_router.get("/users/{user_id}/connections")
async def user_connections(user_id: str, kind: str = "followers", limit: int = 200):
    key, other = ("following_id", "follower_id") if kind == "followers" else ("follower_id", "following_id")
    rows = await db.follows.find({key: user_id}, {other: 1}).sort("_id", -1).to_list(min(limit, 500))
    ids = [ObjectId(r[other]) for r in rows if ObjectId.is_valid(r[other])]
    users = {str(u["_id"]): u for u in await db.users.find({"_id": {"$in": ids}, "banned": {"$ne": True}},
             {"username": 1, "display_name": 1, "avatar_url": 1, "verified": 1}).to_list(len(ids) or 1)}
    return [{"id": i, "username": u["username"], "display_name": u.get("display_name") or u["username"],
             "avatar_url": u.get("avatar_url"), "verified": u.get("verified", False)}
            for i in (str(x) for x in ids) if (u := users.get(i))]


@api_router.post("/users/{user_id}/follow")
async def toggle_follow(user_id: str, user: dict = Depends(get_current_user)):
    if user_id == str(user["_id"]):
        raise HTTPException(status_code=400, detail="Cannot follow yourself")
    existing = await db.follows.find_one({"follower_id": str(user["_id"]), "following_id": user_id})
    if existing:
        await db.follows.delete_one({"_id": existing["_id"]})
        following = False
    else:
        await db.follows.insert_one({"follower_id": str(user["_id"]), "following_id": user_id,
                                     "created_at": datetime.now(timezone.utc).isoformat()})
        following = True
        await create_notification(user_id, "follow", user, text="started following you")
    followers = await db.follows.count_documents({"following_id": user_id})
    return {"following": following, "followers": followers}

# ---------------------------------------------------------------------------
# Reblogs · notes · blocks · reports · concept-follows · scheduling · spotlight
# ---------------------------------------------------------------------------
class ReblogReq(BaseModel):
    note: Optional[str] = Field(default="", max_length=500)

class ReportReq(BaseModel):
    target_type: str = Field(pattern="^(media|comment|user)$")
    target_id: str
    reason: str = Field(min_length=3, max_length=600)

class BulkTagReq(BaseModel):
    ids: List[str] = Field(default_factory=list)
    add_tags: Optional[str] = ""
    make_public: bool = False

class ScheduleReq(BaseModel):
    publish_at: str  # ISO datetime; post stays a private draft until then

def _mini_user(u: dict) -> dict:
    return {"id": str(u["_id"]), "username": u.get("username"),
            "display_name": u.get("display_name") or u.get("username"),
            "avatar_url": u.get("avatar_url"), "verified": is_verified(u), "donor_tier": donor_tier_of(u)}

@api_router.post("/media/{media_id}/reblog")
async def toggle_reblog(media_id: str, req: Optional[ReblogReq] = None, user: dict = Depends(get_current_user)):
    if not ObjectId.is_valid(media_id):
        raise HTTPException(status_code=404, detail="Not found")
    m = await db.media.find_one({"_id": ObjectId(media_id), "is_deleted": {"$ne": True}})
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    uid = str(user["_id"])
    existing = await db.reblogs.find_one({"user_id": uid, "media_id": media_id})
    if existing:
        await db.reblogs.delete_one({"_id": existing["_id"]})
        await db.media.update_one({"_id": m["_id"]}, {"$inc": {"reblogs_count": -1}})
        reblogged = False
    else:
        await db.reblogs.insert_one({"user_id": uid, "media_id": media_id, "author_id": m.get("author_id"),
                                     "note": (req.note if req else "").strip(),
                                     "created_at": datetime.now(timezone.utc).isoformat()})
        await db.media.update_one({"_id": m["_id"]}, {"$inc": {"reblogs_count": 1}})
        reblogged = True
        await create_notification(m.get("author_id"), "reblog", user, media_id=media_id, text="reblogged your post")
    fresh = await db.media.find_one({"_id": m["_id"]})
    return {"reblogged": reblogged, "reblogs_count": max(0, fresh.get("reblogs_count", 0))}

@api_router.get("/users/{username}/reblogs")
async def user_reblogs(username: str, request: Request):
    u = await db.users.find_one({"username": username.lower()})
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    rows = await db.reblogs.find({"user_id": str(u["_id"])}).sort("created_at", -1).limit(60).to_list(60)
    docs = await _media_by_ids([r["media_id"] for r in rows])
    cu = await optional_user(request)
    return await _attach_liked(docs, cu)

@api_router.get("/media/{media_id}/notes")
async def media_notes(media_id: str):
    likes = await db.likes.find({"media_id": media_id}).sort("_id", -1).limit(60).to_list(60)
    rebs = await db.reblogs.find({"media_id": media_id}).sort("created_at", -1).limit(60).to_list(60)
    comments_count = await db.comments.count_documents({"media_id": media_id})
    uids = {ObjectId(x["user_id"]) for x in (likes + rebs) if ObjectId.is_valid(x.get("user_id", ""))}
    users = {str(u["_id"]): u for u in await db.users.find({"_id": {"$in": list(uids)}}).to_list(len(uids) or 1)}
    pick = lambda arr: [_mini_user(users[x["user_id"]]) for x in arr if x.get("user_id") in users]
    return {"likes": pick(likes), "reblogs": pick(rebs), "comments_count": comments_count,
            "likes_count": len(likes), "reblogs_count": len(rebs)}

@api_router.post("/users/{user_id}/block")
async def toggle_block(user_id: str, user: dict = Depends(get_current_user)):
    if user_id == str(user["_id"]):
        raise HTTPException(status_code=400, detail="You can't block yourself")
    if not await db.users.find_one({"_id": ObjectId(user_id)} if ObjectId.is_valid(user_id) else {"_id": None}):
        raise HTTPException(status_code=404, detail="User not found")
    uid = str(user["_id"])
    existing = await db.blocks.find_one({"user_id": uid, "blocked_id": user_id})
    if existing:
        await db.blocks.delete_one({"_id": existing["_id"]})
        return {"blocked": False}
    await db.blocks.insert_one({"user_id": uid, "blocked_id": user_id,
                                "created_at": datetime.now(timezone.utc).isoformat()})
    # stop following each other once blocked
    await db.follows.delete_many({"$or": [
        {"follower_id": uid, "following_id": user_id},
        {"follower_id": user_id, "following_id": uid}]})
    return {"blocked": True}

@api_router.get("/me/blocks")
async def my_blocks(user: dict = Depends(get_current_user)):
    rows = await db.blocks.find({"user_id": str(user["_id"])}).to_list(1000)
    ids = [ObjectId(r["blocked_id"]) for r in rows if ObjectId.is_valid(r["blocked_id"])]
    users = await db.users.find({"_id": {"$in": ids}}).to_list(len(ids) or 1)
    return [_mini_user(u) for u in users]

@api_router.post("/report")
async def create_report(req: ReportReq, user: dict = Depends(get_current_user)):
    await db.reports.insert_one({
        "reporter_id": str(user["_id"]), "reporter_username": user.get("username"),
        "target_type": req.target_type, "target_id": req.target_id,
        "reason": req.reason.strip(), "status": "open",
        "created_at": datetime.now(timezone.utc).isoformat()})
    return {"ok": True}

@api_router.get("/admin/reports")
async def admin_reports(status: str = "open", admin: dict = Depends(require_admin)):
    q = {"status": status} if status in ("open", "resolved") else {}
    rows = await db.reports.find(q).sort("created_at", -1).limit(200).to_list(200)
    out = []
    for r in rows:
        item = {"id": str(r["_id"]), "target_type": r["target_type"], "target_id": r["target_id"],
                "reason": r.get("reason", ""), "status": r.get("status"), "created_at": r.get("created_at"),
                "reporter_username": r.get("reporter_username"), "preview": None}
        if r["target_type"] == "media" and ObjectId.is_valid(r["target_id"]):
            md = await db.media.find_one({"_id": ObjectId(r["target_id"])})
            if md:
                item["preview"] = {"title": md.get("title"), "thumb_url": media_url(md["thumb_path"]) if md.get("thumb_path") else None,
                                   "hidden": md.get("hidden", False), "author_username": md.get("author_username")}
        out.append(item)
    return out

@api_router.post("/admin/reports/{rid}/resolve")
async def resolve_report(rid: str, req: BoolReq, admin: dict = Depends(require_admin)):
    """value=True also hides the reported media."""
    if not ObjectId.is_valid(rid):
        raise HTTPException(status_code=404, detail="Not found")
    r = await db.reports.find_one({"_id": ObjectId(rid)})
    if not r:
        raise HTTPException(status_code=404, detail="Not found")
    if req.value and r["target_type"] == "media" and ObjectId.is_valid(r["target_id"]):
        await db.media.update_one({"_id": ObjectId(r["target_id"])}, {"$set": {"hidden": True}})
    await db.reports.update_one({"_id": r["_id"]}, {"$set": {"status": "resolved",
                                 "resolved_by": str(admin["_id"]), "resolved_at": datetime.now(timezone.utc).isoformat()}})
    return {"ok": True}

@api_router.get("/admin/reports/count")
async def admin_reports_count(admin: dict = Depends(require_admin)):
    return {"open": await db.reports.count_documents({"status": "open"})}

@api_router.post("/concepts/{key}/follow")
async def toggle_concept_follow(key: str, user: dict = Depends(get_current_user)):
    uid = str(user["_id"])
    existing = await db.concept_follows.find_one({"user_id": uid, "concept_key": key})
    if existing:
        await db.concept_follows.delete_one({"_id": existing["_id"]})
        return {"following": False}
    if not await db.ksi_concepts.find_one({"_id": key}):
        raise HTTPException(status_code=404, detail="Concept not found")
    await db.concept_follows.insert_one({"user_id": uid, "concept_key": key,
                                         "created_at": datetime.now(timezone.utc).isoformat()})
    return {"following": True}

@api_router.get("/me/concept-follows")
async def my_concept_follows(user: dict = Depends(get_current_user)):
    rows = await db.concept_follows.find({"user_id": str(user["_id"])}).to_list(200)
    keys = [r["concept_key"] for r in rows]
    cons = await db.ksi_concepts.find({"_id": {"$in": keys}}).to_list(len(keys) or 1)
    return [{"key": c["_id"], "label": c["label"], "kind": c["kind"]} for c in cons]

@api_router.post("/media/{media_id}/schedule")
async def schedule_media(media_id: str, req: ScheduleReq, user: dict = Depends(get_current_user)):
    if not ObjectId.is_valid(media_id):
        raise HTTPException(status_code=404, detail="Not found")
    m = await db.media.find_one({"_id": ObjectId(media_id)})
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    if m["author_id"] != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    try:
        when = datetime.fromisoformat(req.publish_at.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date")
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    if when <= datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Pick a time in the future")
    iso = when.astimezone(timezone.utc).isoformat()
    await db.media.update_one({"_id": m["_id"]}, {"$set": {"is_private": True, "publish_at": iso}})
    return {"ok": True, "publish_at": iso}

@api_router.delete("/media/{media_id}/schedule")
async def unschedule_media(media_id: str, user: dict = Depends(get_current_user)):
    m = await db.media.find_one({"_id": ObjectId(media_id)}) if ObjectId.is_valid(media_id) else None
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    if m["author_id"] != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    await db.media.update_one({"_id": m["_id"]}, {"$unset": {"publish_at": ""}})
    return {"ok": True}

@api_router.post("/media/bulk")
async def bulk_edit_media(req: BulkTagReq, user: dict = Depends(get_current_user)):
    add = [t.strip().lower() for t in (req.add_tags or "").split(",") if t.strip()]
    oids = [ObjectId(i) for i in req.ids if ObjectId.is_valid(i)]
    owner_q = {} if user.get("role") in ("admin", "moderator") else {"author_id": str(user["_id"])}
    updated = 0
    for oid in oids:
        update = {}
        if req.make_public:
            update["$set"] = {"is_private": False}
        if add:
            update.setdefault("$addToSet", {})["tags"] = {"$each": add}
        if not update:
            continue
        res = await db.media.update_one({"_id": oid, **owner_q}, update)
        updated += res.modified_count
    return {"updated": updated}

@api_router.get("/spotlight/verified")
async def verified_spotlight(request: Request, limit: int = 8):
    users = await db.users.find({"$or": [{"verified": True}, {"role": {"$in": ["admin", "moderator"]}}],
                                 "banned": {"$ne": True}}).limit(limit).to_list(limit)
    out = []
    for u in users:
        docs = await db.media.find({"author_id": str(u["_id"]), "is_deleted": {"$ne": True},
                                    "is_private": {"$ne": True}, "hidden": {"$ne": True}}
                                   ).sort("created_at", -1).limit(4).to_list(4)
        if not docs:
            continue
        thumbs = [media_url(d["thumb_path"]) if d.get("thumb_path") else media_url(d["storage_path"]) for d in docs]
        out.append({**_mini_user(u),
                    "post_count": await db.media.count_documents({"author_id": str(u["_id"]), "is_deleted": {"$ne": True}}),
                    "thumbs": thumbs})
    return out

# ---------------------------------------------------------------------------
# Scheduled cron webhooks (draft publishing + weekly digest)
# ---------------------------------------------------------------------------
def _cron_authed(request: Request) -> bool:
    import hmac
    secret = os.environ.get("WEBHOOK_CRON_SECRET", "")
    auth = request.headers.get("authorization", "")
    token = auth[7:] if auth.lower().startswith("bearer ") else ""
    return bool(secret) and hmac.compare_digest(token, secret)

async def _publish_due_drafts():
    now = datetime.now(timezone.utc).isoformat()
    due = await db.media.find({"is_private": True, "publish_at": {"$ne": None, "$lte": now}}).to_list(500)
    for m in due:
        await db.media.update_one({"_id": m["_id"]}, {"$set": {"is_private": False}, "$unset": {"publish_at": ""}})
        fresh = await db.media.find_one({"_id": m["_id"]})
        author = await db.users.find_one({"_id": ObjectId(m["author_id"])}) if ObjectId.is_valid(m.get("author_id", "")) else None
        if author:
            await _sync_post_people(fresh, author)
        await notify_new_post(fresh)

async def _send_weekly_digest():
    if not RESEND_API_KEY:
        return
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    top = await db.media.find({"is_deleted": {"$ne": True}, "is_private": {"$ne": True}, "hidden": {"$ne": True},
                               "created_at": {"$gte": since}}).sort([("likes_count", -1), ("views", -1)]).limit(6).to_list(6)
    if not top:
        return
    base = (os.environ.get("PUBLIC_APP_URL") or "https://kinkvault.online").rstrip("/")
    cards = "".join(
        f'<a href="{base}/media/{str(m["_id"])}" style="display:block;color:#F1F5F9;text-decoration:none;'
        f'background:#182132;border:1px solid #243049;border-radius:10px;padding:14px;margin:8px 0;">'
        f'<strong>{(m.get("title") or "Untitled")[:80]}</strong></a>' for m in top)
    html = (f'<div style="font-family:sans-serif;max-width:560px;margin:auto;background:#0B101D;padding:24px;">'
            f'<h2 style="color:#0066FF;">This week on KinkVault</h2>'
            f'<p style="color:#94A3B8;">The most-loved additions to the archive this week.</p>{cards}'
            f'<p style="color:#64748B;font-size:12px;margin-top:20px;">You get this because you have a KinkVault account · 18+</p></div>')
    recipients = await db.users.find({"email_verified": True, "digest_opt_out": {"$ne": True}},
                                     {"email": 1}).limit(2000).to_list(2000)
    for u in recipients:
        try:
            resend.Emails.send({"from": "KinkVault <digest@kinkvault.online>", "to": [u["email"]],
                                "subject": "This week on KinkVault", "html": html})
        except Exception as e:
            logger.warning(f"digest send failed: {e}")

@api_router.post("/cron/publish-scheduled")
async def cron_publish_scheduled(request: Request, background_tasks: BackgroundTasks):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    if not _cron_authed(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    background_tasks.add_task(_publish_due_drafts)
    return {"ok": True}

@api_router.post("/cron/weekly-digest")
async def cron_weekly_digest(request: Request, background_tasks: BackgroundTasks):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    if not _cron_authed(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    background_tasks.add_task(_send_weekly_digest)
    return {"ok": True}

# ---------------------------------------------------------------------------
# Admin & Moderation suite
# ---------------------------------------------------------------------------
# Storage ops state lives in Mongo so every server instance reports the same progress.
_OPS_STALE_SECS = 900
_OPS_DEFAULTS = {
    "r2_migration": {"total": 0, "migrated": 0, "skipped": 0, "failed": 0, "missing": 0, "missing_files": [], "error": None},
    "r2_scan": {"checked": 0, "total": 0, "missing": []},
    "r2_purge": {"deleted": 0, "kept": 0, "total": 0, "failed": 0, "error": None},
    "r2_cache": {"updated": 0, "failed": 0, "total": 0, "error": None},
}

def _ops_set(kind: str, **fields):
    sync_db().ops_jobs.update_one({"_id": kind}, {"$set": {**fields, "heartbeat": datetime.now(timezone.utc)}}, upsert=True)

def _ops_inc(kind: str, field: str):
    sync_db().ops_jobs.update_one({"_id": kind}, {"$inc": {field: 1}, "$set": {"heartbeat": datetime.now(timezone.utc)}})

def _ops_alive(doc: dict) -> bool:
    hb = doc.get("heartbeat")
    if not (doc.get("running") and hb):
        return False
    if hb.tzinfo is None:
        hb = hb.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - hb).total_seconds() < _OPS_STALE_SECS

async def _ops_status(kind: str) -> dict:
    doc = await db.ops_jobs.find_one({"_id": kind}) or {}
    out = {"running": False, "done": False, **_OPS_DEFAULTS[kind]}
    out.update({k: v for k, v in doc.items() if k not in ("_id", "heartbeat")})
    if out["running"] and not _ops_alive(doc):
        out.update({"running": False, "done": True, "interrupted": True})
    return out

def _ops_start(kind: str) -> bool:
    doc = sync_db().ops_jobs.find_one({"_id": kind}) or {}
    if _ops_alive(doc):
        return False
    _ops_set(kind, running=True, done=False, interrupted=False, started_at=datetime.now(timezone.utc).isoformat(), **_OPS_DEFAULTS[kind])
    return True

def _all_storage_keys(sdb) -> list:
    keys = set()
    for c in ("media", "avatars", "thumbs", "chat_files"):
        for d in sdb[c].find({"storage_path": {"$exists": True, "$ne": None}}, {"storage_path": 1, "thumb_path": 1}):
            for f in ("storage_path", "thumb_path"):
                if d.get(f):
                    keys.add(d[f])
    return sorted(keys)

def _r2_has(client, bucket, key) -> bool:
    from botocore.exceptions import ClientError
    try:
        client.head_object(Bucket=bucket, Key=key)
        return True
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return False
        raise

def _run_r2_cache_backfill_blocking():
    """Stamp long-lived immutable Cache-Control onto existing R2 objects by copying each
    key onto itself with REPLACE metadata (same bytes, same content-type). Lets Cloudflare
    and browsers cache the back-catalogue hard without re-uploading anything."""
    kind = "r2_cache"
    try:
        sdb = sync_db()
        client = init_storage()
        bucket = os.environ["R2_BUCKET_NAME"]
        keys = _all_storage_keys(sdb)
        _ops_set(kind, total=len(keys))
        for k in keys:
            try:
                nk = _norm_key(k)
                try:
                    head = client.head_object(Bucket=bucket, Key=nk)
                except Exception:
                    _ops_inc(kind, "failed")
                    continue
                ct = head.get("ContentType") or MIME.get(nk.rsplit(".", 1)[-1].lower(), "application/octet-stream")
                client.copy_object(Bucket=bucket, Key=nk, CopySource={"Bucket": bucket, "Key": nk},
                                   MetadataDirective="REPLACE", ContentType=ct, CacheControl=IMMUTABLE_CACHE)
                _ops_inc(kind, "updated")
            except Exception as e:
                logger.warning(f"cache backfill failed for {k}: {e}")
                _ops_inc(kind, "failed")
        _ops_set(kind, running=False, done=True)
    except Exception as e:
        logger.error(f"r2 cache backfill crashed: {e}")
        _ops_set(kind, running=False, done=True, error=str(e))


def _run_r2_migration_blocking():
    """Stream every object from the old Emergent store into R2 (resumable, already-copied keys skipped)."""
    kind = "r2_migration"
    try:
        sdb = sync_db()
        keys = _all_storage_keys(sdb)
        _ops_set(kind, total=len(keys))
        client = init_storage()
        bucket = os.environ["R2_BUCKET_NAME"]
        sk = requests.post(f"{STORAGE_URL}/init", json={"emergent_key": EMERGENT_KEY}, timeout=30).json()["storage_key"]
        missing = []
        for k in keys:
            try:
                if _r2_has(client, bucket, k):
                    _ops_inc(kind, "skipped")
                    continue
                with requests.get(f"{STORAGE_URL}/objects/{k}", headers={"X-Storage-Key": sk}, timeout=(30, 600), stream=True) as r:
                    if r.status_code == 404:
                        d = sdb.media.find_one({"$or": [{"storage_path": k}, {"thumb_path": k}]}, {"title": 1})
                        sdb.media.update_many({"storage_path": k}, {"$set": {"file_missing": True}})
                        missing.append({"key": k, "id": str(d["_id"]) if d else None, "title": (d or {}).get("title") or "Untitled"})
                        _ops_set(kind, missing_files=missing[:200])
                        _ops_inc(kind, "missing")
                        continue
                    r.raise_for_status()
                    r.raw.decode_content = True
                    client.upload_fileobj(r.raw, bucket, k, ExtraArgs={"ContentType": r.headers.get("Content-Type", "application/octet-stream")})
                _ops_inc(kind, "migrated")
                if _r2_has(client, bucket, k):
                    requests.delete(f"{STORAGE_URL}/objects/{k}", headers={"X-Storage-Key": sk}, timeout=120)
            except Exception as e:
                _ops_inc(kind, "failed")
                logger.warning(f"R2 migrate failed {k}: {e}")
    except Exception as e:
        _ops_set(kind, error=str(e)[:300])
        logger.error(f"R2 migration crashed: {e}")
    finally:
        _ops_set(kind, running=False, done=True)

@api_router.post("/admin/migrate-r2")
async def admin_migrate_r2(staff: dict = Depends(require_admin)):
    if not await run_in_threadpool(_ops_start, "r2_migration"):
        return {"ok": False, "reason": "already running", "status": await _ops_status("r2_migration")}
    threading.Thread(target=_run_r2_migration_blocking, daemon=True).start()
    return {"ok": True}

@api_router.get("/admin/migrate-r2/status")
async def admin_migrate_r2_status(staff: dict = Depends(require_staff)):
    return await _ops_status("r2_migration")

@api_router.post("/admin/r2-cache-backfill")
async def admin_r2_cache_backfill(staff: dict = Depends(require_admin)):
    if not await run_in_threadpool(_ops_start, "r2_cache"):
        return {"ok": False, "reason": "already running", "status": await _ops_status("r2_cache")}
    threading.Thread(target=_run_r2_cache_backfill_blocking, daemon=True).start()
    return {"ok": True}

@api_router.get("/admin/r2-cache-backfill/status")
async def admin_r2_cache_backfill_status(staff: dict = Depends(require_staff)):
    return await _ops_status("r2_cache")


def _r2_stats_blocking():
    client = init_storage()
    bucket = os.environ["R2_BUCKET_NAME"]
    token, n, total = None, 0, 0
    while True:
        kw = {"Bucket": bucket, "MaxKeys": 1000}
        if token:
            kw["ContinuationToken"] = token
        resp = client.list_objects_v2(**kw)
        for o in resp.get("Contents", []):
            n += 1
            total += o.get("Size", 0)
        if resp.get("IsTruncated"):
            token = resp.get("NextContinuationToken")
        else:
            break
    return {"objects": n, "bytes": total}

@api_router.get("/admin/r2-stats")
async def admin_r2_stats(staff: dict = Depends(require_staff)):
    hit = _cache_get("r2_stats", 600)
    if hit is not None:
        return hit
    try:
        return _cache_set("r2_stats", await run_in_threadpool(_r2_stats_blocking))
    except Exception as e:
        return {"objects": None, "bytes": None, "error": str(e)}

def _r2_scan_blocking():
    kind = "r2_scan"
    try:
        sdb = sync_db()
        client = init_storage()
        bucket = os.environ["R2_BUCKET_NAME"]
        docs = list(sdb.media.find({"is_deleted": {"$ne": True}, "storage_path": {"$exists": True, "$ne": None}},
                                   {"storage_path": 1, "title": 1}))
        _ops_set(kind, total=len(docs))
        missing = []
        for i, d in enumerate(docs, 1):
            k = d.get("storage_path")
            try:
                if not _r2_has(client, bucket, k):
                    missing.append({"id": str(d["_id"]), "storage_path": k, "title": d.get("title") or "Untitled"})
            except Exception as e:
                logger.warning(f"R2 scan check failed {k}: {e}")
            if i % 25 == 0 or i == len(docs):
                _ops_set(kind, checked=i, missing=missing[:200])
    except Exception as e:
        logger.error(f"R2 scan crashed: {e}")
    finally:
        _ops_set(kind, running=False, done=True)

@api_router.post("/admin/broken-file-scan")
async def admin_broken_file_scan(staff: dict = Depends(require_staff)):
    if not await run_in_threadpool(_ops_start, "r2_scan"):
        return {"ok": False, "reason": "already running"}
    threading.Thread(target=_r2_scan_blocking, daemon=True).start()
    return {"ok": True}

@api_router.get("/admin/broken-file-scan/status")
async def admin_broken_file_scan_status(staff: dict = Depends(require_staff)):
    return await _ops_status("r2_scan")

def _r2_purge_blocking():
    """Delete old-store copies, but ONLY for keys confirmed present in R2 (never orphan a file)."""
    kind = "r2_purge"
    try:
        sdb = sync_db()
        client = init_storage()
        bucket = os.environ["R2_BUCKET_NAME"]
        keys = _all_storage_keys(sdb)
        _ops_set(kind, total=len(keys))
        sk = requests.post(f"{STORAGE_URL}/init", json={"emergent_key": EMERGENT_KEY}, timeout=30).json()["storage_key"]
        for k in keys:
            try:
                if not _r2_has(client, bucket, k):
                    _ops_inc(kind, "kept")
                    continue
                r = requests.delete(f"{STORAGE_URL}/objects/{k}", headers={"X-Storage-Key": sk}, timeout=120)
                if r.status_code < 300 or r.status_code == 404:
                    _ops_inc(kind, "deleted")
                else:
                    _ops_inc(kind, "failed")
                    logger.warning(f"purge failed {k}: HTTP {r.status_code} {r.text[:120]}")
            except Exception as e:
                _ops_inc(kind, "failed")
                logger.warning(f"purge failed {k}: {e}")
    except Exception as e:
        _ops_set(kind, error=str(e)[:300])
        logger.error(f"R2 purge crashed: {e}")
    finally:
        _ops_set(kind, running=False, done=True)

@api_router.post("/admin/purge-old-store")
async def admin_purge_old_store(staff: dict = Depends(require_admin)):
    if not await run_in_threadpool(_ops_start, "r2_purge"):
        return {"ok": False, "reason": "already running"}
    threading.Thread(target=_r2_purge_blocking, daemon=True).start()
    return {"ok": True}

@api_router.get("/admin/purge-old-store/status")
async def admin_purge_old_store_status(staff: dict = Depends(require_staff)):
    return await _ops_status("r2_purge")

@api_router.post("/admin/clear-cache")
async def admin_clear_cache(staff: dict = Depends(require_admin)):
    def _clear():
        freed = 0
        for f in CACHE_DIR.glob("*"):
            if f.is_file() and not f.name.endswith(".part"):
                freed += _rm(f)
        return freed + _disk_janitor(max_age=3600)
    freed = await run_in_threadpool(_clear)
    return {"ok": True, "freed_mb": round(freed / 1048576, 1), "host": socket.gethostname()}

@api_router.get("/admin/insights")
async def admin_insights(staff: dict = Depends(require_staff)):
    """Rich analytics for staff: growth time-series, top creators/media, category mix,
    engagement totals and the moderation queue."""
    hit = _cache_get("admin_insights", 120)
    if hit:
        return hit
    return _cache_set("admin_insights", await _admin_insights())

async def _admin_insights():
    from datetime import timedelta
    now = datetime.now(timezone.utc)
    days = [(now - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(13, -1, -1)]

    async def series(coll):
        rows = await db[coll].aggregate([
            {"$match": {"created_at": {"$gte": days[0]}}},
            {"$group": {"_id": {"$substrBytes": ["$created_at", 0, 10]}, "n": {"$sum": 1}}},
        ]).to_list(2000)
        m = {r["_id"]: r["n"] for r in rows}
        return [{"date": d[5:], "n": m.get(d, 0)} for d in days]

    signups = await series("users")
    uploads = await series("media")

    top_creators = await db.media.aggregate([
        {"$match": {"is_deleted": {"$ne": True}}},
        {"$group": {"_id": "$author_username", "posts": {"$sum": 1},
                    "likes": {"$sum": {"$ifNull": ["$likes_count", 0]}},
                    "views": {"$sum": {"$ifNull": ["$views", 0]}}}},
        {"$sort": {"likes": -1}}, {"$limit": 8},
    ]).to_list(8)

    tm = await db.media.find({"is_deleted": {"$ne": True}}).sort([("likes_count", -1)]).limit(8).to_list(8)
    top_media = [{"id": str(m["_id"]), "title": m.get("title") or "Untitled",
                  "likes": m.get("likes_count", 0), "views": m.get("views", 0),
                  "author": m.get("author_username"), "type": m.get("media_type"),
                  "thumb_url": media_url(m["thumb_path"]) if m.get("thumb_path") else None} for m in tm]

    cats = await db.media.aggregate([
        {"$match": {"is_deleted": {"$ne": True}, "category": {"$ne": None}}},
        {"$group": {"_id": "$category", "n": {"$sum": 1}}}, {"$sort": {"n": -1}}, {"$limit": 12},
    ]).to_list(12)

    def _iso_days_ago(n):
        return (now - timedelta(days=n)).isoformat()

    return {
        "signups_14d": signups,
        "uploads_14d": uploads,
        "top_creators": [{"username": c["_id"], "posts": c["posts"], "likes": c["likes"], "views": c["views"]} for c in top_creators],
        "top_media": top_media,
        "categories": [{"name": c["_id"], "count": c["n"]} for c in cats],
        "growth": {
            "users_7d": await db.users.count_documents({"created_at": {"$gte": _iso_days_ago(7)}}),
            "users_30d": await db.users.count_documents({"created_at": {"$gte": _iso_days_ago(30)}}),
            "media_7d": await db.media.count_documents({"created_at": {"$gte": _iso_days_ago(7)}, "is_deleted": {"$ne": True}}),
            "media_30d": await db.media.count_documents({"created_at": {"$gte": _iso_days_ago(30)}, "is_deleted": {"$ne": True}}),
            "comments_7d": await db.comments.count_documents({"created_at": {"$gte": _iso_days_ago(7)}}),
        },
        "moderation": {
            "hidden": await db.media.count_documents({"hidden": True, "is_deleted": {"$ne": True}}),
            "private_drafts": await db.media.count_documents({"is_private": True, "is_deleted": {"$ne": True}}),
            "banned_users": await db.users.count_documents({"banned": True}),
            "unverified_users": await db.users.count_documents({"email_verified": {"$ne": True}}),
            "locked_threads": await db.media.count_documents({"comments_locked": True, "is_deleted": {"$ne": True}}),
        },
    }

@api_router.get("/admin/stats")
async def admin_stats(staff: dict = Depends(require_staff)):
    hit = _cache_get("admin_stats", 60)
    if hit:
        return hit
    return _cache_set("admin_stats", {
        "users": await db.users.count_documents({}),
        "admins": await db.users.count_documents({"role": "admin"}),
        "moderators": await db.users.count_documents({"role": "moderator"}),
        "banned": await db.users.count_documents({"banned": True}),
        "media": await db.media.count_documents({"is_deleted": {"$ne": True}}),
        "videos": await db.media.count_documents({"media_type": "video", "is_deleted": {"$ne": True}}),
        "images": await db.media.count_documents({"media_type": "image", "is_deleted": {"$ne": True}}),
        "featured": await db.media.count_documents({"featured": True, "is_deleted": {"$ne": True}}),
        "hidden": await db.media.count_documents({"hidden": True, "is_deleted": {"$ne": True}}),
        "comments": await db.comments.count_documents({}),
    })

@api_router.get("/admin/system-stats")
async def admin_system_stats(staff: dict = Depends(require_staff)):
    """Live VM resource usage (CPU / memory / disk / network / uptime + this process)."""
    import psutil
    import time as _time

    def _collect():
        p = psutil.Process()
        with p.oneshot():
            proc_rss = p.memory_info().rss
            proc_cpu = p.cpu_percent(interval=None)
            proc_threads = p.num_threads()
            proc_create = p.create_time()
            try:
                proc_fds = p.num_fds()
            except Exception:
                proc_fds = 0
            try:
                proc_conns = len(p.connections(kind="inet"))
            except Exception:
                proc_conns = 0
        cpu_percent = psutil.cpu_percent(interval=0.4)
        try:
            per_cpu = psutil.cpu_percent(interval=None, percpu=True)
        except Exception:
            per_cpu = []
        try:
            fq = psutil.cpu_freq()
            freq_mhz = round(fq.current) if fq else 0
        except Exception:
            freq_mhz = 0
        try:
            cpu_stats = psutil.cpu_stats()
            ctx_switches = cpu_stats.ctx_switches
        except Exception:
            ctx_switches = 0
        vm = psutil.virtual_memory()
        sm = psutil.swap_memory()
        du = psutil.disk_usage("/")
        try:
            load = list(psutil.getloadavg())
        except Exception:
            load = [0, 0, 0]
        try:
            nio = psutil.net_io_counters()
            net = {"sent_mb": round(nio.bytes_sent / 1048576, 1), "recv_mb": round(nio.bytes_recv / 1048576, 1),
                   "packets_sent": nio.packets_sent, "packets_recv": nio.packets_recv,
                   "errors": nio.errin + nio.errout, "drops": nio.dropin + nio.dropout}
        except Exception:
            net = {"sent_mb": 0, "recv_mb": 0, "packets_sent": 0, "packets_recv": 0, "errors": 0, "drops": 0}
        try:
            dio = psutil.disk_io_counters()
            disk_io = {"read_mb": round(dio.read_bytes / 1048576, 1), "write_mb": round(dio.write_bytes / 1048576, 1)}
        except Exception:
            disk_io = {"read_mb": 0, "write_mb": 0}
        try:
            n_procs = len(psutil.pids())
        except Exception:
            n_procs = 0
        try:
            ct = psutil.cpu_times_percent(interval=None)
            cpu_times = {k: round(getattr(ct, k, 0), 1) for k in ("user", "system", "idle", "iowait", "nice", "irq", "softirq", "steal") if hasattr(ct, k)}
        except Exception:
            cpu_times = {}
        temp_c = None
        try:
            for arr in (psutil.sensors_temperatures() or {}).values():
                for t in arr:
                    if t.current:
                        temp_c = round(t.current, 1)
                        break
                if temp_c:
                    break
        except Exception:
            temp_c = None
        try:
            b = psutil.sensors_battery()
            battery = round(b.percent) if b else None
        except Exception:
            battery = None
        partitions = []
        try:
            for pt in psutil.disk_partitions(all=False):
                try:
                    u = psutil.disk_usage(pt.mountpoint)
                    partitions.append({"mount": pt.mountpoint, "fs": pt.fstype,
                                       "total_gb": round(u.total / 1073741824, 1),
                                       "used_gb": round(u.used / 1073741824, 1), "percent": u.percent})
                except Exception:
                    pass
        except Exception:
            pass
        partitions = partitions[:6]
        top_processes = []
        try:
            plist = []
            for pr in psutil.process_iter(["name", "memory_info"]):
                try:
                    mi = pr.info.get("memory_info")
                    plist.append({"name": (pr.info.get("name") or "?")[:24], "rss_mb": round((mi.rss if mi else 0) / 1048576, 1)})
                except Exception:
                    pass
            top_processes = sorted(plist, key=lambda x: -x["rss_mb"])[:8]
        except Exception:
            top_processes = []
        import platform as _pf
        sysinfo = {"hostname": _pf.node(), "os": _pf.platform(), "python": _pf.python_version(), "arch": _pf.machine() or "x86_64"}
        try:
            logged_users = len(psutil.users())
        except Exception:
            logged_users = 0
        boot = psutil.boot_time()
        return {
            "cpu": {
                "percent": cpu_percent,
                "cores": psutil.cpu_count(logical=True) or 1,
                "physical_cores": psutil.cpu_count(logical=False) or 1,
                "freq_mhz": freq_mhz,
                "ctx_switches": ctx_switches,
                "processes": n_procs,
                "load": [round(x, 2) for x in load],
                "per_core": [round(x, 1) for x in per_cpu],
            },
            "memory": {
                "total_gb": round(vm.total / 1073741824, 2),
                "used_gb": round(vm.used / 1073741824, 2),
                "available_gb": round(vm.available / 1073741824, 2),
                "cached_gb": round(getattr(vm, "cached", 0) / 1073741824, 2),
                "buffers_gb": round(getattr(vm, "buffers", 0) / 1073741824, 2),
                "active_gb": round(getattr(vm, "active", 0) / 1073741824, 2),
                "shared_gb": round(getattr(vm, "shared", 0) / 1073741824, 2),
                "percent": vm.percent,
            },
            "swap": {"total_gb": round(sm.total / 1073741824, 2), "used_gb": round(sm.used / 1073741824, 2), "percent": sm.percent},
            "disk": {
                "total_gb": round(du.total / 1073741824, 2),
                "used_gb": round(du.used / 1073741824, 2),
                "free_gb": round(du.free / 1073741824, 2),
                "percent": du.percent,
            },
            "disk_io": disk_io,
            "network": net,
            "uptime_seconds": int(_time.time() - boot),
            "process": {
                "rss_mb": round(proc_rss / 1048576, 1),
                "cpu_percent": proc_cpu,
                "threads": proc_threads,
                "open_files": proc_fds,
                "connections": proc_conns,
                "uptime_seconds": int(_time.time() - proc_create),
            },
            "cpu_times": cpu_times,
            "temp_c": temp_c,
            "battery": battery,
            "partitions": partitions,
            "top_processes": top_processes,
            "host": socket.gethostname(),
            "app_cache_mb": round(sum(f.stat().st_size for f in CACHE_DIR.glob("*") if f.is_file()) / 1048576, 1),
            "app_cache_max_mb": round(CACHE_MAX_BYTES / 1048576, 1),
            "sysinfo": sysinfo,
            "logged_users": logged_users,
        }

    stats = await run_in_threadpool(_collect)
    stats["db"] = {
        "media": await db.media.count_documents({"is_deleted": {"$ne": True}}),
        "videos": await db.media.count_documents({"media_type": "video", "is_deleted": {"$ne": True}}),
        "images": await db.media.count_documents({"media_type": "image", "is_deleted": {"$ne": True}}),
        "users": await db.users.count_documents({}),
        "verified_users": await db.users.count_documents({"email_verified": True}),
        "comments": await db.comments.count_documents({}),
        "private_drafts": await db.media.count_documents({"is_private": True, "is_deleted": {"$ne": True}}),
        "import_jobs_running": await db.import_jobs.count_documents({"status": "running"}),
        "import_jobs_total": await db.import_jobs.count_documents({}),
    }
    try:
        dbs = await db.command("dbStats")
        stats["mongo"] = {
            "data_mb": round(dbs.get("dataSize", 0) / 1048576, 1),
            "storage_mb": round(dbs.get("storageSize", 0) / 1048576, 1),
            "index_mb": round(dbs.get("indexSize", 0) / 1048576, 1),
            "collections": dbs.get("collections", 0),
            "objects": dbs.get("objects", 0),
        }
    except Exception:
        stats["mongo"] = None
    # MongoDB live server status
    try:
        ss = await db.command("serverStatus")
        conns = ss.get("connections", {})
        opc = ss.get("opcounters", {})
        nets = ss.get("network", {})
        stats["mongo_server"] = {
            "version": ss.get("version"),
            "uptime_hours": round(ss.get("uptime", 0) / 3600, 1),
            "conn_current": conns.get("current", 0),
            "conn_available": conns.get("available", 0),
            "op_query": opc.get("query", 0),
            "op_insert": opc.get("insert", 0),
            "op_update": opc.get("update", 0),
            "op_delete": opc.get("delete", 0),
            "net_in_mb": round(nets.get("bytesIn", 0) / 1048576, 1),
            "net_out_mb": round(nets.get("bytesOut", 0) / 1048576, 1),
            "resident_mb": (ss.get("mem", {}) or {}).get("resident", 0),
        }
    except Exception:
        stats["mongo_server"] = None
    # Top collections by document count
    try:
        names = await db.list_collection_names()
        cols = []
        for n in names:
            try:
                cols.append({"name": n, "count": await db[n].estimated_document_count()})
            except Exception:
                pass
        stats["collections"] = sorted(cols, key=lambda c: -c["count"])[:12]
    except Exception:
        stats["collections"] = []
    # Content aggregates
    try:
        agg = await db.media.aggregate([
            {"$match": {"is_deleted": {"$ne": True}}},
            {"$group": {"_id": None, "bytes": {"$sum": {"$ifNull": ["$size_bytes", 0]}},
                        "likes": {"$sum": {"$ifNull": ["$likes_count", 0]}},
                        "views": {"$sum": {"$ifNull": ["$views", 0]}}}},
        ]).to_list(1)
        a = agg[0] if agg else {}
        cat_agg = await db.media.aggregate([
            {"$match": {"is_deleted": {"$ne": True}, "category": {"$ne": None}}},
            {"$group": {"_id": "$category", "n": {"$sum": 1}}},
            {"$sort": {"n": -1}}, {"$limit": 8},
        ]).to_list(8)
        stats["content"] = {
            "media_bytes": int(a.get("bytes", 0) or 0),
            "total_likes": int(a.get("likes", 0) or 0),
            "total_views": int(a.get("views", 0) or 0),
            "total_follows": await db.follows.count_documents({}),
            "total_saves": await db.saved.count_documents({}) if "saved" in await db.list_collection_names() else 0,
            "featured": await db.media.count_documents({"featured": True, "is_deleted": {"$ne": True}}),
            "top_categories": [{"name": c["_id"], "count": c["n"]} for c in cat_agg],
        }
    except Exception:
        stats["content"] = None
    stats["server_time"] = datetime.now(timezone.utc).isoformat()
    return stats

@api_router.get("/admin/media")
async def admin_list_media(staff: dict = Depends(require_staff), q: Optional[str] = None,
                           filter: str = "all", limit: int = 200):
    query = {"is_deleted": {"$ne": True}}
    if filter == "featured":
        query["featured"] = True
    elif filter == "hidden":
        query["hidden"] = True
    elif filter in ("image", "video"):
        query["media_type"] = filter
    if q:
        rx = {"$regex": q, "$options": "i"}
        query["$or"] = [{"title": rx}, {"author_username": rx}, {"tags": q.lower()}]
    items = await db.media.find(query).sort([("created_at", -1)]).limit(limit).to_list(limit)
    has_reports = "reports" in await db.list_collection_names()
    out = []
    for m in items:
        s = serialize_media(m)
        s["url"] = full_media_url(m)
        s["size_bytes"] = m.get("size_bytes") or m.get("size_after") or 0
        s["ai_tags"] = m.get("ai_tags", [])
        s["ai_analyzed"] = bool(m.get("ai_analyzed"))
        s["compressed"] = m.get("compressed", False)
        s["width"] = m.get("width")
        s["height"] = m.get("height")
        s["author_id"] = m.get("author_id")
        s["reports"] = (await db.reports.count_documents({"media_id": str(m["_id"])})) if has_reports else 0
        out.append(s)
    return out

@api_router.post("/admin/media/{media_id}/feature")
async def admin_feature(media_id: str, req: BoolReq, staff: dict = Depends(require_staff)):
    await db.media.update_one({"_id": ObjectId(media_id)}, {"$set": {"featured": req.value}})
    return {"ok": True, "featured": req.value}

@api_router.post("/admin/media/{media_id}/hide")
async def admin_hide(media_id: str, req: BoolReq, staff: dict = Depends(require_staff)):
    await db.media.update_one({"_id": ObjectId(media_id)}, {"$set": {"hidden": req.value}})
    return {"ok": True, "hidden": req.value}

@api_router.post("/admin/media/{media_id}/lock-comments")
async def admin_lock_comments(media_id: str, req: BoolReq, staff: dict = Depends(require_staff)):
    await db.media.update_one({"_id": ObjectId(media_id)}, {"$set": {"comments_locked": req.value}})
    return {"ok": True, "comments_locked": req.value}

# ---------------------------------------------------------------------------
# Storage compression backfill — one-time pass to shrink existing library.
# ---------------------------------------------------------------------------
COMPRESS_JOB = {"running": False, "total": 0, "done": 0, "skipped": 0,
                "saved_bytes": 0, "started_at": None, "finished_at": None, "current": None}

async def _run_compress_backfill():
    COMPRESS_JOB.update({"running": True, "done": 0, "skipped": 0, "saved_bytes": 0,
                         "started_at": datetime.now(timezone.utc).isoformat(),
                         "finished_at": None, "current": None})
    try:
        # Everything not yet processed (compressed flag unset).
        query = {"is_deleted": {"$ne": True}, "compressed": {"$exists": False}}
        COMPRESS_JOB["total"] = await db.media.count_documents(query)
        cursor = db.media.find(query, {"_id": 1, "author_id": 1, "storage_path": 1, "media_type": 1, "content_type": 1, "original_ext": 1})
        async for m in cursor:
            mid = str(m["_id"])
            COMPRESS_JOB["current"] = mid
            sp = m.get("storage_path")
            if not sp:
                COMPRESS_JOB["skipped"] += 1
                continue
            ext = (sp.rsplit(".", 1)[-1] if "." in sp else "bin").lower()
            before = None
            try:
                if m.get("media_type") == "video":
                    await run_in_threadpool(compress_video, mid, m.get("author_id", ""), sp, ext)
                else:
                    await run_in_threadpool(compress_image, mid, m.get("author_id", ""), sp, ext)
                doc = await db.media.find_one({"_id": m["_id"]}, {"size_before": 1, "size_after": 1, "compressed": 1})
                if doc and doc.get("compressed") is True and doc.get("size_before") and doc.get("size_after"):
                    COMPRESS_JOB["saved_bytes"] += max(0, doc["size_before"] - doc["size_after"])
            except Exception as e:
                logger.error(f"backfill compress failed {mid}: {e}")
                COMPRESS_JOB["skipped"] += 1
            COMPRESS_JOB["done"] += 1
    except Exception as e:
        logger.error(f"compress backfill crashed: {e}")
    finally:
        COMPRESS_JOB["running"] = False
        COMPRESS_JOB["current"] = None
        COMPRESS_JOB["finished_at"] = datetime.now(timezone.utc).isoformat()
        logger.info(f"compress backfill done: {COMPRESS_JOB['done']} processed, {COMPRESS_JOB['saved_bytes']} bytes saved")

@api_router.post("/admin/compress/backfill")
async def admin_compress_backfill(admin: dict = Depends(require_admin)):
    if COMPRESS_JOB["running"]:
        return {"started": False, "message": "A compression pass is already running."}
    asyncio.create_task(_run_compress_backfill())
    return {"started": True}

@api_router.get("/admin/compress/status")
async def admin_compress_status(staff: dict = Depends(require_staff)):
    total_media = await db.media.count_documents({"is_deleted": {"$ne": True}})
    compressed = await db.media.count_documents({"is_deleted": {"$ne": True}, "compressed": True})
    pending = await db.media.count_documents({"is_deleted": {"$ne": True}, "compressed": {"$exists": False}})
    agg = await db.media.aggregate([
        {"$match": {"compressed": True, "size_before": {"$exists": True}, "size_after": {"$exists": True}}},
        {"$group": {"_id": None, "before": {"$sum": "$size_before"}, "after": {"$sum": "$size_after"}}},
    ]).to_list(1)
    saved = (agg[0]["before"] - agg[0]["after"]) if agg else 0
    usage = await db.media.aggregate([
        {"$match": {"is_deleted": {"$ne": True}, "size_bytes": {"$exists": True}}},
        {"$group": {"_id": None, "used": {"$sum": "$size_bytes"}, "n": {"$sum": 1}}},
    ]).to_list(1)
    used_bytes = usage[0]["used"] if usage else 0
    measured = usage[0]["n"] if usage else 0
    return {"job": COMPRESS_JOB, "library": {
        "total_media": total_media, "compressed": compressed, "pending": pending,
        "total_saved_bytes": saved,
        "used_bytes": used_bytes, "measured": measured, "unmeasured": max(0, total_media - measured),
    }}

# ---------------------------------------------------------------------------
# Video upscaler (on-server ffmpeg Lanczos + sharpen). Built to handle large
# files: streams to a dedicated temp dir (NOT the 4GB LRU cache), runs as a
# cancellable background job, and saves the result as a NEW post (keeps original).
# ---------------------------------------------------------------------------
UPSCALE_DIR = Path("/tmp/kv_upscale")
UPSCALE_DIR.mkdir(parents=True, exist_ok=True)
UPSCALE_TARGETS = {"720p": 720, "1080p": 1080, "1440p": 1440, "2160p": 2160}
UPSCALE_JOB = {"running": False}

class UpscaleReq(BaseModel):
    media_id: str
    target: str = "1080p"

def _upscale_worker(job_id: str, media_id: str, source_path: str, ext: str, author_id: str, target_h: int):
    jid = ObjectId(job_id)
    sync = sync_db()
    def jset(d):
        d["updated_at"] = datetime.now(timezone.utc).isoformat()
        sync.upscale_jobs.update_one({"_id": jid}, {"$set": d})
    def cancelled():
        j = sync.upscale_jobs.find_one({"_id": jid}, {"cancel_requested": 1, "status": 1})
        return bool(j and (j.get("cancel_requested") or j.get("status") in ("cancelling", "cancelled")))
    tag = uuid.uuid4().hex
    src = UPSCALE_DIR / f"{tag}_src.{ext or 'mp4'}"
    out = UPSCALE_DIR / f"{tag}_out.mp4"
    try:
        jset({"status": "downloading"})
        stream_object_to_file(source_path, src)
        if cancelled():
            jset({"status": "cancelled"}); return
        jset({"status": "upscaling"})
        ff = _ffmpeg_bin()
        vf = f"scale=-2:{target_h}:flags=lanczos,unsharp=5:5:0.8:3:3:0.4"
        _FFMPEG_SEMAPHORE.acquire()
        try:
            proc = subprocess.Popen(
                [ff, "-y", "-i", str(src), "-vf", vf, "-c:v", "libx264", "-preset", "medium",
                 "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
                 "-movflags", "+faststart", str(out)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            while proc.poll() is None:
                if cancelled():
                    proc.kill()
                    jset({"status": "cancelled"}); return
                time.sleep(2)
        finally:
            _FFMPEG_SEMAPHORE.release()
        if proc.returncode != 0 or not out.exists() or out.stat().st_size == 0:
            jset({"status": "failed", "error": "ffmpeg upscale failed"}); return
        if cancelled():
            jset({"status": "cancelled"}); return
        jset({"status": "uploading"})
        new_path = f"{APP_NAME}/uploads/{author_id}/{uuid.uuid4()}.mp4"
        size = out.stat().st_size
        with open(out, "rb") as f:
            put_object_stream(new_path, f, "video/mp4", size)
        src_doc = sync.media.find_one({"_id": ObjectId(media_id)}) or {}
        author = sync.users.find_one({"_id": ObjectId(author_id)}) if author_id else None
        new_doc = {
            "title": (src_doc.get("title") or "Video") + f" ({target_h}p upscaled)",
            "description": src_doc.get("description", ""),
            "media_type": "video",
            "storage_path": new_path,
            "content_type": "video/mp4",
            "tags": src_doc.get("tags", []),
            "category": src_doc.get("category"),
            "author_id": author_id,
            "author_username": (author or {}).get("username", src_doc.get("author_username", "")),
            "likes_count": 0, "comments_count": 0, "views": 0,
            "is_private": src_doc.get("is_private", False),
            "is_deleted": False,
            "compressed": "skipped",  # never re-compress an upscaled file
            "size_bytes": size,
            "upscaled_from": media_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        res = sync.media.insert_one(new_doc)
        new_id = str(res.inserted_id)
        try:
            generate_and_store_thumb(new_id, author_id, "video", new_path, "mp4")
        except Exception as e:
            logger.error(f"upscale thumb failed {new_id}: {e}")
        jset({"status": "completed", "new_media_id": new_id, "output_size": size})
        logger.info(f"upscale done {media_id} -> {new_id} ({target_h}p, {size} bytes)")
    except Exception as e:
        logger.error(f"upscale worker failed {media_id}: {e}")
        jset({"status": "failed", "error": str(e)[:200]})
    finally:
        UPSCALE_JOB["running"] = False
        for p in (src, out):
            try:
                p.unlink()
            except OSError:
                pass

@api_router.post("/admin/upscale")
async def admin_upscale(req: UpscaleReq, admin: dict = Depends(require_admin)):
    if UPSCALE_JOB.get("running"):
        raise HTTPException(status_code=409, detail="An upscale job is already running. Let it finish or stop it first.")
    try:
        m = await db.media.find_one({"_id": ObjectId(req.media_id), "is_deleted": {"$ne": True}})
    except Exception:
        m = None
    if not m:
        raise HTTPException(status_code=404, detail="Media not found")
    # Images (and photo sets) use the in-place Lanczos upscaler; videos use ffmpeg.
    if m.get("media_type") == "image" or m.get("is_set"):
        job = {"media_id": req.media_id, "source_title": m.get("title") or "Photo",
               "target": "2x", "kind": "image", "status": "queued", "cancel_requested": False,
               "created_at": datetime.now(timezone.utc).isoformat(),
               "updated_at": datetime.now(timezone.utc).isoformat()}
        res = await db.upscale_jobs.insert_one(job)
        job_id = str(res.inserted_id)
        UPSCALE_JOB["running"] = True
        asyncio.get_event_loop().run_in_executor(None, _image_upscale_worker, job_id, req.media_id)
        return {"started": True, "job_id": job_id, "kind": "image"}
    target_h = UPSCALE_TARGETS.get(req.target)
    if not target_h:
        raise HTTPException(status_code=400, detail="Invalid target resolution")
    if m.get("media_type") != "video":
        raise HTTPException(status_code=404, detail="Video not found")
    sp = m["storage_path"]
    ext = (sp.rsplit(".", 1)[-1] if "." in sp else "mp4").lower()
    job = {
        "media_id": req.media_id, "source_title": m.get("title") or "Video",
        "target": req.target, "status": "queued", "cancel_requested": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    res = await db.upscale_jobs.insert_one(job)
    job_id = str(res.inserted_id)
    UPSCALE_JOB["running"] = True
    asyncio.get_event_loop().run_in_executor(
        None, _upscale_worker, job_id, req.media_id, sp, ext, m.get("author_id", ""), target_h)
    return {"started": True, "job_id": job_id}

@api_router.get("/admin/upscale/status")
async def admin_upscale_status(staff: dict = Depends(require_staff)):
    rows = await db.upscale_jobs.find().sort("created_at", -1).limit(8).to_list(8)
    jobs = []
    for j in rows:
        jobs.append({
            "id": str(j["_id"]), "media_id": j.get("media_id"),
            "source_title": j.get("source_title"), "target": j.get("target"),
            "status": j.get("status"), "new_media_id": j.get("new_media_id"),
            "error": j.get("error"), "output_size": j.get("output_size"),
            "created_at": j.get("created_at"), "updated_at": j.get("updated_at"),
        })
    return {"jobs": jobs, "busy": UPSCALE_JOB.get("running", False)}

@api_router.post("/admin/upscale/{job_id}/cancel")
async def admin_upscale_cancel(job_id: str, admin: dict = Depends(require_admin)):
    try:
        j = await db.upscale_jobs.find_one({"_id": ObjectId(job_id)})
    except Exception:
        j = None
    if not j:
        raise HTTPException(status_code=404, detail="Job not found")
    if j.get("status") in ("completed", "cancelled", "failed"):
        return {"ok": True, "status": j.get("status")}
    stale = False
    try:
        last = datetime.fromisoformat(j.get("updated_at") or j.get("created_at"))
        stale = (datetime.now(timezone.utc) - last).total_seconds() > 180
    except Exception:
        stale = True
    new_status = "cancelled" if stale else "cancelling"
    if stale:
        UPSCALE_JOB["running"] = False
    await db.upscale_jobs.update_one({"_id": ObjectId(job_id)},
        {"$set": {"cancel_requested": True, "status": new_status,
                  "updated_at": datetime.now(timezone.utc).isoformat()}})
    return {"ok": True, "status": new_status}


# ---------------------------------------------------------------------------
# Image upscaler (on-server Lanczos + unsharp). Replaces the image IN PLACE
# (keeps the same post), handles photo sets, and powers a library-wide pass.
# ---------------------------------------------------------------------------
IMG_UPSCALE_SCALE = 2
IMG_UPSCALE_MAX_DIM = 4096  # don't blow past this on the long edge


def _upscale_one_object(author_id: str, storage_path: str, scale: int, max_dim: int):
    """Upscale a single stored image to a NEW jpeg object. Returns {path,size,w,h} or None
    if it's already large enough / can't grow."""
    local = ensure_cached(storage_path)
    img = ImageOps.exif_transpose(Image.open(local)).convert("RGB")
    w, h = img.size
    nw, nh = w * scale, h * scale
    if max(nw, nh) > max_dim:
        r = max_dim / float(max(nw, nh))
        nw, nh = int(nw * r), int(nh * r)
    nw, nh = int(nw), int(nh)
    if nw <= w:
        return None
    up = img.resize((nw, nh), Image.LANCZOS).filter(ImageFilter.UnsharpMask(radius=2, percent=120, threshold=3))
    buf = io.BytesIO()
    up.save(buf, "JPEG", quality=92, optimize=True)
    data = buf.getvalue()
    new_path = f"{APP_NAME}/uploads/{author_id or 'anon'}/{uuid.uuid4()}.jpg"
    put_object(new_path, data, "image/jpeg")
    return {"path": new_path, "size": len(data), "w": nw, "h": nh}


def _upscale_media_image(sync, media_id: str, scale: int = IMG_UPSCALE_SCALE, max_dim: int = IMG_UPSCALE_MAX_DIM):
    """Upscale an image post (or every image in a set) in place. Swaps storage to the
    new hi-res file, regenerates thumbs, deletes the originals, marks upscaled=True."""
    m = sync.media.find_one({"_id": ObjectId(media_id)})
    if not m:
        return {"error": "not found"}
    author = m.get("author_id", "")
    old_objects = []
    changed = False
    if m.get("is_set") and m.get("assets"):
        new_assets = []
        for a in m["assets"]:
            if a.get("media_type") == "image":
                r = _upscale_one_object(author, a["storage_path"], scale, max_dim)
                if r:
                    old_objects.append(a["storage_path"])
                    tp = _make_asset_thumb(author, r["path"], "image", "jpg")
                    new_assets.append({**a, "storage_path": r["path"], "content_type": "image/jpeg", "ext": "jpg", "thumb_path": tp})
                    changed = True
                    continue
            new_assets.append(a)
        if changed:
            ci = m.get("cover_index", 0)
            cover = new_assets[ci] if ci < len(new_assets) else new_assets[0]
            sync.media.update_one({"_id": m["_id"]}, {"$set": {
                "assets": new_assets, "storage_path": cover["storage_path"],
                "content_type": cover.get("content_type"), "thumb_path": cover.get("thumb_path"),
                "upscaled": True}})
    elif m.get("media_type") == "image" and m.get("storage_path"):
        r = _upscale_one_object(author, m["storage_path"], scale, max_dim)
        if r:
            old_objects.append(m["storage_path"])
            sync.media.update_one({"_id": m["_id"]}, {"$set": {
                "storage_path": r["path"], "content_type": "image/jpeg",
                "size_bytes": r["size"], "upscaled": True}})
            try:
                generate_and_store_thumb(media_id, author, "image", r["path"], "jpg")
            except Exception as e:
                logger.error(f"upscale thumb {media_id}: {e}")
            changed = True
    else:
        return {"skipped": "not an image"}
    for op in old_objects:
        delete_object(op)
        _invalidate_cache(op)
    if not changed:
        sync.media.update_one({"_id": m["_id"]}, {"$set": {"upscaled": "nogain"}})
    return {"ok": True, "changed": changed}


def _image_upscale_worker(job_id: str, media_id: str):
    sync = sync_db()
    jid = ObjectId(job_id)
    try:
        sync.upscale_jobs.update_one({"_id": jid}, {"$set": {"status": "upscaling", "updated_at": datetime.now(timezone.utc).isoformat()}})
        res = _upscale_media_image(sync, media_id)
        status = "completed" if res.get("ok") else "failed"
        sync.upscale_jobs.update_one({"_id": jid}, {"$set": {
            "status": status, "new_media_id": media_id, "result": res,
            "updated_at": datetime.now(timezone.utc).isoformat()}})
    except Exception as e:
        logger.error(f"image upscale worker failed {media_id}: {e}")
        sync.upscale_jobs.update_one({"_id": jid}, {"$set": {"status": "failed", "error": str(e)[:200]}})
    finally:
        UPSCALE_JOB["running"] = False


@api_router.post("/media/{media_id}/upscale")
async def media_upscale(media_id: str, user: dict = Depends(get_current_user)):
    """Upscale this image post in place (owner or staff). Returns the refreshed media."""
    try:
        m = await db.media.find_one({"_id": ObjectId(media_id)})
    except Exception:
        m = None
    if not m:
        raise HTTPException(status_code=404, detail="Not found")
    if m.get("author_id") != str(user["_id"]) and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Not allowed")
    if m.get("media_type") != "image" and not m.get("is_set"):
        raise HTTPException(status_code=400, detail="Only photos can be upscaled")
    res = await run_in_threadpool(_upscale_media_image, sync_db(), media_id)
    if res.get("error"):
        raise HTTPException(status_code=404, detail="Not found")
    doc = await db.media.find_one({"_id": ObjectId(media_id)})
    author = await db.users.find_one({"_id": ObjectId(doc["author_id"])}) if doc.get("author_id") else None
    out = serialize_media(doc, author=author)
    out["url"] = full_media_url(doc)
    out["upscale_result"] = res
    return out


# ---- Library-wide "upscale all photos" pass ----
IMG_UPSCALE_ALL = {"running": False, "total": 0, "done": 0, "changed": 0, "skipped": 0,
                   "failed": 0, "started_at": None, "finished_at": None, "cancel": False}


async def _run_image_upscale_all():
    IMG_UPSCALE_ALL.update({"running": True, "done": 0, "changed": 0, "skipped": 0, "failed": 0,
                            "cancel": False, "finished_at": None,
                            "started_at": datetime.now(timezone.utc).isoformat()})
    try:
        query = {"is_deleted": {"$ne": True}, "upscaled": {"$exists": False},
                 "$or": [{"media_type": "image"}, {"is_set": True}]}
        IMG_UPSCALE_ALL["total"] = await db.media.count_documents(query)
        cursor = db.media.find(query, {"_id": 1}).sort("created_at", -1)
        async for m in cursor:
            if IMG_UPSCALE_ALL["cancel"]:
                break
            try:
                res = await run_in_threadpool(_upscale_media_image, sync_db(), str(m["_id"]))
                if res.get("changed"):
                    IMG_UPSCALE_ALL["changed"] += 1
                else:
                    IMG_UPSCALE_ALL["skipped"] += 1
            except Exception as e:
                logger.error(f"upscale-all failed {m['_id']}: {e}")
                IMG_UPSCALE_ALL["failed"] += 1
            IMG_UPSCALE_ALL["done"] += 1
    except Exception as e:
        logger.error(f"image upscale-all crashed: {e}")
    finally:
        IMG_UPSCALE_ALL["running"] = False
        IMG_UPSCALE_ALL["finished_at"] = datetime.now(timezone.utc).isoformat()


@api_router.post("/admin/upscale-all/start")
async def admin_upscale_all_start(admin: dict = Depends(require_admin)):
    if IMG_UPSCALE_ALL["running"]:
        return {"started": False, "message": "An upscale pass is already running."}
    asyncio.create_task(_run_image_upscale_all())
    return {"started": True}


@api_router.get("/admin/upscale-all/status")
async def admin_upscale_all_status(staff: dict = Depends(require_staff)):
    pending = await db.media.count_documents({"is_deleted": {"$ne": True}, "upscaled": {"$exists": False},
                                              "$or": [{"media_type": "image"}, {"is_set": True}]})
    done = await db.media.count_documents({"upscaled": True})
    return {"job": IMG_UPSCALE_ALL, "pending": pending, "upscaled_total": done}


@api_router.post("/admin/upscale-all/cancel")
async def admin_upscale_all_cancel(admin: dict = Depends(require_admin)):
    IMG_UPSCALE_ALL["cancel"] = True
    return {"ok": True}


# ---- In-place video upscale + library-wide "upscale all videos" pass ----
def _upscale_video_in_place(sync, media_id: str, target_h: int):
    """Re-encode a video up to target_h (Lanczos + unsharp) and overwrite in place.
    Skips clips already >= target. Marks vupscaled so the pass is resumable."""
    m = sync.media.find_one({"_id": ObjectId(media_id)})
    if not m or m.get("media_type") != "video" or not m.get("storage_path"):
        return {"skipped": "not a video"}
    sp = m["storage_path"]
    tag = uuid.uuid4().hex
    src = UPSCALE_DIR / f"{tag}_src"
    out = UPSCALE_DIR / f"{tag}_out.mp4"
    try:
        stream_object_to_file(sp, src)
        _, height, _ = _probe_video(str(src))
        if height and height >= target_h:
            sync.media.update_one({"_id": m["_id"]}, {"$set": {"vupscaled": "skipped"}})
            return {"changed": False, "reason": f"already {height}p"}
        ff = _ffmpeg_bin()
        vf = f"scale=-2:{target_h}:flags=lanczos,unsharp=5:5:0.8:3:3:0.4"
        _run_ffmpeg(
            [ff, "-y", "-i", str(src), "-vf", vf, "-c:v", "libx264", "-preset", "medium",
             "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
             "-movflags", "+faststart", str(out)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10800)
        if not (out.exists() and out.stat().st_size > 0):
            sync.media.update_one({"_id": m["_id"]}, {"$set": {"vupscaled": "failed"}})
            return {"changed": False, "reason": "ffmpeg failed"}
        new_path = f"{APP_NAME}/uploads/{m.get('author_id', 'anon')}/{uuid.uuid4()}.mp4"
        size = out.stat().st_size
        with open(out, "rb") as f:
            put_object_stream(new_path, f, "video/mp4", size)
        old = sp
        sync.media.update_one({"_id": m["_id"]}, {"$set": {
            "storage_path": new_path, "content_type": "video/mp4", "size_bytes": size,
            "compressed": "skipped", "vupscaled": True}})
        try:
            generate_and_store_thumb(media_id, m.get("author_id", ""), "video", new_path, "mp4")
        except Exception as e:
            logger.error(f"video upscale thumb {media_id}: {e}")
        delete_object(old)
        _invalidate_cache(old)
        return {"changed": True, "target": target_h}
    except Exception as e:
        logger.error(f"video upscale in place failed {media_id}: {e}")
        sync.media.update_one({"_id": m["_id"]}, {"$set": {"vupscaled": "failed"}})
        return {"changed": False, "error": str(e)[:200]}
    finally:
        for p in (src, out):
            try:
                p.unlink()
            except OSError:
                pass


VID_UPSCALE_ALL = {"running": False, "total": 0, "done": 0, "changed": 0, "skipped": 0,
                   "failed": 0, "target": 1080, "started_at": None, "finished_at": None,
                   "cancel": False, "current": None}


async def _run_video_upscale_all(target_h: int):
    VID_UPSCALE_ALL.update({"running": True, "done": 0, "changed": 0, "skipped": 0, "failed": 0,
                            "cancel": False, "finished_at": None, "target": target_h,
                            "started_at": datetime.now(timezone.utc).isoformat()})
    try:
        query = {"is_deleted": {"$ne": True}, "media_type": "video", "vupscaled": {"$exists": False}}
        VID_UPSCALE_ALL["total"] = await db.media.count_documents(query)
        cursor = db.media.find(query, {"_id": 1}).sort("created_at", -1)
        async for m in cursor:
            if VID_UPSCALE_ALL["cancel"]:
                break
            VID_UPSCALE_ALL["current"] = str(m["_id"])
            try:
                res = await run_in_threadpool(_upscale_video_in_place, sync_db(), str(m["_id"]), target_h)
                if res.get("changed"):
                    VID_UPSCALE_ALL["changed"] += 1
                elif res.get("error") or res.get("reason") == "ffmpeg failed":
                    VID_UPSCALE_ALL["failed"] += 1
                else:
                    VID_UPSCALE_ALL["skipped"] += 1
            except Exception as e:
                logger.error(f"video upscale-all failed {m['_id']}: {e}")
                VID_UPSCALE_ALL["failed"] += 1
            VID_UPSCALE_ALL["done"] += 1
    except Exception as e:
        logger.error(f"video upscale-all crashed: {e}")
    finally:
        VID_UPSCALE_ALL["running"] = False
        VID_UPSCALE_ALL["current"] = None
        VID_UPSCALE_ALL["finished_at"] = datetime.now(timezone.utc).isoformat()


@api_router.post("/admin/video-upscale-all/start")
async def admin_video_upscale_all_start(admin: dict = Depends(require_admin), target: str = "1080p"):
    if VID_UPSCALE_ALL["running"]:
        return {"started": False, "message": "A video upscale pass is already running."}
    target_h = UPSCALE_TARGETS.get(target, 1080)
    asyncio.create_task(_run_video_upscale_all(target_h))
    return {"started": True, "target": target}


@api_router.get("/admin/video-upscale-all/status")
async def admin_video_upscale_all_status(staff: dict = Depends(require_staff)):
    pending = await db.media.count_documents({"is_deleted": {"$ne": True}, "media_type": "video", "vupscaled": {"$exists": False}})
    done = await db.media.count_documents({"vupscaled": True})
    return {"job": VID_UPSCALE_ALL, "pending": pending, "upscaled_total": done}


@api_router.post("/admin/video-upscale-all/cancel")
async def admin_video_upscale_all_cancel(admin: dict = Depends(require_admin)):
    VID_UPSCALE_ALL["cancel"] = True
    return {"ok": True}


@api_router.get("/site-theme")
async def get_site_theme():
    s = await db.site_settings.find_one({"_id": "theme"}) or {}
    return {"glow_color": s.get("glow_color", "#00E5FF"), "holiday": s.get("holiday", "auto"),
            "glow_intensity": s.get("glow_intensity", 100), "greeting": s.get("greeting", True),
            "particles": s.get("particles", "normal"), "grain": s.get("grain", False)}


_HOLIDAYS = {"auto", "none", "winter", "spring", "summer", "new_year", "valentines", "st_patricks", "pride", "july4", "halloween", "thanksgiving", "christmas"}

class SiteThemeReq(BaseModel):
    glow_color: str = "#00E5FF"
    holiday: str = "auto"
    glow_intensity: int = 100
    greeting: bool = True
    particles: str = "normal"
    grain: bool = False


@api_router.put("/admin/site-theme")
async def set_site_theme(req: SiteThemeReq, admin: dict = Depends(require_admin)):
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", req.glow_color or "") or req.holiday not in _HOLIDAYS:
        raise HTTPException(status_code=400, detail="Invalid colour or holiday")
    await db.site_settings.update_one({"_id": "theme"}, {"$set": {
        "glow_color": req.glow_color, "holiday": req.holiday, "glow_intensity": max(0, min(req.glow_intensity, 150)),
        "greeting": req.greeting, "particles": req.particles if req.particles in ("off", "low", "normal", "high") else "normal",
        "grain": req.grain, "updated_at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
    return {"ok": True}


@api_router.get("/announcement")
async def get_announcement():
    """Public: the scrolling site-wide announcement bar config."""
    s = await db.site_settings.find_one({"_id": "announcement"})
    if not s:
        return {"enabled": False, "text": "", "speed": 30, "color": "#0066FF"}
    return {"enabled": bool(s.get("enabled")), "text": s.get("text", ""),
            "speed": int(s.get("speed", 30)), "color": s.get("color", "#0066FF")}


class AnnouncementReq(BaseModel):
    enabled: bool = False
    text: str = ""
    speed: int = 30
    color: str = "#0066FF"


@api_router.put("/admin/announcement")
async def set_announcement(req: AnnouncementReq, admin: dict = Depends(require_admin)):
    speed = max(5, min(req.speed, 120))
    await db.site_settings.update_one({"_id": "announcement"}, {"$set": {
        "enabled": bool(req.enabled), "text": req.text.strip()[:400], "speed": speed,
        "color": req.color or "#0066FF", "updated_at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
    return {"ok": True}


@api_router.get("/admin/users")
async def admin_users(staff: dict = Depends(require_staff), q: Optional[str] = None,
                      role: Optional[str] = None, limit: int = 500):
    query = {}
    if role in ("user", "moderator", "admin"):
        query["role"] = role
    if q:
        rx = {"$regex": q, "$options": "i"}
        query["$or"] = [{"username": rx}, {"email": rx}, {"display_name": rx}]
    users = await db.users.find(query).sort([("created_at", -1)]).limit(limit).to_list(limit)
    out = []
    for u in users:
        p = public_user(u)
        uid = str(u["_id"])
        p["media_count"] = await db.media.count_documents({"author_id": uid, "is_deleted": {"$ne": True}})
        p["followers"] = await db.follows.count_documents({"following_id": uid})
        p["following"] = await db.follows.count_documents({"follower_id": uid})
        p["comments_count"] = await db.comments.count_documents({"user_id": uid})
        agg = await db.media.aggregate([
            {"$match": {"author_id": uid, "is_deleted": {"$ne": True}}},
            {"$group": {"_id": None, "likes": {"$sum": {"$ifNull": ["$likes_count", 0]}},
                        "views": {"$sum": {"$ifNull": ["$views", 0]}}}},
        ]).to_list(1)
        p["likes_received"] = int(agg[0]["likes"]) if agg else 0
        p["views_received"] = int(agg[0]["views"]) if agg else 0
        last = await db.media.find({"author_id": uid}).sort([("created_at", -1)]).limit(1).to_list(1)
        p["last_post_at"] = last[0].get("created_at") if last else None
        p["last_active"] = u.get("last_active") or p["last_post_at"]
        p["has_password"] = bool(u.get("password_hash"))
        p["oauth"] = "google" if u.get("google_sub") else ("discord" if u.get("discord_id") else None)
        out.append(p)
    return out

@api_router.put("/admin/users/{user_id}/role")
async def admin_set_role(user_id: str, req: RoleReq, admin: dict = Depends(require_admin)):
    if req.role not in ("user", "moderator", "admin"):
        raise HTTPException(status_code=400, detail="Invalid role")
    if user_id == str(admin["_id"]) and req.role != "admin":
        raise HTTPException(status_code=400, detail="You cannot demote yourself")
    try:
        oid = ObjectId(user_id)
    except Exception:
        raise HTTPException(status_code=404, detail="User not found")
    target = await db.users.find_one({"_id": oid})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    await db.users.update_one({"_id": oid}, {"$set": {"role": req.role}})
    fresh = await db.users.find_one({"_id": oid})
    return public_user(fresh)

@api_router.post("/admin/users/{user_id}/verified")
async def admin_set_verified(user_id: str, req: BoolReq, admin: dict = Depends(require_admin)):
    if not ObjectId.is_valid(user_id):
        raise HTTPException(status_code=404, detail="User not found")
    res = await db.users.update_one({"_id": ObjectId(user_id)}, {"$set": {"verified": req.value}})
    if not res.matched_count:
        raise HTTPException(status_code=404, detail="User not found")
    fresh = await db.users.find_one({"_id": ObjectId(user_id)})
    return public_user(fresh)

class VerifyRequestReq(BaseModel):
    reason: str = Field(max_length=1000)
    links: Optional[str] = Field(default="", max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason_len(cls, v):
        v = v.strip()
        if len(v) < 10:
            raise ValueError("Tell us a bit more (at least 10 characters)")
        return v

class VerifyDecisionReq(BaseModel):
    approve: bool
    note: Optional[str] = Field(default="", max_length=500)

def _serialize_vreq(r: dict) -> dict:
    return {"id": str(r["_id"]), "user_id": r["user_id"], "username": r.get("username"),
            "display_name": r.get("display_name"), "avatar_url": r.get("avatar_url"),
            "reason": r.get("reason", ""), "links": r.get("links", ""), "status": r.get("status"),
            "note": r.get("note", ""), "created_at": r.get("created_at"), "reviewed_at": r.get("reviewed_at")}

@api_router.get("/verification/me")
async def my_verification(user: dict = Depends(get_current_user)):
    r = await db.verification_requests.find_one({"user_id": str(user["_id"])}, sort=[("created_at", -1)])
    return {"verified": is_verified(user), "request": _serialize_vreq(r) if r else None}

@api_router.post("/verification/request")
async def request_verification(req: VerifyRequestReq, user: dict = Depends(get_current_user)):
    if is_verified(user):
        raise HTTPException(status_code=400, detail="You're already verified")
    uid = str(user["_id"])
    if await db.verification_requests.find_one({"user_id": uid, "status": "pending"}):
        raise HTTPException(status_code=400, detail="You already have a request under review")
    doc = {"user_id": uid, "username": user["username"],
           "display_name": user.get("display_name") or user["username"], "avatar_url": user.get("avatar_url"),
           "reason": req.reason.strip(), "links": (req.links or "").strip(), "status": "pending",
           "created_at": datetime.now(timezone.utc).isoformat()}
    res = await db.verification_requests.insert_one(doc)
    doc["_id"] = res.inserted_id
    return _serialize_vreq(doc)

@api_router.get("/admin/verification-requests")
async def admin_verification_requests(status: str = "pending", admin: dict = Depends(require_admin)):
    query = {"status": status} if status in ("pending", "approved", "denied") else {}
    rows = await db.verification_requests.find(query).sort([("created_at", -1)]).limit(200).to_list(200)
    out = [_serialize_vreq(r) for r in rows]
    uids = [ObjectId(o["user_id"]) for o in out if ObjectId.is_valid(o["user_id"])]
    users = {str(u["_id"]): u for u in await db.users.find({"_id": {"$in": uids}}).to_list(len(uids) or 1)}
    for o in out:
        u = users.get(o["user_id"])
        if u:
            o["avatar_url"] = u.get("avatar_url")
            o["display_name"] = u.get("display_name") or u.get("username")
            o["username"] = u.get("username")
            o["media_count"] = await db.media.count_documents({"author_id": o["user_id"], "is_deleted": {"$ne": True}})
    return out

@api_router.post("/admin/verification-requests/{req_id}/decision")
async def admin_verification_decision(req_id: str, req: VerifyDecisionReq, admin: dict = Depends(require_admin)):
    if not ObjectId.is_valid(req_id):
        raise HTTPException(status_code=404, detail="Request not found")
    r = await db.verification_requests.find_one({"_id": ObjectId(req_id)})
    if not r:
        raise HTTPException(status_code=404, detail="Request not found")
    if r.get("status") != "pending":
        raise HTTPException(status_code=400, detail="This request was already reviewed")
    status = "approved" if req.approve else "denied"
    await db.verification_requests.update_one({"_id": r["_id"]}, {"$set": {
        "status": status, "note": (req.note or "").strip(), "reviewed_by": str(admin["_id"]),
        "reviewed_at": datetime.now(timezone.utc).isoformat()}})
    if req.approve and ObjectId.is_valid(r["user_id"]):
        await db.users.update_one({"_id": ObjectId(r["user_id"])}, {"$set": {"verified": True}})
    msg = "approved your verification request — welcome, verified archivist" if req.approve else "reviewed your verification request — not approved this time"
    await create_notification(r["user_id"], "verification", admin, text=msg)
    fresh = await db.verification_requests.find_one({"_id": r["_id"]})
    return _serialize_vreq(fresh)

@api_router.post("/admin/users/{user_id}/ban")
async def admin_ban(user_id: str, req: BoolReq, admin: dict = Depends(require_admin)):
    if user_id == str(admin["_id"]):
        raise HTTPException(status_code=400, detail="You cannot ban yourself")
    try:
        oid = ObjectId(user_id)
    except Exception:
        raise HTTPException(status_code=404, detail="User not found")
    target = await db.users.find_one({"_id": oid})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    await db.users.update_one({"_id": oid}, {"$set": {"banned": req.value}})
    return {"ok": True, "banned": req.value}

@api_router.delete("/admin/users/{user_id}/media")
async def admin_purge_user_media(user_id: str, admin: dict = Depends(require_admin)):
    res = await db.media.update_many({"author_id": user_id}, {"$set": {"is_deleted": True}})
    return {"ok": True, "removed": res.modified_count}

def _create_backfill_job(kind: str, total: int, mode: str = "fast") -> str:
    job_id = uuid.uuid4().hex
    sync_db().backfill_jobs.insert_one({
        "job_id": job_id, "kind": kind, "total": total, "processed": 0, "failed": 0,
        "skipped": [], "mode": mode,
        "status": "running" if total > 0 else "done",
        "created_at": datetime.now(timezone.utc), "updated_at": datetime.now(timezone.utc),
    })
    return job_id

BACKFILL_MAX_RETRY_ROUNDS = 12
_PERM = "PERM:"

def _ai_reason(e: Exception) -> str:
    s = str(e)
    low = s.lower()
    if "per day" in low or "free_tier" in low or "free tier" in low:
        return "Gemini free-tier daily limit reached — enable billing on your Gemini key"
    if "429" in low or "resource_exhausted" in low or "quota" in low:
        return "Gemini rate limit / quota reached"
    if "timeout" in low or "deadline" in low:
        return "Gemini timed out"
    if any(k in low for k in ("503", "500", "502", "504", "unavailable", "overloaded")):
        return "Gemini temporarily unavailable"
    if "api key" in low or "permission" in low or "403" in low or "401" in low:
        return "Gemini key rejected — check GEMINI_API_KEY"
    if "nosuchkey" in low or "404" in low or "not found" in low:
        return _PERM + "original file missing in storage"
    if "cannot identify image" in low or "unidentifiedimage" in low:
        return _PERM + "unsupported or corrupt image file"
    return s[:200] or "processing failed"

def _job_cancelled(sync, job_id: str) -> bool:
    j = sync.backfill_jobs.find_one({"job_id": job_id}, {"cancel": 1})
    return bool(j and j.get("cancel"))

def _run_backfill(job_id: str, payload: list, worker, max_workers: int = 3, pace_seconds: float = 0.0, auto_retry: bool = False):
    """Run worker(item) -> True | reason over payload with live progress. With auto_retry,
    transient failures are re-tried in rounds (growing delay) until they succeed, a permanent
    reason appears, the round cap is reached, or an admin presses Stop (cancel flag)."""
    from concurrent.futures import ThreadPoolExecutor
    import threading
    import time as _t
    sync = sync_db()
    lock = threading.Lock()
    retry_q = []
    hint = {"wait": 0}

    def attempt(m):
        try:
            r = worker(m)
            if r is True:
                return True, ""
            return False, str(r) if r else "processing failed"
        except Exception as e:
            logger.error(f"Backfill item failed {m.get('id')}: {e}")
            mm = re.search(r"retry in (?:(\d+)h)?(?:(\d+)m)?([\d.]+)?s", str(e))
            if mm:
                secs = int(mm.group(1) or 0) * 3600 + int(mm.group(2) or 0) * 60 + float(mm.group(3) or 0)
                hint["wait"] = max(hint["wait"], min(int(secs) + 15, 3 * 3600))
            return False, _ai_reason(e)

    def one(m, rnd):
        if _job_cancelled(sync, job_id):
            return
        ok, reason = attempt(m)
        permanent = reason.startswith(_PERM)
        reason = reason[len(_PERM):] if permanent else reason
        now = datetime.now(timezone.utc)
        if rnd == 0:
            upd = {"$inc": {"processed": 1, "failed": 0 if ok else 1}, "$set": {"updated_at": now}}
            if not ok:
                upd["$push"] = {"skipped": {"id": m["id"], "title": m.get("title") or "Untitled",
                                            "media_type": m.get("media_type", "image"), "reason": reason,
                                            "attempts": 1, "permanent": permanent}}
            sync.backfill_jobs.update_one({"job_id": job_id}, upd)
        elif ok:
            sync.backfill_jobs.update_one({"job_id": job_id}, {
                "$inc": {"failed": -1, "recovered": 1}, "$pull": {"skipped": {"id": m["id"]}},
                "$set": {"updated_at": now}})
        else:
            sync.backfill_jobs.update_one({"job_id": job_id, "skipped.id": m["id"]}, {
                "$set": {"skipped.$.reason": reason, "skipped.$.permanent": permanent, "updated_at": now},
                "$inc": {"skipped.$.attempts": 1}})
        if not ok and not permanent:
            with lock:
                retry_q.append(m)

    def run_pass(items, rnd, workers, pace):
        if pace > 0 or workers <= 1:
            for m in items:
                if _job_cancelled(sync, job_id):
                    return
                one(m, rnd)
                if pace > 0:
                    _t.sleep(pace)
        else:
            with ThreadPoolExecutor(max_workers=workers) as ex:
                list(ex.map(lambda m: one(m, rnd), items))

    try:
        run_pass(payload, 0, max_workers, pace_seconds)
        rnd = 1
        while auto_retry and retry_q and rnd <= BACKFILL_MAX_RETRY_ROUNDS and not _job_cancelled(sync, job_id):
            wait = max(min(30 * rnd, 600), hint["wait"])
            hint["wait"] = 0
            sync.backfill_jobs.update_one({"job_id": job_id}, {"$set": {
                "status": "retrying", "retry_round": rnd, "retry_pending": len(retry_q),
                "next_retry_at": (datetime.now(timezone.utc) + timedelta(seconds=wait)).isoformat()}})
            for _ in range(int(wait // 3)):
                if _job_cancelled(sync, job_id):
                    break
                _t.sleep(3)
            if _job_cancelled(sync, job_id):
                break
            items = list(retry_q)
            retry_q.clear()
            sync.backfill_jobs.update_one({"job_id": job_id}, {"$set": {"status": "running", "retry_pending": len(items)}})
            run_pass(items, rnd, 1, max(pace_seconds, 2.0))
            rnd += 1
    finally:
        final = "stopped" if _job_cancelled(sync, job_id) else "done"
        sync.backfill_jobs.update_one(
            {"job_id": job_id},
            {"$set": {"status": final, "retry_pending": 0, "updated_at": datetime.now(timezone.utc)}},
        )

def _thumb_worker(m):
    if not object_exists(m["storage_path"]):
        return "original file missing in storage"
    ext = m["storage_path"].rsplit(".", 1)[-1].lower()
    if generate_and_store_thumb(m["id"], m["author_id"], m.get("media_type", "image"),
                                m["storage_path"], ext):
        return True
    return "could not generate a thumbnail (unreadable file)"

def _ai_worker(m):
    if not object_exists(m["storage_path"]):
        return "original file missing in storage"
    ext = m["storage_path"].rsplit(".", 1)[-1].lower()
    if not _ai_ready():
        return "No AI key set (OPENAI_API_KEY / GEMINI_API_KEY)"
    res = analyze_media_ai(m["id"], m["storage_path"], m.get("media_type", "image"), ext, raise_errors=True)
    if res is False:
        return _PERM + "could not read a frame (unreadable or unsupported file)"
    return True

def _ai_retag_worker(m):
    """Batch Backfill: for videos always rebuild the thumbnail with the content-frame
    picker (so title-slide covers are replaced), then re-run AI tagging for every file."""
    if not object_exists(m["storage_path"]):
        return _PERM + "original file missing in storage"
    ext = m["storage_path"].rsplit(".", 1)[-1].lower()
    if m.get("media_type") == "video":
        try:
            generate_and_store_thumb(m["id"], m.get("author_id"), "video", m["storage_path"], ext)
        except Exception as e:
            logger.warning(f"retag thumb rebuild failed for {m['id']}: {e}")
    if not _ai_ready():
        return "No AI key set (OPENAI_API_KEY / GEMINI_API_KEY)"
    res = analyze_media_ai(m["id"], m["storage_path"], m.get("media_type", "image"), ext, raise_errors=True)
    if res is False:
        return _PERM + "could not read a frame (unreadable or unsupported file)"
    return True

def _ai_data_worker(m):
    """One file, everything: thumbnail (if missing) + AI tags/title/description/category
    (if not yet analyzed or still generically titled). A thumbnail failure never blocks
    the AI pass; the file only counts as failed if the AI pass fails."""
    if not object_exists(m["storage_path"]):
        return _PERM + "original file missing in storage"
    ext = m["storage_path"].rsplit(".", 1)[-1].lower()
    if not m.get("thumb_path"):
        try:
            generate_and_store_thumb(m["id"], m.get("author_id"), m.get("media_type", "image"), m["storage_path"], ext)
        except Exception as e:
            logger.warning(f"thumb during data-config failed for {m['id']}: {e}")
    need_ai = (not m.get("ai_analyzed")) or _is_generic_title(m.get("title", ""))
    if need_ai:
        if not _ai_ready():
            return "No AI key set (OPENAI_API_KEY / GEMINI_API_KEY)"
        res = analyze_media_ai(m["id"], m["storage_path"], m.get("media_type", "image"), ext, raise_errors=True)
        if res is False:
            return _PERM + "could not read a frame (unreadable or unsupported file)"
    return True

_BACKFILL_PROJ = {"storage_path": 1, "title": 1, "media_type": 1, "author_id": 1, "thumb_path": 1, "ai_analyzed": 1}

def _fetch_and_backfill(job_id: str, query: dict, worker, limit: int, workers: int, pace: float, auto_retry: bool = False):
    """Runs in the background: query with a lightweight projection, then process.
    Keeps the triggering HTTP request instant so large libraries never hit a proxy
    (Cloudflare) timeout while loading thousands of full documents."""
    sync = sync_db()
    docs = list(sync.media.find(query, _BACKFILL_PROJ).sort("_id", -1).limit(limit))
    payload = [{"id": str(m["_id"]), "author_id": m.get("author_id"),
                "storage_path": m["storage_path"], "title": m.get("title"),
                "thumb_path": m.get("thumb_path"), "ai_analyzed": m.get("ai_analyzed"),
                "media_type": m.get("media_type", "image")} for m in docs]
    if not payload:
        sync.backfill_jobs.update_one({"job_id": job_id}, {"$set": {"status": "done", "total": 0}})
        return
    sync.backfill_jobs.update_one({"job_id": job_id}, {"$set": {"total": len(payload)}})
    _run_backfill(job_id, payload, worker, workers, pace, auto_retry)

@api_router.post("/admin/backfill-stop/{job_id}")
async def admin_backfill_stop(job_id: str, staff: dict = Depends(require_staff)):
    res = await db.backfill_jobs.update_one({"job_id": job_id}, {"$set": {"cancel": True}})
    if not res.matched_count:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"ok": True}

@api_router.get("/admin/backfill-active")
async def admin_backfill_active(staff: dict = Depends(require_staff)):
    rows = await db.backfill_jobs.find(
        {"status": {"$in": ["running", "retrying"]}, "cancel": {"$ne": True}},
        {"_id": 0, "job_id": 1, "kind": 1}).sort([("created_at", -1)]).limit(10).to_list(10)
    return rows

@api_router.get("/admin/backfill-status/{job_id}")
async def admin_backfill_status(job_id: str, staff: dict = Depends(require_staff)):
    j = await db.backfill_jobs.find_one({"job_id": job_id}, {"_id": 0})
    if not j:
        raise HTTPException(status_code=404, detail="Job not found")
    for k in ("created_at", "updated_at"):
        if isinstance(j.get(k), datetime):
            j[k] = j[k].isoformat()
    return j

@api_router.get("/admin/data-config-missing")
async def admin_data_config_missing(staff: dict = Depends(require_staff)):
    q = {"is_deleted": {"$ne": True}, "$or": [{"thumb_path": {"$exists": False}}, {"ai_analyzed": {"$ne": True}}]}
    total = await db.media.count_documents({"is_deleted": {"$ne": True}})
    missing = await db.media.count_documents(q)
    return {"missing": missing, "total": total}

@api_router.post("/admin/backfill-data-config")
async def admin_backfill_data_config(staff: dict = Depends(require_staff), limit: int = 100000, force: bool = False):
    """AI Data Config: fill names, thumbnails, descriptions and tags for every file that
    needs it — strictly ONE file at a time so the Gemini key is never overloaded, and it
    keeps auto-retrying transient failures until the whole library is done (or you Stop it).
    force=True re-processes the entire library."""
    q = {"is_deleted": {"$ne": True}}
    if not force:
        q["$or"] = [{"thumb_path": {"$exists": False}}, {"ai_analyzed": {"$ne": True}}]
    total = min(await db.media.count_documents(q), limit)
    job_id = _create_backfill_job("data-config", total, "sequential")
    if total:
        # workers=1 + pacing = strictly sequential, one file at a time; auto_retry keeps
        # going until everything that can be processed is done.
        threading.Thread(target=_fetch_and_backfill, args=(job_id, q, _ai_data_worker, limit, 1, 2.0, True), daemon=True).start()
    return {"ok": True, "queued": total, "job_id": job_id}

@api_router.post("/admin/backfill-retag")
async def admin_backfill_retag(staff: dict = Depends(require_staff), limit: int = 100000):
    """Batch Backfill: re-run AI tagging on the ENTIRE library AND rebuild every video
    cover from a real content frame. One file at a time, auto-retries, safe to leave running."""
    q = {"is_deleted": {"$ne": True}}
    total = min(await db.media.count_documents(q), limit)
    job_id = _create_backfill_job("ai-retag", total, "sequential")
    if total:
        threading.Thread(target=_fetch_and_backfill,
                         args=(job_id, q, _ai_retag_worker, limit, 1, 2.0, True), daemon=True).start()
    return {"ok": True, "queued": total, "job_id": job_id}

@api_router.get("/admin/ai-usage")
async def admin_ai_usage(staff: dict = Depends(require_staff)):
    """Estimated AI spend readout. Token counts are estimates (vision APIs don't return
    exact image-token usage), so treat the dollar figures as close approximations."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    since = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
    rows = await db.ai_usage.find({}, {"_id": 0}).to_list(5000)
    def agg(sel):
        c = sum(r.get("calls", 0) for r in sel)
        cost = sum(r.get("est_cost_usd", 0) for r in sel)
        return {"calls": c, "est_cost_usd": round(cost, 4)}
    by_model = {}
    for r in rows:
        m = by_model.setdefault(r["model"], {"calls": 0, "est_cost_usd": 0.0})
        m["calls"] += r.get("calls", 0)
        m["est_cost_usd"] = round(m["est_cost_usd"] + r.get("est_cost_usd", 0), 4)
    return {
        "active_model": _ai_active_model(),
        "all_time": agg(rows),
        "today": agg([r for r in rows if r.get("day") == today]),
        "last_30_days": agg([r for r in rows if r.get("day", "") >= since]),
        "by_model": by_model,
    }

@api_router.post("/admin/backfill-thumbnails")
async def admin_backfill_thumbs(background_tasks: BackgroundTasks, staff: dict = Depends(require_staff), limit: int = 500, pace: bool = False):
    q = {"is_deleted": {"$ne": True}, "thumb_path": {"$exists": False}}
    total = min(await db.media.count_documents(q), limit)
    job_id = _create_backfill_job("thumbnails", total, "overnight" if pace else "fast")
    if total:
        workers = 1 if pace else 5
        background_tasks.add_task(_fetch_and_backfill, job_id, q, _thumb_worker, limit, workers, 1.0 if pace else 0.0)
    return {"ok": True, "queued": total, "job_id": job_id}

@api_router.get("/admin/thumbnails-missing")
async def admin_thumbs_missing(staff: dict = Depends(require_staff)):
    count = await db.media.count_documents({"is_deleted": {"$ne": True}, "thumb_path": {"$exists": False}})
    return {"missing": count}

@api_router.post("/admin/backfill-ai")
async def admin_backfill_ai(background_tasks: BackgroundTasks, staff: dict = Depends(require_staff), limit: int = 5000, pace: bool = False, force: bool = False):
    """Run AI auto-tagging/descriptions. By default only covers media not yet analyzed;
    with force=True it RE-runs on the entire library (e.g. after improving the tag model)."""
    q = {"is_deleted": {"$ne": True}}
    if not force:
        q["ai_analyzed"] = {"$ne": True}
    total = min(await db.media.count_documents(q), limit)
    job_id = _create_backfill_job("ai-retag" if force else "ai", total, "overnight" if pace else "fast")
    if total:
        workers = 1 if pace else 2
        threading.Thread(target=_fetch_and_backfill, args=(job_id, q, _ai_worker, limit, workers, 2.0 if pace else 0.0, True), daemon=True).start()
    return {"ok": True, "queued": total, "job_id": job_id}

@api_router.get("/admin/ai-missing")
async def admin_ai_missing(staff: dict = Depends(require_staff)):
    total = await db.media.count_documents({"is_deleted": {"$ne": True}})
    missing = await db.media.count_documents({"is_deleted": {"$ne": True}, "ai_analyzed": {"$ne": True}})
    return {"missing": missing, "total": total}

@api_router.get("/admin/generic-titles-count")
async def admin_generic_titles_count(staff: dict = Depends(require_staff)):
    count = 0
    async for d in db.media.find({"is_deleted": {"$ne": True}}, {"title": 1}):
        if _is_generic_title(d.get("title", "")):
            count += 1
    return {"missing": count}

@api_router.post("/admin/backfill-titles")
async def admin_backfill_titles(background_tasks: BackgroundTasks, staff: dict = Depends(require_staff), limit: int = 2000, pace: bool = False):
    """Generate AI titles for media whose current title looks generic / system-given
    (IMG_1234, VID_0001, DSC..., 'Imported media', mostly-numeric, hex/uuid, etc.). Newest first."""
    payload = []
    async for m in db.media.find({"is_deleted": {"$ne": True}}, {"title": 1, "storage_path": 1, "media_type": 1}).sort("_id", -1):
        if m.get("storage_path") and _is_generic_title(m.get("title", "")):
            payload.append({"id": str(m["_id"]), "storage_path": m["storage_path"], "title": m.get("title"),
                            "media_type": m.get("media_type", "image")})
            if len(payload) >= limit:
                break
    job_id = _create_backfill_job("titles", len(payload), "overnight" if pace else "fast")
    if payload:
        workers = 1 if pace else 2
        threading.Thread(target=_run_backfill, args=(job_id, payload, _ai_worker, workers, 2.0 if pace else 0.0, True), daemon=True).start()
    return {"ok": True, "queued": len(payload), "job_id": job_id}

# ---------------------------------------------------------------------------
# Duplicate file cleanup: content-hash scan, review, manual delete
# ---------------------------------------------------------------------------
def _file_sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

@api_router.get("/admin/duplicates/status")
async def admin_dup_status(staff: dict = Depends(require_staff)):
    total = await db.media.count_documents({"is_deleted": {"$ne": True}})
    hashed = await db.media.count_documents({"is_deleted": {"$ne": True}, "file_hash": {"$exists": True}})
    return {"total": total, "hashed": hashed, "pending": total - hashed}

@api_router.post("/admin/duplicates/scan")
async def admin_dup_scan(background_tasks: BackgroundTasks, staff: dict = Depends(require_staff), limit: int = 1000):
    """Fingerprint (SHA-256) media that hasn't been hashed yet, so exact-duplicate
    files can be grouped. Runs in the background; poll /admin/duplicates/status."""
    items = await db.media.find(
        {"is_deleted": {"$ne": True}, "file_hash": {"$exists": False}}, {"storage_path": 1}
    ).limit(limit).to_list(limit)
    payload = [{"id": str(m["_id"]), "storage_path": m["storage_path"]} for m in items]
    background_tasks.add_task(_dup_hash_job, payload)
    return {"ok": True, "queued": len(payload)}

def _dup_hash_job(payload):
    sync = sync_db()
    for m in payload:
        try:
            local = ensure_cached(m["storage_path"])
            digest = _file_sha256(local)
            size = os.path.getsize(local)
            sync.media.update_one({"_id": ObjectId(m["id"])}, {"$set": {"file_hash": digest, "file_size": size}})
        except Exception as e:
            logger.error(f"Duplicate hash failed for {m.get('id')}: {e}")

@api_router.get("/admin/duplicates")
async def admin_duplicates(staff: dict = Depends(require_staff)):
    """Return groups of media that share an identical file fingerprint (>1 each).
    Within a group the oldest item is flagged is_original (suggested keeper)."""
    pipeline = [
        {"$match": {"is_deleted": {"$ne": True}, "file_hash": {"$exists": True}}},
        {"$group": {"_id": "$file_hash", "ids": {"$push": "$_id"}, "count": {"$sum": 1}}},
        {"$match": {"count": {"$gt": 1}}},
        {"$sort": {"count": -1}},
    ]
    groups = await db.media.aggregate(pipeline).to_list(500)
    out = []
    for g in groups:
        docs = await db.media.find({"_id": {"$in": g["ids"]}, "is_deleted": {"$ne": True}}).to_list(200)
        docs.sort(key=lambda d: d.get("created_at", "") or "")
        items = []
        for i, d in enumerate(docs):
            items.append({
                "id": str(d["_id"]),
                "title": d.get("title", ""),
                "author_username": d.get("author_username", ""),
                "media_type": d.get("media_type", "image"),
                "url": media_url(d["storage_path"]) if d.get("storage_path") else None,
                "thumb_url": media_url(d["thumb_path"]) if d.get("thumb_path") else None,
                "created_at": d.get("created_at"),
                "size": d.get("file_size"),
                "views": d.get("views", 0),
                "likes_count": d.get("likes_count", 0),
                "is_original": i == 0,
            })
        if len(items) > 1:
            out.append({"hash": g["_id"], "count": len(items), "items": items})
    return {"groups": out}

# ---------------------------------------------------------------------------
# Chat / Messaging (DMs + groups)
# ---------------------------------------------------------------------------
class CreateConvReq(BaseModel):
    type: str = "dm"           # 'dm' | 'group'
    member_ids: List[str] = []
    name: Optional[str] = None

class SendMessageReq(BaseModel):
    text: str = Field(min_length=1, max_length=4000)

class AddMembersReq(BaseModel):
    user_ids: List[str]

async def _user_brief(uid: str) -> dict:
    try:
        u = await db.users.find_one({"_id": ObjectId(uid)})
    except Exception:
        return {"id": uid, "username": "unknown", "display_name": "Unknown", "avatar_url": None}
    if not u:
        return {"id": uid, "username": "unknown", "display_name": "Unknown", "avatar_url": None}
    return {"id": str(u["_id"]), "username": u["username"],
            "display_name": u.get("display_name") or u["username"], "avatar_url": u.get("avatar_url")}

async def serialize_conversation(conv: dict, me_id: str) -> dict:
    members = [await _user_brief(uid) for uid in conv.get("member_ids", [])]
    others = [m for m in members if m["id"] != me_id]
    if conv.get("type") == "group":
        title = conv.get("name") or "Group"
        avatar = conv.get("avatar_url")
    else:
        title = others[0]["display_name"] if others else "Conversation"
        avatar = others[0]["avatar_url"] if others else None
    read = await db.conv_reads.find_one({"conversation_id": str(conv["_id"]), "user_id": me_id})
    last_read = read["last_read_at"] if read else "1970-01-01T00:00:00+00:00"
    unread = await db.messages.count_documents({
        "conversation_id": str(conv["_id"]),
        "created_at": {"$gt": last_read},
        "sender_id": {"$ne": me_id},
    })
    return {
        "id": str(conv["_id"]),
        "type": conv.get("type", "dm"),
        "title": title,
        "avatar_url": avatar,
        "members": members,
        "member_count": len(members),
        "created_by": conv.get("created_by"),
        "last_message_preview": conv.get("last_message_preview", ""),
        "last_message_at": conv.get("last_message_at", conv.get("created_at")),
        "unread": unread,
    }

def serialize_message(m: dict) -> dict:
    out = {
        "id": str(m["_id"]),
        "conversation_id": m["conversation_id"],
        "sender_id": m["sender_id"],
        "sender_username": m.get("sender_username"),
        "sender_avatar": m.get("sender_avatar"),
        "text": m.get("text", ""),
        "attachment_url": (f"/api/chat-files/{m['attachment_path']}" if m.get("attachment_path") else None),
        "attachment_name": m.get("attachment_name"),
        "attachment_type": m.get("attachment_type"),
        "created_at": m.get("created_at"),
    }
    return out

async def get_member_conv(conv_id: str, user: dict) -> dict:
    try:
        conv = await db.conversations.find_one({"_id": ObjectId(conv_id)})
    except Exception:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if str(user["_id"]) not in conv.get("member_ids", []):
        raise HTTPException(status_code=403, detail="Not a member of this conversation")
    return conv

@api_router.get("/search/users")
async def users_search(q: str, user: dict = Depends(get_current_user), limit: int = 12):
    q = q.strip()
    if len(q) < 1:
        return []
    rx = {"$regex": re.escape(q), "$options": "i"}
    rows = await db.users.find({
        "$and": [
            {"$or": [{"username": rx}, {"display_name": rx}]},
            {"_id": {"$ne": user["_id"]}},
            {"banned": {"$ne": True}},
        ]
    }).limit(limit).to_list(limit)
    return [{"id": str(u["_id"]), "username": u["username"], "verified": is_verified(u),
             "display_name": u.get("display_name") or u["username"], "avatar_url": u.get("avatar_url")} for u in rows]

@api_router.post("/conversations")
async def create_conversation(req: CreateConvReq, user: dict = Depends(get_current_user)):
    me = str(user["_id"])
    member_ids = list({me, *[mid for mid in req.member_ids if mid]})
    if req.type == "dm":
        others = [m for m in member_ids if m != me]
        if len(others) != 1:
            raise HTTPException(status_code=400, detail="A direct message needs exactly one other user")
        if await db.blocks.find_one({"$or": [{"user_id": me, "blocked_id": others[0]}, {"user_id": others[0], "blocked_id": me}]}):
            raise HTTPException(status_code=403, detail="You can't message this person")
        # dedupe existing dm
        existing = await db.conversations.find_one({
            "type": "dm", "member_ids": {"$all": [me, others[0]], "$size": 2},
        })
        if existing:
            return await serialize_conversation(existing, me)
    else:
        if len([m for m in member_ids if m != me]) < 1:
            raise HTTPException(status_code=400, detail="Add at least one member to the group")
        if not (req.name and req.name.strip()):
            raise HTTPException(status_code=400, detail="Group name is required")
    now = datetime.now(timezone.utc).isoformat()
    doc = {
        "type": req.type if req.type in ("dm", "group") else "dm",
        "name": (req.name.strip() if req.name else None),
        "avatar_url": None,
        "member_ids": member_ids,
        "created_by": me,
        "created_at": now,
        "last_message_at": now,
        "last_message_preview": "",
    }
    res = await db.conversations.insert_one(doc)
    doc["_id"] = res.inserted_id
    return await serialize_conversation(doc, me)

@api_router.get("/conversations")
async def list_conversations(user: dict = Depends(get_current_user)):
    me = str(user["_id"])
    convs = await db.conversations.find({"member_ids": me}).sort([("last_message_at", -1)]).to_list(200)
    return [await serialize_conversation(c, me) for c in convs]

@api_router.get("/conversations/{conv_id}")
async def get_conversation(conv_id: str, user: dict = Depends(get_current_user)):
    conv = await get_member_conv(conv_id, user)
    return await serialize_conversation(conv, str(user["_id"]))

@api_router.get("/conversations/{conv_id}/messages")
async def get_messages(conv_id: str, user: dict = Depends(get_current_user),
                       after: Optional[str] = None, limit: int = 100):
    await get_member_conv(conv_id, user)
    query = {"conversation_id": conv_id}
    if after:
        query["created_at"] = {"$gt": after}
        rows = await db.messages.find(query).sort([("created_at", 1)]).limit(200).to_list(200)
    else:
        rows = await db.messages.find(query).sort([("created_at", -1)]).limit(limit).to_list(limit)
        rows = list(reversed(rows))
    return [serialize_message(m) for m in rows]

async def _post_message(conv: dict, user: dict, text: str, attachment: Optional[dict] = None):
    now = datetime.now(timezone.utc).isoformat()
    doc = {
        "conversation_id": str(conv["_id"]),
        "sender_id": str(user["_id"]),
        "sender_username": user["username"],
        "sender_avatar": user.get("avatar_url"),
        "text": text or "",
        "created_at": now,
    }
    if attachment:
        doc.update(attachment)
    res = await db.messages.insert_one(doc)
    doc["_id"] = res.inserted_id
    preview = ("Photo" if attachment else (text[:60] if text else ""))
    await db.conversations.update_one({"_id": conv["_id"]},
                                      {"$set": {"last_message_at": now, "last_message_preview": preview}})
    await db.conv_reads.update_one({"conversation_id": str(conv["_id"]), "user_id": str(user["_id"])},
                                   {"$set": {"last_read_at": now}}, upsert=True)
    for mid in conv.get("member_ids", []):
        if mid != str(user["_id"]):
            # keep a single unread "message" notification per sender per recipient
            await db.notifications.delete_many({"user_id": mid, "type": "message",
                                                "actor_id": str(user["_id"]), "read": False})
            await create_notification(mid, "message", user, text="sent you a message")
    return serialize_message(doc)

@api_router.post("/conversations/{conv_id}/messages")
async def send_message(conv_id: str, req: SendMessageReq, user: dict = Depends(get_current_user)):
    conv = await get_member_conv(conv_id, user)
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Message is empty")
    if conv.get("type") == "dm":
        me = str(user["_id"])
        other = next((m for m in conv.get("member_ids", []) if m != me), None)
        if other and await db.blocks.find_one({"$or": [{"user_id": me, "blocked_id": other}, {"user_id": other, "blocked_id": me}]}):
            raise HTTPException(status_code=403, detail="You can't message this person")
    return await _post_message(conv, user, text)

@api_router.post("/conversations/{conv_id}/attachment")
async def send_attachment(conv_id: str, file: UploadFile = File(...),
                          text: str = Form(""), user: dict = Depends(get_current_user)):
    conv = await get_member_conv(conv_id, user)
    ct = file.content_type or "application/octet-stream"
    if not ct.startswith("image"):
        raise HTTPException(status_code=400, detail="Only images can be sent in chat")
    ext = (file.filename.split(".")[-1] if "." in file.filename else "jpg").lower()
    path = f"{APP_NAME}/chat/{conv_id}/{uuid.uuid4()}.{ext}"
    spooled = file.file
    spooled.seek(0, os.SEEK_END)
    size = spooled.tell()
    spooled.seek(0)
    if size > 500 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Image exceeds the 500 MB limit")
    try:
        result = await run_in_threadpool(put_object_stream, path, spooled, ct, size)
    except Exception as e:
        logger.error(f"Chat attachment upload failed ({size} bytes): {e}")
        raise HTTPException(status_code=502, detail="Attachment upload failed. The file may be too large.")
    await db.chat_files.insert_one({"storage_path": result["path"], "conversation_id": conv_id,
                                    "content_type": ct, "created_at": datetime.now(timezone.utc).isoformat()})
    return await _post_message(conv, user, text.strip(), attachment={
        "attachment_path": result["path"], "attachment_type": ct,
        "attachment_name": file.filename or "image",
    })

@api_router.get("/conversations/{conv_id}/reads")
async def conversation_reads(conv_id: str, user: dict = Depends(get_current_user)):
    await get_member_conv(conv_id, user)
    rows = await db.conv_reads.find({"conversation_id": conv_id, "user_id": {"$ne": str(user["_id"])}}, {"_id": 0, "user_id": 1, "last_read_at": 1}).to_list(100)
    return rows

@api_router.post("/conversations/{conv_id}/read")
async def mark_read(conv_id: str, user: dict = Depends(get_current_user)):
    await get_member_conv(conv_id, user)
    await db.conv_reads.update_one(
        {"conversation_id": conv_id, "user_id": str(user["_id"])},
        {"$set": {"last_read_at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
    return {"ok": True}

@api_router.get("/conversations-unread/count")
async def total_unread(user: dict = Depends(get_current_user)):
    me = str(user["_id"])
    convs = await db.conversations.find({"member_ids": me}).to_list(300)
    total = 0
    for c in convs:
        read = await db.conv_reads.find_one({"conversation_id": str(c["_id"]), "user_id": me})
        last_read = read["last_read_at"] if read else "1970-01-01T00:00:00+00:00"
        total += await db.messages.count_documents({
            "conversation_id": str(c["_id"]), "created_at": {"$gt": last_read}, "sender_id": {"$ne": me}})
    return {"unread": total}

@api_router.post("/conversations/{conv_id}/members")
async def add_members(conv_id: str, req: AddMembersReq, user: dict = Depends(get_current_user)):
    conv = await get_member_conv(conv_id, user)
    if conv.get("type") != "group":
        raise HTTPException(status_code=400, detail="Can only add members to a group")
    new_ids = [m for m in req.user_ids if m]
    await db.conversations.update_one({"_id": conv["_id"]},
                                      {"$addToSet": {"member_ids": {"$each": new_ids}}})
    fresh = await db.conversations.find_one({"_id": conv["_id"]})
    return await serialize_conversation(fresh, str(user["_id"]))

@api_router.delete("/conversations/{conv_id}/members/{member_id}")
async def remove_member(conv_id: str, member_id: str, user: dict = Depends(get_current_user)):
    conv = await get_member_conv(conv_id, user)
    if conv.get("type") != "group":
        raise HTTPException(status_code=400, detail="Not a group")
    me = str(user["_id"])
    if member_id != me and conv.get("created_by") != me and user.get("role") not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Only the group creator can remove others")
    await db.conversations.update_one({"_id": conv["_id"]}, {"$pull": {"member_ids": member_id}})
    return {"ok": True}

# ---------------------------------------------------------------------------
# File serving
# ---------------------------------------------------------------------------
async def serve_cached_file(path: str, content_type: str, request: Request):
    try:
        local = await run_in_threadpool(ensure_cached, path)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="File not found")
    except Exception as e:
        logger.error(f"Cache/serve failed for {path}: {e}")
        raise HTTPException(status_code=502, detail="Could not load file")

    file_size = local.stat().st_size
    range_header = request.headers.get("range")
    base_headers = {"Accept-Ranges": "bytes", "Cache-Control": "public, max-age=86400"}
    CHUNK = 262144

    if range_header:
        m = re.match(r"bytes=(\d+)-(\d*)", range_header.strip())
        if not m:
            raise HTTPException(status_code=416, detail="Invalid Range")
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else file_size - 1
        end = min(end, file_size - 1)
        if start > end or start >= file_size:
            return StarletteResponse(status_code=416, headers={"Content-Range": f"bytes */{file_size}"})
        length = end - start + 1

        def iter_range():
            with open(local, "rb") as f:
                f.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = f.read(min(CHUNK, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        headers = {**base_headers, "Content-Range": f"bytes {start}-{end}/{file_size}",
                   "Content-Length": str(length)}
        return StreamingResponse(iter_range(), status_code=206, media_type=content_type, headers=headers)

    def iter_full():
        with open(local, "rb") as f:
            while True:
                chunk = f.read(CHUNK)
                if not chunk:
                    break
                yield chunk

    headers = {**base_headers, "Content-Length": str(file_size)}
    return StreamingResponse(iter_full(), media_type=content_type, headers=headers)

_PRESIGNED: dict = {}
_PRESIGN_TTL = 3000
_BASE_OK = {"t": 0.0, "base": "", "ok": ""}

def _probe_base(base: str) -> bool:
    try:
        probe = sync_db().thumbs.find_one({"is_deleted": {"$ne": True}}, {"storage_path": 1}, sort=[("_id", -1)])
        if not probe:
            return False
        r = requests.head(f"{base}/{_norm_key(probe['storage_path'])}", timeout=5,
                          headers={"User-Agent": "Mozilla/5.0 (KinkVault link check) Safari/604.1"})
        return r.status_code == 200 and r.headers.get("content-type", "").startswith("image")
    except Exception as e:
        logger.warning(f"R2 public address check failed for {base}: {e}")
        return False

def _public_base() -> str:
    """Configured public R2 address (or its media. sub-address), only if it really serves bucket objects."""
    base = (os.environ.get("R2_PUBLIC_BASE_URL") or "").rstrip("/")
    if not base:
        return ""
    if _BASE_OK["base"] == base and time.time() - _BASE_OK["t"] < 600:
        return _BASE_OK["ok"] or ""
    scheme, _, host = base.partition("://")
    candidates = [base] + ([f"{scheme}://media.{host}"] if host and not host.startswith("media.") else [])
    good = next((c for c in candidates if _probe_base(c)), "")
    if not good:
        logger.warning("R2 public address does not serve bucket files; using signed links")
    _BASE_OK.update({"t": time.time(), "base": base, "ok": good})
    return good

def _direct_file_url(path: str, content_type: str, public: bool) -> str:
    """URL the browser can fetch straight from R2 (custom domain if public, else a signed link)."""
    key = _norm_key(path)
    base = _public_base() if public else ""
    if base:
        return f"{base}/{key}"
    hit = _PRESIGNED.get(key)
    if hit and time.time() - hit[0] < _PRESIGN_TTL:
        return hit[1]
    url = init_storage().generate_presigned_url(
        "get_object",
        Params={"Bucket": os.environ["R2_BUCKET_NAME"], "Key": key, "ResponseContentType": content_type,
                "ResponseCacheControl": "public, max-age=604800, immutable" if public else "private, max-age=3600"},
        ExpiresIn=_PRESIGN_TTL + 600)
    if len(_PRESIGNED) > 20000:
        _PRESIGNED.clear()
    _PRESIGNED[key] = (time.time(), url)
    return url

def _redirect_to_r2(path: str, content_type: str, public: bool):
    if not r2_has_cached(path):
        return None
    url = _direct_file_url(path, content_type, public)
    cc = "public, max-age=3000" if public else "private, max-age=600"
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": cc})

@api_router.get("/files/{path:path}")
async def download_file(path: str, request: Request):
    record = await db.media.find_one({"storage_path": path, "is_deleted": {"$ne": True}},
                                     {"is_private": 1, "hidden": 1, "author_id": 1, "content_type": 1})
    if not record:
        # Photo/video sets store extra files inside the `assets` array, not as the
        # doc's top-level storage_path — match those too so swiping a set works.
        record = await db.media.find_one({"assets.storage_path": path, "is_deleted": {"$ne": True}},
                                         {"is_private": 1, "hidden": 1, "author_id": 1, "content_type": 1, "assets": 1})
        if record:
            asset = next((a for a in record.get("assets", []) if a.get("storage_path") == path), {})
            record["content_type"] = asset.get("content_type") or record.get("content_type")
    public = True
    if record:
        # Private/hidden media bytes are only served to the owner or staff.
        if record.get("is_private") or record.get("hidden"):
            public = False
            viewer = await optional_user(request)
            is_owner = bool(viewer and record.get("author_id") == str(viewer["_id"]))
            is_staff = bool(viewer and viewer.get("role") in ("admin", "moderator"))
            if not (is_owner or is_staff):
                raise HTTPException(status_code=404, detail="File not found")
    if not record:
        record = await db.avatars.find_one({"storage_path": path, "is_deleted": {"$ne": True}}, {"content_type": 1})
    if not record:
        record = await db.thumbs.find_one({"storage_path": path, "is_deleted": {"$ne": True}}, {"content_type": 1})
    if not record:
        raise HTTPException(status_code=404, detail="File not found")
    content_type = record.get("content_type") or MIME.get(path.rsplit(".", 1)[-1].lower(), "application/octet-stream")
    try:
        redir = await run_in_threadpool(_redirect_to_r2, path, content_type, public)
        if redir is not None:
            return redir
    except Exception as e:
        logger.warning(f"direct R2 link failed for {path}, proxying: {e}")
    try:
        return await serve_cached_file(path, content_type, request)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="File not found")

@api_router.get("/chat-files/{path:path}")
async def download_chat_file(path: str, request: Request):
    user = await get_current_user(request)
    rec = await db.chat_files.find_one({"storage_path": path})
    if not rec:
        raise HTTPException(status_code=404, detail="File not found")
    conv = await db.conversations.find_one({"_id": ObjectId(rec["conversation_id"])})
    if not conv or str(user["_id"]) not in conv.get("member_ids", []):
        raise HTTPException(status_code=403, detail="Not allowed")
    try:
        redir = await run_in_threadpool(_redirect_to_r2, path, rec.get("content_type") or "application/octet-stream", False)
        if redir is not None:
            return redir
    except Exception:
        pass
    return await serve_cached_file(path, rec.get("content_type") or "application/octet-stream", request)

@api_router.get("/")
async def root():
    return {"message": "KinkVault API"}

@api_router.get("/health")
async def health():
    return {"ok": True}

# ---------------------------------------------------------------------------
# Password reset (forgot password) — Resend transactional email
# ---------------------------------------------------------------------------
class ForgotPasswordReq(BaseModel):
    email: EmailStr

class ResetPasswordReq(BaseModel):
    token: str
    password: str

def _send_email_sync(to: str, subject: str, html: str):
    return resend.Emails.send({"from": SENDER_EMAIL, "to": [to], "subject": subject, "html": html})

def _reset_email_html(name: str, link: str) -> str:
    return f"""\
<div style="background:#020202;padding:32px 0;font-family:Arial,Helvetica,sans-serif;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
    <table role="presentation" width="480" cellpadding="0" cellspacing="0" style="background:#0A0A0A;border:1px solid #1C1C1F;border-radius:16px;overflow:hidden;">
      <tr><td style="padding:28px 32px 8px;">
        <div style="font-size:22px;font-weight:800;letter-spacing:-0.5px;color:#ffffff;">KINK<span style="color:#00E5FF;">VAULT</span></div>
      </td></tr>
      <tr><td style="padding:8px 32px 0;">
        <h1 style="color:#ffffff;font-size:20px;margin:16px 0 8px;">Reset your password</h1>
        <p style="color:#A1A1AA;font-size:14px;line-height:1.6;margin:0 0 20px;">Hi {name}, we got a request to reset your KinkVault password. Tap the button below to set a new one. This link expires in 30 minutes.</p>
        <a href="{link}" style="display:inline-block;background:#00E5FF;color:#000000;font-weight:700;text-decoration:none;padding:13px 28px;border-radius:10px;font-size:14px;">Reset password</a>
        <p style="color:#52525B;font-size:12px;line-height:1.6;margin:22px 0 0;">If the button doesn't work, paste this link into your browser:<br><a href="{link}" style="color:#00E5FF;word-break:break-all;">{link}</a></p>
        <p style="color:#52525B;font-size:12px;line-height:1.6;margin:18px 0 0;">Didn't request this? You can safely ignore this email — your password won't change.</p>
      </td></tr>
      <tr><td style="padding:24px 32px 28px;">
        <div style="border-top:1px solid #1C1C1F;padding-top:16px;color:#52525B;font-size:11px;">KinkVault · 18+ only</div>
      </td></tr>
    </table>
  </td></tr></table>
</div>"""

def _origin_from_request(request: Request) -> str:
    origin = request.headers.get("origin") or request.headers.get("referer") or "https://kinkvault.online"
    try:
        from urllib.parse import urlparse
        p = urlparse(origin)
        if p.scheme and p.netloc:
            return f"{p.scheme}://{p.netloc}"
    except Exception:
        pass
    return origin.rstrip("/")

@api_router.post("/auth/forgot-password")
async def forgot_password(req: ForgotPasswordReq, request: Request):
    """Emails a single-use, 30-min reset link. Always returns ok so we never
    reveal which emails are registered."""
    email = req.email.lower().strip()
    user = await db.users.find_one({"email": email})
    resp = {"ok": True}
    if user and not user.get("banned"):
        raw = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw.encode()).hexdigest()
        expires = datetime.now(timezone.utc) + timedelta(minutes=30)
        await db.password_resets.insert_one({
            "user_id": str(user["_id"]),
            "token_hash": token_hash,
            "expires_at": expires.isoformat(),
            "used": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        link = f"{_origin_from_request(request)}/reset-password?token={raw}"
        if RESEND_API_KEY:
            html = _reset_email_html(user.get("display_name") or user.get("username") or "there", link)
            try:
                await run_in_threadpool(_send_email_sync, email, "Reset your KinkVault password", html)
            except Exception as e:
                logger.error(f"reset email failed: {e}")
        else:
            # Dev/preview convenience: no email provider configured -> surface the link.
            logger.warning("RESEND_API_KEY not set — reset link: %s", link)
            resp["dev_reset_link"] = link
    return resp

@api_router.post("/auth/reset-password")
async def reset_password(req: ResetPasswordReq):
    if len(req.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
    token_hash = hashlib.sha256(req.token.encode()).hexdigest()
    rec = await db.password_resets.find_one({"token_hash": token_hash})
    if not rec or rec.get("used"):
        raise HTTPException(status_code=400, detail="This reset link is invalid or has already been used.")
    try:
        exp = datetime.fromisoformat(rec["expires_at"])
    except Exception:
        exp = datetime.now(timezone.utc) - timedelta(seconds=1)
    if exp < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="This reset link has expired. Please request a new one.")
    await db.users.update_one({"_id": ObjectId(rec["user_id"])}, {"$set": {"password_hash": hash_password(req.password)}})
    await db.password_resets.update_one({"_id": rec["_id"]}, {"$set": {"used": True, "used_at": datetime.now(timezone.utc).isoformat()}})
    return {"ok": True}

# ---------------------------------------------------------------------------
# Email verification (welcome / confirm address)
# ---------------------------------------------------------------------------
class VerifyEmailReq(BaseModel):
    token: str

def _verify_email_html(name: str, link: str) -> str:
    return f"""\
<div style="background:#020202;padding:32px 0;font-family:Arial,Helvetica,sans-serif;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
    <table role="presentation" width="480" cellpadding="0" cellspacing="0" style="background:#0A0A0A;border:1px solid #1C1C1F;border-radius:16px;overflow:hidden;">
      <tr><td style="padding:28px 32px 8px;">
        <div style="font-size:22px;font-weight:800;letter-spacing:-0.5px;color:#ffffff;">KINK<span style="color:#00E5FF;">VAULT</span></div>
      </td></tr>
      <tr><td style="padding:8px 32px 0;">
        <h1 style="color:#ffffff;font-size:20px;margin:16px 0 8px;">Welcome to the vault, {name} 🔥</h1>
        <p style="color:#A1A1AA;font-size:14px;line-height:1.6;margin:0 0 20px;">Confirm your email to secure your account and unlock everything KinkVault has to offer.</p>
        <a href="{link}" style="display:inline-block;background:#00E5FF;color:#000000;font-weight:700;text-decoration:none;padding:13px 28px;border-radius:10px;font-size:14px;">Confirm my email</a>
        <p style="color:#52525B;font-size:12px;line-height:1.6;margin:22px 0 0;">Or paste this link into your browser:<br><a href="{link}" style="color:#00E5FF;word-break:break-all;">{link}</a></p>
      </td></tr>
      <tr><td style="padding:24px 32px 28px;">
        <div style="border-top:1px solid #1C1C1F;padding-top:16px;color:#52525B;font-size:11px;">KinkVault · 18+ only</div>
      </td></tr>
    </table>
  </td></tr></table>
</div>"""

async def _create_and_send_verification(user_id: str, email: str, name: str, origin: str) -> str:
    raw = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw.encode()).hexdigest()
    expires = datetime.now(timezone.utc) + timedelta(hours=48)
    await db.email_verifications.insert_one({
        "user_id": user_id,
        "token_hash": token_hash,
        "expires_at": expires.isoformat(),
        "used": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    link = f"{origin}/verify-email?token={raw}"
    if RESEND_API_KEY:
        html = _verify_email_html(name or "there", link)
        await run_in_threadpool(_send_email_sync, email, "Welcome to KinkVault — confirm your email", html)
    else:
        logger.warning("RESEND_API_KEY not set — verify link: %s", link)
    return link

@api_router.post("/auth/verify-email")
async def verify_email(req: VerifyEmailReq):
    token_hash = hashlib.sha256(req.token.encode()).hexdigest()
    rec = await db.email_verifications.find_one({"token_hash": token_hash})
    if not rec:
        raise HTTPException(status_code=400, detail="This verification link is invalid.")
    if rec.get("used"):
        return {"ok": True, "already": True}
    try:
        exp = datetime.fromisoformat(rec["expires_at"])
    except Exception:
        exp = datetime.now(timezone.utc) - timedelta(seconds=1)
    if exp < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="This verification link has expired. Request a new one from your account.")
    await db.users.update_one({"_id": ObjectId(rec["user_id"])}, {"$set": {"email_verified": True}})
    await db.email_verifications.update_one({"_id": rec["_id"]}, {"$set": {"used": True, "used_at": datetime.now(timezone.utc).isoformat()}})
    return {"ok": True}

@api_router.post("/auth/resend-verification")
async def resend_verification(request: Request, user: dict = Depends(get_current_user)):
    if user.get("email_verified"):
        return {"ok": True, "already": True}
    try:
        await _create_and_send_verification(str(user["_id"]), user["email"], user.get("display_name") or user.get("username"), _origin_from_request(request))
    except Exception as e:
        logger.error(f"resend verification failed: {e}")
        raise HTTPException(status_code=500, detail="Couldn't send email. Try again shortly.")
    return {"ok": True}

# ---------------------------------------------------------------------------
# Per-post share preview (server-rendered OpenGraph for social crawlers)
# ---------------------------------------------------------------------------
@api_router.get("/og/{media_id}")
async def og_share(media_id: str, request: Request):
    """Crawler-friendly HTML with this post's own OG/Twitter tags, then redirects
    humans to the clean SPA page. Shared via the post's Share button so links
    unfurl with the specific post's title + image on Discord/X/iMessage/FB."""
    try:
        m = await db.media.find_one({"_id": ObjectId(media_id), "is_deleted": {"$ne": True}})
    except Exception:
        m = None
    host = request.headers.get("host") or "kinkvault.online"
    scheme = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
    origin = f"{scheme}://{host}"
    clean = f"{origin}/media/{media_id}"

    if not m or m.get("is_private") or m.get("hidden"):
        title = "KinkVault"
        desc = "The largest collection of gay kink & fetish content. 18+ only."
        image = f"{origin}/og-image.jpg"
        target = clean if m else f"{origin}/"
        og_type = "website"
    else:
        title = m.get("title") or "KinkVault"
        desc = (m.get("ai_caption") or m.get("description") or "Gay kink & fetish content on KinkVault. 18+ only.")
        img_path = m.get("thumb_path") or m.get("storage_path")
        image = f"{origin}/api/files/{img_path}"
        target = clean
        og_type = "video.other" if m.get("media_type") == "video" else "article"

    esc = _htmlmod.escape
    title_s, desc_s = esc(title), esc(desc[:200])
    image_s, clean_s, target_s = esc(image), esc(clean), esc(target)
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title_s} · KinkVault</title>
<meta name="description" content="{desc_s}">
<link rel="canonical" href="{clean_s}">
<meta property="og:site_name" content="KinkVault">
<meta property="og:type" content="{og_type}">
<meta property="og:title" content="{title_s}">
<meta property="og:description" content="{desc_s}">
<meta property="og:url" content="{clean_s}">
<meta property="og:image" content="{image_s}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{title_s}">
<meta name="twitter:description" content="{desc_s}">
<meta name="twitter:image" content="{image_s}">
<meta http-equiv="refresh" content="0; url={target_s}">
</head><body style="background:#020202;color:#fff;font-family:Arial,sans-serif;">
<script>location.replace({json.dumps(target)});</script>
<p style="padding:24px">Redirecting to <a style="color:#00E5FF" href="{target_s}">{title_s}</a>…</p>
</body></html>"""
    return HTMLResponse(doc)

# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------
async def seed_admin():
    admin_email = os.environ.get("ADMIN_EMAIL", "admin@example.com")
    admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
    existing = await db.users.find_one({"email": admin_email})
    if existing is None:
        await db.users.insert_one({
            "email": admin_email, "password_hash": hash_password(admin_password),
            "username": "admin", "display_name": "Admin", "bio": "Platform administrator",
            "avatar_url": None, "role": "admin", "email_verified": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        logger.info("Seeded admin user")
    elif existing.get("role") != "admin":
        # Ensure the seed account keeps admin role, but NEVER reset its password.
        await db.users.update_one({"email": admin_email}, {"$set": {"role": "admin"}})

@app.on_event("startup")
async def startup():
    threading.Thread(target=_janitor_loop, daemon=True).start()
    await db.backfill_jobs.update_many({"status": {"$in": ["running", "retrying"]}}, {"$set": {"status": "stopped", "retry_pending": 0}})
    await db.users.create_index("email", unique=True)
    await db.users.create_index("username", unique=True)
    await db.users.create_index("google_sub", unique=True, sparse=True)
    await db.users.create_index("discord_id", unique=True, sparse=True)
    await db.media.create_index("tags")
    await db.media.create_index("author_id")
    await db.media.create_index("storage_path")
    await db.media.create_index("assets.storage_path")
    await db.media.create_index([("is_deleted", 1), ("created_at", -1)])
    await db.media.create_index([("author_username", 1), ("created_at", -1)])
    await db.thumbs.create_index("storage_path")
    await db.avatars.create_index("storage_path")
    threading.Thread(target=_ensure_bucket_cors, daemon=True).start()
    await db.likes.create_index([("user_id", 1), ("media_id", 1)], unique=True)
    await db.follows.create_index([("follower_id", 1), ("following_id", 1)], unique=True)
    await db.watch_events.create_index([("viewer_id", 1), ("media_id", 1)], unique=True)
    await db.watch_events.create_index([("viewer_id", 1), ("updated_at", -1)])
    # chunked-upload temp collections: auto-expire abandoned uploads after 6h
    await db.upload_sessions.create_index("upload_id")
    await db.upload_sessions.create_index("created_at", expireAfterSeconds=21600)
    await db.upload_chunks.create_index([("upload_id", 1), ("index", 1)], unique=True)
    await db.upload_chunks.create_index("created_at", expireAfterSeconds=21600)
    await db.conversations.create_index("member_ids")
    await db.conversations.create_index([("last_message_at", -1)])
    await db.messages.create_index([("conversation_id", 1), ("created_at", 1)])
    await db.chat_files.create_index("storage_path")
    await db.notifications.create_index([("user_id", 1), ("read", 1)])
    await db.notifications.create_index([("user_id", 1), ("created_at", -1)])
    await db.comments.create_index([("media_id", 1), ("parent_id", 1)])
    await db.saved.create_index([("user_id", 1), ("media_id", 1)], unique=True)
    await db.reblogs.create_index([("user_id", 1), ("media_id", 1)], unique=True)
    await db.reblogs.create_index([("user_id", 1), ("created_at", -1)])
    await db.blocks.create_index([("user_id", 1), ("blocked_id", 1)], unique=True)
    await db.reports.create_index([("status", 1), ("created_at", -1)])
    await db.concept_follows.create_index([("user_id", 1), ("concept_key", 1)], unique=True)
    await db.media.create_index([("is_private", 1), ("publish_at", 1)])
    await db.password_resets.create_index("token_hash")
    await db.media.create_index([("author_id", 1), ("created_at", -1)])
    await db.media.create_index("file_missing", sparse=True)
    await db.comments.create_index([("media_id", 1), ("created_at", -1)])
    await db.donations.create_index("user_id")
    await db.donations.create_index("session_id")
    await db.email_verifications.create_index("token_hash")
    await db.stories.create_index([("status", 1), ("created_at", -1)])
    await db.stories.create_index("tags")
    await db.stories.create_index("author_username")
    await db.stories.create_index("category")
    await db.story_likes.create_index([("user_id", 1), ("story_id", 1)], unique=True)
    await db.ksi_content.create_index("media_id", unique=True)
    await db.ksi_content.create_index("status")
    await db.ksi_content_concept.create_index([("media_id", 1), ("concept_key", 1)])
    await db.ksi_content_concept.create_index([("concept_key", 1), ("state", 1), ("confidence", -1)])
    await db.ksi_evidence.create_index([("media_id", 1), ("concept_key", 1)])
    await db.ksi_embeddings.create_index([("media_id", 1), ("scope", 1)])
    await db.ksi_embeddings.create_index([("scope", 1), ("created_at", 1)])
    await db.ksi_content_concept.create_index([("state", 1), ("concept_key", 1)])
    asyncio.get_event_loop().run_in_executor(None, ksi.VECTORS.sync, sync_db(), True)
    await run_in_threadpool(ksi.ensure_ontology, sync_db())
    await _load_ai_overrides()
    # Any import jobs still "running"/"cancelling" at startup are orphans — their
    # background workers died with the previous process. Mark them stopped so they
    # stop showing as active and stop counting against resources.
    orphaned = await db.import_jobs.update_many(
        {"status": {"$in": ["running", "cancelling"]}},
        {"$set": {"status": "cancelled", "cancelled_reason": "server restart",
                  "updated_at": datetime.now(timezone.utc).isoformat()}})
    if orphaned.modified_count:
        logger.info(f"startup: cleared {orphaned.modified_count} orphaned import job(s)")
    up_orphan = await db.upscale_jobs.update_many(
        {"status": {"$in": ["queued", "downloading", "upscaling", "uploading", "cancelling"]}},
        {"$set": {"status": "cancelled", "error": "server restart",
                  "updated_at": datetime.now(timezone.utc).isoformat()}})
    if up_orphan.modified_count:
        logger.info(f"startup: cleared {up_orphan.modified_count} orphaned upscale job(s)")
    crawl_orphan = await db.crawl_jobs.update_many(
        {"status": "running"},
        {"$set": {"status": "cancelled", "reason": "server restart",
                  "updated_at": datetime.now(timezone.utc).isoformat()}})
    if crawl_orphan.modified_count:
        logger.info(f"startup: cleared {crawl_orphan.modified_count} orphaned crawl job(s)")
    ksi_orphan = await db.ksi_progress.update_one(
        {"_id": "state", "running": True},
        {"$set": {"running": False, "cancel": False,
                  "finished_at": datetime.now(timezone.utc).isoformat()}})
    if ksi_orphan.modified_count:
        logger.info("startup: cleared a stuck KSI index run")
    await db.safety_progress.update_one({"_id": "state", "running": True},
        {"$set": {"running": False, "cancel": False,
                  "finished_at": datetime.now(timezone.utc).isoformat()}})
    await seed_admin()
    try:
        init_storage()
        logger.info("Storage initialized")
    except Exception as e:
        logger.error(f"Storage init failed: {e}")
    # Ensure the Live Browser's Chromium is present (self-heals on production where
    # the deploy image ships without the binary). Runs in a background thread so it
    # never blocks startup or the first request.
    try:
        threading.Thread(target=remote_browser.prewarm, daemon=True).start()
    except Exception as e:
        logger.error(f"remote browser prewarm scheduling failed: {e}")

# ---------------------------------------------------------------------------
# Security middleware: response headers + lightweight in-memory rate limiting
# on auth and paid-AI endpoints (per client IP). Single-process friendly.
# ---------------------------------------------------------------------------
import time as _time_mw
from collections import deque, defaultdict as _dd

_RATE_BUCKETS = _dd(deque)
# path-prefix -> (max_requests, window_seconds)
_RATE_RULES = [
    ("/api/auth/login", (10, 300)),
    ("/api/auth/register", (5, 3600)),
    ("/api/auth/forgot-password", (5, 3600)),
    ("/api/ai/search", (60, 600)),
    ("/api/scrape/", (60, 600)),
]

def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "")
    return (xff.split(",")[0].strip() if xff else (request.client.host if request.client else "unknown"))

@app.middleware("http")
async def security_middleware(request: Request, call_next):
    path = request.url.path
    rule = next((r for p, r in _RATE_RULES if path.startswith(p)), None)
    if rule and request.method == "POST":
        limit, window = rule
        key = f"{_client_ip(request)}:{path}"
        now = _time_mw.time()
        bucket = _RATE_BUCKETS[key]
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if len(bucket) >= limit:
            return StarletteResponse(
                content=json.dumps({"detail": "Too many requests — slow down and try again shortly."}),
                status_code=429, media_type="application/json")
        bucket.append(now)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response

from community_support import install_routes as install_community_support_routes
install_community_support_routes(api_router, db, require_admin)
app.include_router(api_router)

import donations as donations_module
donations_module.init(db, get_current_user=get_current_user)
app.include_router(donations_module.router)

# CORS: when credentials are allowed, the spec forbids the "*" wildcard —
# the browser blocks credentialed cross-origin requests unless the response
# echoes the exact Origin. So for "*" we use an allow-all regex (which makes
# Starlette reflect the requesting Origin), and otherwise use the explicit list.
_cors_origins = os.environ.get('CORS_ORIGINS', '*').strip()
if _cors_origins == '*':
    app.add_middleware(
        CORSMiddleware,
        allow_credentials=True,
        allow_origin_regex=".*",
        allow_methods=["*"],
        allow_headers=["*"],
    )
else:
    app.add_middleware(
        CORSMiddleware,
        allow_credentials=True,
        allow_origins=[o.strip() for o in _cors_origins.split(',') if o.strip()],
        allow_methods=["*"],
        allow_headers=["*"],
    )
app.add_middleware(SessionMiddleware, secret_key=os.environ["SESSION_SECRET"], same_site="lax", https_only=True)

@app.on_event("shutdown")
async def shutdown_db_client():
    try:
        await remote_browser.shutdown()
    except Exception:
        pass
    client.close()
