"""Match frames for visual collection matching (Dec 16 2026).

Saves about 6 small WebP frames per video next to the thumbnails and records them on the media
document as match_frames. Frames come from 10%-90% of the duration, never the first or last 15 s
(when the clip is long enough), and title cards, blank frames and near-duplicates are rejected.
Process Archive (bulk) and the per-item AI Data Config call ensure_match_frames; new uploads get
them from the analysis worker. Nothing here re-encodes video or touches existing thumbnails.
"""
import io
import logging
import os
import subprocess
import uuid

import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)

VERSION = 1
TARGET = 6
WIDTH = 480
MAX_TRIES_PER_SLOT = 4
FRAME_TIMEOUT = 25

# ---- pure image checks (unit tested) ---------------------------------------------------------


def _gray(image, width=160):
    im = image.convert("L")
    if im.width > width:
        im = im.resize((width, max(1, round(im.height * width / im.width))))
    return np.asarray(im, dtype=np.float32)


def frame_stats(image):
    g = _gray(image)
    dx = np.abs(np.diff(g, axis=1))[:, :]
    dy = np.abs(np.diff(g, axis=0))[:, :]
    edges = np.zeros_like(g, dtype=bool)
    edges[:, 1:] |= dx > 40
    edges[1:, :] |= dy > 40
    hist = np.bincount(g.astype(np.uint8).ravel(), minlength=256).astype(np.float64)
    p = hist[hist > 0] / hist.sum()
    entropy = float(-(p * np.log2(p)).sum())
    # Flat pixels: local 3x3 range small.
    pad = np.pad(g, 1, mode="edge")
    stack = np.stack([pad[i:i + g.shape[0], j:j + g.shape[1]] for i in range(3) for j in range(3)])
    flat = float(((stack.max(0) - stack.min(0)) < 12).mean())
    rows = edges.mean(axis=1)
    band_share = 0.0
    if edges.any():
        k = max(1, int(round(len(rows) * 0.3)))
        band_share = float(np.sort(rows)[::-1][:k].sum() / rows.sum())
    colours = image.convert("RGB").resize((64, 64)).quantize(colors=256)
    colour_count = len(colours.getcolors() or [])
    return {"mean": float(g.mean()), "std": float(g.std()), "entropy": entropy, "flat": flat,
            "edge_density": float(edges.mean()), "band_share": band_share, "colours": colour_count}


def reject_reason(image):
    """None when the frame is usable, otherwise why it was rejected."""
    s = frame_stats(image)
    if s["mean"] < 18:
        return "near-black"
    if s["mean"] > 238:
        return "near-white"
    if s["std"] < 14 or s["entropy"] < 2.2:
        return "low-variance"
    # Title card: mostly flat background, few colours, edges (the glyphs) packed into a few bands.
    if s["flat"] > 0.62 and s["colours"] <= 48 and s["edge_density"] < 0.22:
        return "title-card"
    if s["flat"] > 0.75 and s["band_share"] > 0.7 and s["edge_density"] < 0.25:
        return "title-card"
    return None


def dhash(image, size=8):
    g = np.asarray(image.convert("L").resize((size + 1, size)), dtype=np.int16)
    bits = (g[:, 1:] > g[:, :-1]).ravel()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return value


def near_duplicate(a, b, limit=8):
    return bin(a ^ b).count("1") <= limit


def sample_window(duration):
    """(start, end) seconds: 10%-90% of the clip, skipping the first/last 15 s when possible."""
    if not duration or duration <= 0:
        return None
    start, end = duration * 0.10, duration * 0.90
    if duration > 40:
        start, end = max(start, 15.0), min(end, duration - 15.0)
    elif duration > 12:
        start, end = max(start, min(15.0, duration * 0.2)), min(end, max(duration - 15.0, duration * 0.8))
    if end - start < 1:
        start, end = duration * 0.25, duration * 0.75
    return start, end


def slot_candidates(duration, target=TARGET):
    window = sample_window(duration)
    if not window:
        return []
    start, end = window
    span = end - start
    slots = []
    for i in range(target):
        centre = start + span * (i + 0.5) / target
        step = span / target
        offsets = [0.0, 0.3, -0.3, 0.45][:MAX_TRIES_PER_SLOT]
        slots.append([round(min(end, max(start, centre + o * step)), 2) for o in offsets])
    return slots


def choose_frames(duration, grab, target=TARGET):
    """grab(ts) -> PIL image or None. Returns [(ts, image, dhash)] of accepted frames."""
    chosen, hashes, rejected = [], [], {}
    for slot in slot_candidates(duration, target):
        for ts in slot:
            image = grab(ts)
            if image is None:
                rejected["unreadable"] = rejected.get("unreadable", 0) + 1
                continue
            reason = reject_reason(image)
            if reason:
                rejected[reason] = rejected.get(reason, 0) + 1
                continue
            h = dhash(image)
            if any(near_duplicate(h, other) for other in hashes):
                rejected["duplicate"] = rejected.get("duplicate", 0) + 1
                continue
            chosen.append((ts, image, h))
            hashes.append(h)
            break
    return chosen, rejected


def to_webp(image, width=WIDTH):
    im = image.convert("RGB")
    if im.width > width:
        im = im.resize((width, max(2, round(im.height * width / im.width / 2) * 2)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=72, method=4)
    return buf.getvalue()


_HOST_NAMES = ("sync_db", "ObjectId", "APP_NAME", "put_object", "get_object", "media_url", "_video_frame_source",
               "_video_duration", "_ffmpeg_bin", "_run_ffmpeg", "_kv_remote_input_args", "_PERM")


def _bind_host():
    """Copy the generated server module's helpers into this module.

    The hooks run inside match_frames' own globals, where server names such as sync_db do not
    exist; without this every call raised NameError and was swallowed (Dec 16-18 run saved nothing).
    """
    import sys
    g = globals()
    missing = [n for n in _HOST_NAMES if n not in g]
    if not missing:
        return True
    for mod_name in ("server", "__main__"):
        host = sys.modules.get(mod_name)
        if host is None or not hasattr(host, "sync_db"):
            continue
        for name in missing:
            if hasattr(host, name):
                g[name] = getattr(host, name)
        break
    try:
        from bson import ObjectId
        g.setdefault("ObjectId", ObjectId)
    except ImportError:
        pass
    return "sync_db" in g


# ---- runtime (uses names from the generated server module) -----------------------------------


def _grabber(source):
    remote = str(source).startswith("https://")
    try:
        input_args = _kv_remote_input_args() if remote else ["-protocol_whitelist", "file,pipe"]  # noqa: F821
    except NameError:
        input_args = []

    def grab(ts):
        try:
            result = _run_ffmpeg(  # noqa: F821
                [("ffmpeg" if remote else _ffmpeg_bin()), "-nostdin", "-v", "error", "-threads", "1",  # noqa: F821
                 *input_args, "-ss", "%.2f" % max(0.0, ts), "-i", source, "-map", "0:V:0",
                 "-frames:v", "1", "-vf", "scale=%d:-2" % WIDTH, "-f", "image2pipe", "-c:v", "png", "pipe:1"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=FRAME_TIMEOUT)
            if result.returncode == 0 and result.stdout:
                with Image.open(io.BytesIO(result.stdout)) as frame:
                    return frame.convert("RGB")
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        return None
    return grab


def _duration(source):
    try:
        if not str(source).startswith("https://"):
            return _video_duration(source)  # noqa: F821
        result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                 "default=nw=1:nk=1", source], capture_output=True, timeout=60)
        return float(result.stdout.decode().strip())
    except Exception:
        return None


def ensure_match_frames(media_id, force=False):
    """Save match frames for one video if it has none. Returns the number saved (0 if skipped)."""
    _bind_host()
    sync = sync_db()  # noqa: F821
    from bson import ObjectId
    doc = sync.media.find_one({"_id": ObjectId(media_id), "is_deleted": {"$ne": True}},
                              {"storage_path": 1, "media_type": 1, "author_id": 1, "match_frames": 1})
    if not doc or doc.get("media_type") != "video" or not doc.get("storage_path"):
        return 0
    if doc.get("match_frames") and not force:
        return 0
    path = doc["storage_path"]
    source = _video_frame_source(path)  # noqa: F821
    duration = _duration(source)
    if not duration:
        return 0
    chosen, rejected = choose_frames(duration, _grabber(source))
    if not chosen:
        sync.media.update_one({"_id": doc["_id"]}, {"$set": {"match_frames": [], "match_frames_version": VERSION,
                                                             "match_frames_rejected": rejected}})
        return 0
    saved = []
    for ts, image, h in chosen:
        key = "%s/match-frames/%s/%s.webp" % (APP_NAME, doc.get("author_id") or "unknown", uuid.uuid4())  # noqa: F821
        put_object(key, to_webp(image), "image/webp")  # noqa: F821
        saved.append({"path": key, "url": media_url(key), "t": ts, "dhash": "%016x" % h})  # noqa: F821
    sync.media.update_one({"_id": doc["_id"], "storage_path": path},
                          {"$set": {"match_frames": saved, "match_frames_version": VERSION,
                                    "match_frames_rejected": rejected}})
    return len(saved)


def _safe_match_frames(media_id):
    try:
        return ensure_match_frames(media_id)
    except Exception as error:  # never fail the surrounding job because of frames
        logger.warning("match frames failed for %s (%s)", media_id, type(error).__name__)
        return 0


# Automatic linking is OFF (Dec 20 2026): the colour-histogram matcher proposed doubtful links
# (e.g. Bat Tape -> Duct Tape). Frame saving stays on. Set True only after the matcher is revisited.
AUTO_LINK_ENABLED = False

# ---- automatic visual linking inside Process Archive ------------------------------------------
# Production uses a cheap colour-histogram similarity (CLIP is not available on the processor),
# combined with name similarity. Only HIGH matches are linked, through the same saved-state
# operations as Manage collection (merge / add), and the moved items are unlocked afterwards so
# the link stays reversible. Borderline and picture-only matches are never linked.

def _feature(data):
    with Image.open(io.BytesIO(data)) as im:
        a = np.asarray(im.convert("RGB").resize((64, 64)), dtype=np.float32) / 255.0
    h = np.concatenate([np.histogram(a[..., c], bins=8, range=(0, 1))[0] for c in range(3)]).astype(np.float32)
    return h / max(1.0, h.sum())


def _name_tokens(name):
    import re
    try:
        from studio_directory import _singular_key
    except ImportError:
        from .studio_directory import _singular_key
    words = re.findall(r"[^\W_]+", (name or "").casefold())
    return set(_singular_key(" ".join(words)).split()) - {"part", "text", "the", "a", "in", "on", "and", "with", "of"}


def name_similarity(a, b):
    import difflib
    ta, tb = _name_tokens(a), _name_tokens(b)
    if not ta or not tb:
        return 0.0
    j = len(ta & tb) / len(ta | tb)
    if j:
        return round(max(j, difflib.SequenceMatcher(None, " ".join(sorted(ta)), " ".join(sorted(tb))).ratio()), 3)
    hit = sum(1 for x in ta for y in tb if len(x) >= 3 and len(y) >= 3 and (x.startswith(y) or y.startswith(x)))
    return round(min(0.6, 0.3 * hit), 3)


def visual_similarity(video_feats, photo_feats):
    best = []
    for v in video_feats[:3]:
        scores = sorted((float(np.minimum(v, p).sum()) for p in photo_feats[:12]), reverse=True)[:3]
        if scores:
            best.append(float(np.mean(scores)))
    return max(best) if best else None


HIGH = {"name": 0.6, "visual": 0.75, "margin": 0.08, "score": 0.09}


def rank_links(units, sets):
    """units/sets: [{"key","name","feats"}]. Returns best candidate per unit with HIGH flag."""
    if not units or not sets:
        return []
    V = np.full((len(units), len(sets)), np.nan)
    N = np.zeros_like(V)
    for i, u in enumerate(units):
        for j, s in enumerate(sets):
            v = visual_similarity(u["feats"], s["feats"])
            if v is not None:
                V[i, j] = v
            N[i, j] = name_similarity(u["name"], s["name"])
    V0 = np.nan_to_num(V, nan=0.0)
    r_s = np.mean(np.sort(V0, axis=0)[::-1][:min(10, len(units))], axis=0)
    r_u = np.mean(np.sort(V0, axis=1)[:, ::-1][:, :min(3, len(sets))], axis=1)
    S = V - (r_s[None, :] + r_u[:, None]) / 2 + 0.12 * N
    out = []
    for i, u in enumerate(units):
        order = np.argsort(-np.nan_to_num(S[i], nan=-9))
        b = int(order[0])
        second = float(S[i, order[1]]) if len(order) > 1 else 0.0
        mutual = int(np.nanargmax(np.nan_to_num(S[:, b], nan=-9))) == i
        name, visual, margin, score = float(N[i, b]), float(V[i, b]) if not np.isnan(V[i, b]) else 0.0, float(S[i, b] - second), float(S[i, b])
        high = (name >= HIGH["name"] and visual >= HIGH["visual"] and margin >= HIGH["margin"]
                and score >= HIGH["score"] and mutual)
        out.append({"unit": u["key"], "set": sets[b]["key"], "name": round(name, 3), "visual": round(visual, 3),
                    "margin": round(margin, 3), "score": round(score, 3), "mutual": mutual, "high": bool(high)})
    return out


_feature_cache = {}


def _media_features(sync, ids, rows):
    feats = {}
    for oid in ids:
        row = rows.get(oid)
        if not row:
            continue
        paths = [f["path"] for f in (row.get("match_frames") or []) if isinstance(f, dict) and f.get("path")][:3]
        if not paths and row.get("thumb_path"):
            paths = [row["thumb_path"]]
        got = []
        for path in paths:
            if path not in _feature_cache:
                try:
                    _feature_cache[path] = _feature(get_object(path)[0])  # noqa: F821
                except Exception:
                    _feature_cache[path] = None
            if _feature_cache[path] is not None:
                got.append(_feature_cache[path])
        if got:
            feats[oid] = got
    return feats


def autolink_studio(slug):
    """Link HIGH video -> photo set matches in one studio. Returns number of links made."""
    _bind_host()
    import studio_collections as sc
    import studio_directory as sd
    from bson import ObjectId
    sync = sync_db()  # noqa: F821
    variants = [v for v in sync.media.distinct("studio_watermark", sd.PUBLIC) if sd.studio_key(v) in (slug,)]
    if not variants:
        return 0
    state = sync.studio_collections.find_one({"_id": slug}) or sc.empty(slug)
    rows = list(sync.media.find({**sd.PUBLIC, "studio_watermark": {"$in": variants}},
                                {**sc.PROJECTION, "match_frames": 1}))
    by_id = {str(r["_id"]): r for r in rows}
    groups, _ = sc.view(state, rows, rows)
    locked = set(state.get("assignment_locks") or [])
    in_saved = {oid for g in state.get("collections", {}).values() for oid in g.get("members", [])}
    sets, units = [], []
    for key, g in groups.items():
        members = [m for m in g["members"] if m in by_id]
        photos = [m for m in members if by_id[m].get("media_type") == "image"]
        videos = [m for m in members if by_id[m].get("media_type") == "video"]
        if len(photos) >= 2:
            sets.append({"key": key, "name": g["name"], "ids": photos})
        elif videos and not photos and g.get("automatic"):
            units.append({"key": key, "name": g["name"], "ids": videos, "collection": True})
    grouped = {m for g in groups.values() for m in g["members"]}
    for oid, row in by_id.items():
        if row.get("media_type") == "video" and oid not in grouped and oid not in locked and oid not in in_saved:
            units.append({"key": oid, "name": row.get("title") or "", "ids": [oid], "collection": False})
    if not sets or not units:
        return 0
    feats = _media_features(sync, [i for x in sets + units for i in x["ids"]], by_id)
    for x in sets + units:
        x["feats"] = [f for i in x["ids"] for f in feats.get(i, [])][:12 if x in sets else 3]
    links = [l for l in rank_links(units, sets) if l["high"]]
    made = 0
    unit_by = {u["key"]: u for u in units}
    for link in links:
        unit = unit_by[link["unit"]]
        if locked.intersection(unit["ids"]):
            continue
        state = sync.studio_collections.find_one({"_id": slug}) or sc.empty(slug)
        groups, view_ids = sc.view(state, rows, rows)
        if link["set"] not in groups:
            continue
        try:
            if unit["collection"]:
                if unit["key"] not in groups:
                    continue
                sc.apply(state, groups, view_ids, {"action": "merge", "id": link["set"], "source": unit["key"]})
            else:
                sc.apply(state, groups, view_ids, {"action": "add", "id": link["set"], "media": unit["ids"]})
            sc.apply(state, {**groups, **state["collections"]}, view_ids,
                     {"action": "unlock", "id": link["set"], "media": unit["ids"]})
        except sc.CollectionError as error:
            logger.info("auto-link skipped: %s", error)
            continue
        revision = state["revision"]
        fields = {k: v for k, v in state.items() if k not in ("_id", "revision")}
        try:
            res = sync.studio_collections.update_one({"_id": slug, "revision": revision},
                                                     {"$set": fields, "$inc": {"revision": 1}}, upsert=revision == 0)
        except Exception:
            continue
        if res.matched_count or res.upserted_id is not None:
            made += 1
            logger.info("auto-linked %s -> %s in %s", unit["name"], link["set"], slug)
    return made


def _kv_autolink_item(media_id):
    _bind_host()
    import studio_directory as sd
    from bson import ObjectId
    sync = sync_db()  # noqa: F821
    doc = sync.media.find_one({"_id": ObjectId(media_id)}, {"studio_watermark": 1, "media_type": 1})
    if not doc or not doc.get("studio_watermark") or doc.get("media_type") not in ("image", "video"):
        return 0
    slug = sd.studio_key(doc["studio_watermark"])
    job = sync.backfill_jobs.find_one({"kind": "archive-processing"}, sort=[("created_at", -1), ("_id", -1)])
    if job and job.get("status") in ("running", "retrying"):
        # During a bulk run, link each studio once, when its last pending item finishes.
        variants = [v for v in sync.media.distinct("studio_watermark", sd.PUBLIC) if sd.studio_key(v) == slug]
        ids = [str(r["_id"]) for r in sync.media.find({"studio_watermark": {"$in": variants}}, {"_id": 1})]
        pending = sync.backfill_job_items.count_documents({"job_id": job["job_id"], "status": {"$in": ["pending", "running"]},
                                                           "item.id": {"$in": ids, "$ne": media_id}})
        if pending:
            return 0
    return autolink_studio(slug)


def _saved_ai_frames(storage_path):
    """Previously saved match frames for this video, so AI does not decode the file again."""
    _bind_host()
    try:
        doc = sync_db().media.find_one({"storage_path": storage_path, "media_type": "video",  # noqa: F821
                                        "is_deleted": {"$ne": True}, "match_frames.0": {"$exists": True}},
                                       {"match_frames": 1})
        frames = []
        for entry in (doc or {}).get("match_frames") or []:
            data, _ = get_object(entry["path"])  # noqa: F821
            with Image.open(io.BytesIO(data)) as image:
                frames.append(image.convert("RGB"))
        return frames
    except Exception:
        return []


def install_hooks():
    """Wrap Process Archive, the analysis worker (uploads and per-item AI Data Config), AI frames."""
    g = globals()
    archive = g.get("_archive_processing_worker")
    if archive and not getattr(archive, "_kv_match_frames", False):
        def _archive_processing_worker(item, _orig=archive):  # same name: jobs look workers up by name
            _safe_match_frames(item["id"])
            result = _orig(item)
            try:
                if AUTO_LINK_ENABLED:
                    _kv_autolink_item(item["id"])
            except Exception as error:
                logger.warning("auto-link skipped for %s (%s)", item["id"], type(error).__name__)
            return result
        _archive_processing_worker._kv_match_frames = True
        g["_archive_processing_worker"] = _archive_processing_worker
    analysis = g.get("_ai_worker")
    if analysis and not getattr(analysis, "_kv_match_frames", False):
        def _ai_worker(m, _orig=analysis):
            _safe_match_frames(m["id"])
            return _orig(m)
        _ai_worker._kv_match_frames = True
        g["_ai_worker"] = _ai_worker
    shared = g.get("_shared_ai_video_frames")
    if shared and not getattr(shared, "_kv_match_frames", False):
        def _shared_ai_video_frames(storage_path, ext, _orig=shared):
            saved = _saved_ai_frames(storage_path)
            return saved if saved else _orig(storage_path, ext)
        _shared_ai_video_frames._kv_match_frames = True
        g["_shared_ai_video_frames"] = _shared_ai_video_frames


install_hooks()
