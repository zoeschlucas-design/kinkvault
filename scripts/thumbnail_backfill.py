#!/usr/bin/env python3
"""Generate missing KinkVault thumbnails and video posters (resumable, idempotent).

Default is a dry run: it only reads MongoDB and prints what would be processed with an
estimate. Nothing is written unless --apply is given. Never run --apply against production
without the owner's go-ahead.

Environment (same names as the backend): MONGO_URL, DB_NAME, R2_ENDPOINT_URL,
R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET_NAME. Optional APP_NAME (default kinkvault).

Examples
  python scripts/thumbnail_backfill.py                      # dry run, counts + estimate
  python scripts/thumbnail_backfill.py --apply --limit 50   # process 50 items
  python scripts/thumbnail_backfill.py --time-local a.mp4 b.jpg   # local timing only

Behaviour
  * Selects live media with no thumb_path and thumb_status != "failed", newest first.
  * Videos are read straight from R2 through a short-lived signed URL with HTTP range
    seeks (no full download): one duration probe, at most three input seeks, stop at the
    first acceptable frame, poster fitted inside 640x640, stored as WebP.
  * Writes are conditional on thumb_path still being empty, so reruns never duplicate work.
  * Progress is appended to a JSON-lines state file; a rerun skips ids already recorded.
  * After --max-attempts failures an item is marked thumb_status="failed".
"""
import argparse
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone

SCALE = "scale=w='if(gte(iw,ih),min(640,iw),-2)':h='if(gte(iw,ih),-2,min(640,ih))'"
REMOTE_ARGS = ["-protocol_whitelist", "https,tls,tcp,httpproxy", "-rw_timeout", "5000000",
               "-seekable", "1", "-probesize", "1048576", "-analyzeduration", "2000000"]
MIN_SCORE = 35.0
THUMB_MAX = 640


def _image():
    from PIL import Image, ImageOps, ImageStat
    return Image, ImageOps, ImageStat


def frame_score(img):
    _, _, ImageStat = _image()
    small = img.convert("RGB").resize((160, 90))
    gray = small.convert("L")
    detail = ImageStat.Stat(gray).stddev[0]
    color = sum(ImageStat.Stat(small).stddev) / 3.0
    mean = ImageStat.Stat(gray).mean[0]
    score = detail + color
    if mean < 22 or mean > 240:
        score *= 0.25
    if detail < 18:
        score *= 0.4
    return score


def probe_duration(source, remote, timeout=15):
    args = ["ffprobe", "-v", "error", *(REMOTE_ARGS if remote else []), "-show_entries",
            "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", source]
    try:
        out = subprocess.run(args, capture_output=True, timeout=timeout).stdout.decode().strip()
        value = float(out or "nan")
        return value if value == value and value > 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def grab(source, ts, remote, timeout=20):
    Image, _, _ = _image()
    args = ["ffmpeg", "-nostdin", "-v", "error", "-threads", "1", *(REMOTE_ARGS if remote else []),
            "-ss", "%.2f" % ts, "-i", source, "-map", "0:V:0", "-frames:v", "1", "-vf", SCALE,
            "-q:v", "4", "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1"]
    try:
        r = subprocess.run(args, capture_output=True, timeout=timeout)
        if r.returncode == 0 and r.stdout:
            return Image.open(io.BytesIO(r.stdout)).convert("RGB"), False
    except subprocess.TimeoutExpired:
        return None, True
    except (OSError, subprocess.SubprocessError):
        pass
    return None, False


def choose_poster(source, remote):
    """Same policy as the server: one probe, <=3 seeks, stop at first acceptable frame."""
    launches, started = 1, time.monotonic()
    duration = probe_duration(source, remote)
    if remote and duration is None:
        stamps = [5.0]
    elif not duration:
        stamps = [5.0, 1.0, 0.0]
    elif duration < 4:
        stamps = [duration / 2]
    else:
        stamps = [duration * 0.25, duration * 0.5, duration * 0.75]
    best, best_score = None, -1.0
    for ts in stamps:
        if remote and time.monotonic() - started > 60:
            break
        frame, timed_out = grab(source, ts, remote)
        launches += 1
        if frame is None:
            if remote and timed_out:
                break
            continue
        score = frame_score(frame)
        if score > best_score:
            best, best_score = frame, score
        if score >= MIN_SCORE:
            break
    if best is None and not remote and 0.0 not in stamps:
        best, _ = grab(source, 0.0, False)
        launches += 1
    return best, launches


def legacy_poster(source):
    """Previous policy, for timing comparison: probe + 7 seeks, keep the best."""
    duration = probe_duration(source, False) or 2
    start, end = max(duration * 0.12, 1.0), duration * 0.9
    frames = [grab(source, start + (end - start) * i / 6, False)[0] for i in range(7)]
    frames = [f for f in frames if f is not None]
    return max(frames, key=frame_score) if frames else None, 8


def to_webp(img_or_bytes):
    Image, ImageOps, _ = _image()
    img = img_or_bytes if hasattr(img_or_bytes, "size") else ImageOps.exif_transpose(Image.open(io.BytesIO(img_or_bytes)))
    if img.mode != "RGB":
        img = img.convert("RGB")
    img.thumbnail((THUMB_MAX, THUMB_MAX), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="WEBP", quality=80, method=4)
    return out.getvalue()


VIDEO_EXTS = {"mp4", "mov", "m4v", "webm", "mkv", "avi", "wmv", "flv", "mpeg", "mpg", "ts", "3gp"}


def time_local(paths, legacy):
    rows = []
    for p in paths:
        ext = p.rsplit(".", 1)[-1].lower()
        t0 = time.monotonic()
        if ext in VIDEO_EXTS:
            img, launches = (legacy_poster if legacy else lambda s: choose_poster(s, False))(p)
            data = to_webp(img) if img is not None else b""
        else:
            data, launches = to_webp(pathlib.Path(p).read_bytes()), 0
        rows.append({"file": os.path.basename(p), "seconds": round(time.monotonic() - t0, 2),
                     "ffmpeg_launches": launches, "thumb_kb": round(len(data) / 1024, 1)})
    return rows


def connect():
    from pymongo import MongoClient
    return MongoClient(os.environ["MONGO_URL"], serverSelectionTimeoutMS=10000)[os.environ["DB_NAME"]]


def r2():
    import boto3
    return boto3.client("s3", endpoint_url=os.environ["R2_ENDPOINT_URL"],
                        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
                        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"], region_name="auto")


QUERY = {"is_deleted": {"$ne": True}, "thumb_path": {"$exists": False}, "thumb_status": {"$ne": "failed"},
         "is_set": {"$ne": True}, "storage_path": {"$type": "string", "$ne": ""}}


def load_state(path):
    done = set()
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                done.add(json.loads(line)["id"])
            except (ValueError, KeyError):
                continue
    return done


def process(db, s3, bucket, app, m, max_attempts):
    key = m["storage_path"].lstrip("/")
    if m.get("media_type") == "video":
        url = s3.generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=300)
        img, _ = choose_poster(url, True)
        data = to_webp(img) if img is not None else None
    else:
        data = to_webp(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
    if not data:
        row = db.media.find_one_and_update({"_id": m["_id"]}, {"$inc": {"thumb_attempts": 1}},
                                           projection={"thumb_attempts": 1}, return_document=True)
        if int((row or {}).get("thumb_attempts") or 0) >= max_attempts:
            db.media.update_one({"_id": m["_id"], "thumb_path": {"$exists": False}}, {"$set": {
                "thumb_status": "failed", "thumb_error": "could not generate a thumbnail (unreadable file)",
                "thumb_failed_at": datetime.now(timezone.utc)}})
        return "failed"
    tpath = f"{app}/thumbs/{m.get('author_id')}/{uuid.uuid4()}.webp"
    s3.put_object(Bucket=bucket, Key=tpath, Body=data, ContentType="image/webp")
    db.thumbs.insert_one({"storage_path": tpath, "content_type": "image/webp", "is_deleted": False})
    res = db.media.update_one({"_id": m["_id"], "thumb_path": {"$exists": False}},
                              {"$set": {"thumb_path": tpath},
                               "$unset": {"thumb_status": "", "thumb_error": "", "thumb_attempts": ""}})
    return "done" if res.matched_count else "raced"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write thumbnails (default: dry run)")
    ap.add_argument("--limit", type=int, default=2000)
    ap.add_argument("--max-attempts", type=int, default=2)
    ap.add_argument("--pace", type=float, default=0.5, help="seconds to sleep between items")
    ap.add_argument("--state", default="thumbnail_backfill.state.jsonl")
    ap.add_argument("--video-seconds", type=float, default=12.0, help="estimate per remote video")
    ap.add_argument("--image-seconds", type=float, default=0.6, help="estimate per image")
    ap.add_argument("--time-local", nargs="*", help="time poster/thumbnail generation on local files and exit")
    ap.add_argument("--legacy", action="store_true", help="with --time-local, use the previous 8-launch policy")
    args = ap.parse_args(argv)

    if args.time_local:
        for row in time_local(args.time_local, args.legacy):
            print(json.dumps(row))
        return 0

    db = connect()
    state = pathlib.Path(args.state)
    done = load_state(state)
    rows = [r for r in db.media.find(QUERY, {"storage_path": 1, "media_type": 1, "author_id": 1})
            .sort("_id", -1).limit(args.limit) if str(r["_id"]) not in done]
    videos = sum(1 for r in rows if r.get("media_type") == "video")
    images = len(rows) - videos
    est = videos * args.video_seconds + images * args.image_seconds + len(rows) * args.pace
    print(json.dumps({"mode": "apply" if args.apply else "dry-run", "selected": len(rows), "videos": videos,
                      "images": images, "already_in_state": len(done), "estimated_minutes": round(est / 60, 1)}))
    if not args.apply:
        return 0
    s3, bucket, app = r2(), os.environ["R2_BUCKET_NAME"], os.environ.get("APP_NAME", "kinkvault")
    with state.open("a") as log:
        for i, m in enumerate(rows, 1):
            t0 = time.monotonic()
            try:
                outcome = process(db, s3, bucket, app, m, args.max_attempts)
            except Exception as error:  # keep going; the item stays selectable
                outcome = "error:" + type(error).__name__
            if outcome in ("done", "raced") or outcome == "failed":
                log.write(json.dumps({"id": str(m["_id"]), "outcome": outcome,
                                      "seconds": round(time.monotonic() - t0, 2)}) + "\n")
                log.flush()
            print(f"{i}/{len(rows)} {m['_id']} {outcome} {time.monotonic() - t0:.1f}s", flush=True)
            time.sleep(args.pace)
    return 0


if __name__ == "__main__":
    sys.exit(main())
