"""Media pipeline performance patches (Dec 16 2026).

Appended to the generated backend/server.py after every other installer, so these
definitions replace the earlier ones by name. Module-level lookups (job workers,
background tasks, generate_and_store_thumb -> pick_video_poster_bytes) resolve at call time.

1. Thumbnail first: uploads get their poster/thumbnail before compression or transcoding.
2. Cheaper posters: one duration probe, at most 3 fast input seeks, stop at the first
   acceptable frame, portrait posters fit inside 640x640.
3. Thumbnail retry cap: after KV_THUMB_MAX_ATTEMPTS failures the item is marked
   thumb_status="failed" and the job item becomes permanent.
4. Large videos: remote signed-URL reads use bounded probes and fail fast; a per-job
   deadline (KV_MEDIA_JOB_TIMEOUT) caps every FFmpeg run inside upload processing.
5. AI: skip the vision call for items whose metadata is already complete or locked,
   unless the call is forced (refresh, archive, retag, forced backfill).
"""

RUNTIME = r'''

# --- Media pipeline performance (media_perf.install) ---
import threading as _kv_mp_threading

_kv_mp_local = _kv_mp_threading.local()
KV_POSTER_SCALE = "scale=w='if(gte(iw,ih),min(640,iw),-2)':h='if(gte(iw,ih),-2,min(640,ih))'"
KV_POSTER_MIN_SCORE = float(os.environ.get("KV_POSTER_MIN_SCORE", "35"))
KV_THUMB_MAX_ATTEMPTS = max(1, int(os.environ.get("KV_THUMB_MAX_ATTEMPTS", "2")))
KV_REMOTE_FRAME_TIMEOUT = 20
KV_REMOTE_PROBE_TIMEOUT = 15
KV_REMOTE_BUDGET = 60
KV_THUMB_FAILED_REASON = "could not generate a thumbnail (unreadable file)"


def _kv_media_job_timeout():
    try:
        return max(300, int(os.environ.get("KV_MEDIA_JOB_TIMEOUT", "3600")))
    except ValueError:
        return 3600


_kv_mp_run_ffmpeg_orig = _run_ffmpeg


def _run_ffmpeg(*args, **kwargs):
    """Clamp FFmpeg timeouts to the current media job deadline, when one is set."""
    deadline = getattr(_kv_mp_local, "deadline", None)
    if deadline is not None:
        remaining = deadline - time.monotonic()
        if remaining <= 1:
            cmd = args[0] if args else kwargs.get("args")
            raise subprocess.TimeoutExpired(cmd, 0)
        current = kwargs.get("timeout")
        kwargs["timeout"] = remaining if current is None else min(current, remaining)
    return _kv_mp_run_ffmpeg_orig(*args, **kwargs)


def _kv_remote_input_args():
    return ["-protocol_whitelist", "https,tls,tcp,httpproxy", "-tls_verify", "1",
            "-ca_file", "/etc/ssl/certs/ca-certificates.crt", "-rw_timeout", "5000000",
            "-seekable", "1", "-probesize", "1048576", "-analyzeduration", "2000000",
            "-format_whitelist", "mov,matroska,webm,avi,mpegts,flv,asf,mpeg,ogg"]


def _kv_probe_duration(source, remote):
    """One duration probe. Remote reads use HTTP range requests and a short timeout."""
    if not remote:
        return _video_duration(source)
    try:
        result = _run_ffmpeg(
            ["ffprobe", "-v", "error", *_kv_remote_input_args(), "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", source],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=KV_REMOTE_PROBE_TIMEOUT)
        value = float((result.stdout or b"").decode("ascii", "ignore").strip() or "nan")
        return value if value == value and value > 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _kv_poster_frame(source, ts, remote, timeout=20):
    """Decode one frame with input seeking (-ss before -i), fitted inside 640x640."""
    input_args = _kv_remote_input_args() if remote else ["-protocol_whitelist", "file,pipe"]
    try:
        result = _run_ffmpeg(
            [("ffmpeg" if remote else _ffmpeg_bin()), "-nostdin", "-v", "error", "-threads", "1",
             *input_args, "-ss", "%.2f" % max(0.0, ts), "-i", source, "-map", "0:V:0",
             "-frames:v", "1", "-vf", KV_POSTER_SCALE, "-q:v", "4",
             "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
        if result.returncode == 0 and result.stdout:
            with Image.open(io.BytesIO(result.stdout)) as frame:
                return frame.convert("RGB"), False
        return None, False
    except subprocess.TimeoutExpired:
        return None, True
    except (OSError, ValueError, subprocess.SubprocessError):
        return None, False


def _kv_poster_stamps(duration):
    if not duration:
        return [5.0, 1.0, 0.0]
    if duration < 4:
        return [duration / 2]
    # Skip intros/title cards; three spread-out candidates.
    return [duration * 0.25, duration * 0.5, duration * 0.75]


def _kv_choose_poster(source, remote):
    """Return (image, launches). At most one probe plus three seeks (plus a t=0 fallback)."""
    started = time.monotonic()
    launches = 1
    duration = _kv_probe_duration(source, remote)
    if remote and duration is None:
        stamps = [5.0]          # remote probe failed: one quick attempt, then give up
    else:
        stamps = _kv_poster_stamps(duration)
    best, best_score = None, -1.0
    for ts in stamps:
        if remote and time.monotonic() - started > KV_REMOTE_BUDGET:
            break
        frame, timed_out = _kv_poster_frame(source, ts, remote,
                                            KV_REMOTE_FRAME_TIMEOUT if remote else 20)
        launches += 1
        if frame is None:
            if remote and timed_out:
                break           # a stalled range read will not improve; fail fast
            continue
        score = _frame_score(frame)
        if score > best_score:
            best, best_score = frame, score
        if score >= KV_POSTER_MIN_SCORE:
            break
    if best is None and not remote and 0.0 not in stamps:
        best, _ = _kv_poster_frame(source, 0.0, False)
        launches += 1
    return best, launches


def pick_video_poster_bytes(storage_path: str, ext: str) -> Optional[bytes]:
    """Choose a representative content frame with as few FFmpeg launches as possible."""
    try:
        source = _video_frame_source(storage_path)
    except Exception:
        return None
    best, _ = _kv_choose_poster(source, source.startswith("https://"))
    if best is None:
        return None
    buf = io.BytesIO()
    best.convert("RGB").save(buf, format="JPEG", quality=85)
    return buf.getvalue()


_kv_mp_video_frames_orig = _video_frames


def _video_frames(storage_path: str, ext: str, n=4) -> list:
    """AI frames keep the 30/45/60 s sampling; remote reads are bounded and fail fast."""
    if n not in (None, "auto"):
        return _kv_mp_video_frames_orig(storage_path, ext, n)
    source = _video_frame_source(storage_path)
    if not source.startswith("https://"):
        return _kv_mp_video_frames_orig(storage_path, ext, n)
    started = time.monotonic()
    duration = _kv_probe_duration(source, True)
    seeks = [ts for ts in (30, 45, 60) if not duration or ts < duration] or [duration / 2]
    frames = []
    for ts in seeks:
        if time.monotonic() - started > KV_REMOTE_BUDGET:
            break
        frame, timed_out = _kv_poster_frame(source, ts, True, KV_REMOTE_FRAME_TIMEOUT)
        if frame is not None:
            frames.append(frame)
        elif timed_out:
            break
    if not frames and time.monotonic() - started <= KV_REMOTE_BUDGET:
        frame, _ = _kv_poster_frame(source, 0.0, True, KV_REMOTE_FRAME_TIMEOUT)
        if frame is not None:
            frames.append(frame)
    return frames


def _kv_thumb_path(media_id):
    row = sync_db().media.find_one({"_id": ObjectId(media_id)}, {"thumb_path": 1, "thumb_status": 1})
    return (row or {}).get("thumb_path")


def _kv_thumb_succeeded(media_id):
    sync_db().media.update_one({"_id": ObjectId(media_id)},
                               {"$unset": {"thumb_status": "", "thumb_error": "", "thumb_attempts": ""}})


def _kv_thumb_failed(media_id, reason=KV_THUMB_FAILED_REASON):
    sync_db().media.update_one({"_id": ObjectId(media_id), "thumb_path": {"$in": [None, ""]}},
                               {"$set": {"thumb_status": "failed", "thumb_error": reason,
                                         "thumb_failed_at": datetime.now(timezone.utc)}})


def _kv_ensure_thumb(media_id, user_id, media_type, path, ext):
    """Make the thumbnail only when the item has none. Returns True when one exists."""
    try:
        if _kv_thumb_path(media_id):
            return True
        if generate_and_store_thumb(media_id, user_id, media_type, path, ext):
            _kv_thumb_succeeded(media_id)
            return True
    except Exception as e:
        logger.error(f"Thumbnail failed for {media_id}: {e}")
    return False


def _kv_process_upload(media_id, user_id, media_type, storage_path, ext, prepare):
    """Thumbnail first, then compress/transcode under a deadline, then fill a missing thumbnail."""
    _kv_mp_local.deadline = time.monotonic() + _kv_media_job_timeout()
    try:
        first = _kv_ensure_thumb(media_id, user_id, media_type, storage_path, ext)
        path, use_ext = prepare()
    finally:
        _kv_mp_local.deadline = None
    if not first and not _kv_ensure_thumb(media_id, user_id, media_type, path, use_ext):
        _kv_thumb_failed(media_id)
    return path, use_ext


def process_video_media(media_id: str, user_id: str, storage_path: str, ext: str):
    """Background: poster first, then compress/transcode, then AI on the final file."""
    if _distributed_media_enabled() and os.environ.get("KV_PROCESSOR_ROLE", "web") == "web":
        _queue_uploaded_media(media_id)
        return
    def prepare():
        if COMPRESS_ENABLED:
            return compress_video(media_id, user_id, storage_path, ext)
        if ext in NEEDS_TRANSCODE_EXTS:
            return transcode_to_mp4(media_id, user_id, storage_path, ext)
        return storage_path, ext
    path, use_ext = _kv_process_upload(media_id, user_id, "video", storage_path, ext, prepare)
    try:
        if os.environ.get("KV_PROCESSOR_ROLE") != "media":
            analyze_media_ai(media_id, path, "video", use_ext)
    except Exception as e:
        logger.error(f"AI after transcode failed for {media_id}: {e}")
    _dup_queue_upload(media_id)
    _sr_queue_upload(media_id)


def process_image_media(media_id: str, user_id: str, storage_path: str, ext: str):
    """Background: thumbnail first, then compress, then AI on the final file."""
    if _distributed_media_enabled() and os.environ.get("KV_PROCESSOR_ROLE", "web") == "web":
        _queue_uploaded_media(media_id)
        return
    def prepare():
        if COMPRESS_ENABLED:
            return compress_image(media_id, user_id, storage_path, ext), ext
        return storage_path, ext
    path, use_ext = _kv_process_upload(media_id, user_id, "image", storage_path, ext, prepare)
    try:
        if os.environ.get("KV_PROCESSOR_ROLE") != "media":
            analyze_media_ai(media_id, path, "image", use_ext)
    except Exception as e:
        logger.error(f"AI failed for {media_id}: {e}")
    _dup_queue_upload(media_id)
    _sr_queue_upload(media_id)


def _thumb_worker(m):
    """Thumbnail job item with a retry cap; repeated failures become a permanent, visible state."""
    if not object_exists(m["storage_path"]):
        return "original file missing in storage"
    from pymongo import ReturnDocument
    sync = sync_db()
    oid = ObjectId(m["id"])
    current = sync.media.find_one({"_id": oid}, {"thumb_path": 1, "thumb_status": 1})
    if current and current.get("thumb_path"):
        return True
    if current and current.get("thumb_status") == "failed":
        return _PERM + KV_THUMB_FAILED_REASON + "; marked failed earlier"
    ext = m["storage_path"].rsplit(".", 1)[-1].lower()
    if generate_and_store_thumb(m["id"], m["author_id"], m.get("media_type", "image"),
                                m["storage_path"], ext):
        _kv_thumb_succeeded(m["id"])
        return True
    row = sync.media.find_one_and_update({"_id": oid}, {"$inc": {"thumb_attempts": 1}},
                                         projection={"thumb_attempts": 1},
                                         return_document=ReturnDocument.AFTER)
    attempts = int((row or {}).get("thumb_attempts") or 0)
    if attempts >= KV_THUMB_MAX_ATTEMPTS:
        _kv_thumb_failed(m["id"])
        return _PERM + KV_THUMB_FAILED_REASON + " after %d attempts" % attempts
    return KV_THUMB_FAILED_REASON


def _kv_ai_skip_reason(doc):
    """Why an automatic vision call is unnecessary for this record, or None."""
    title = doc.get("title", "")
    generic = _is_generic_title(title) or is_raw_filename_title(title)
    analyzed = doc.get("ai_analyzed") is True and doc.get("ai_metadata_status") in (None, "complete")
    has_tags = bool(doc.get("ai_tags") or doc.get("tags"))
    if analyzed and has_tags and not generic:
        return "complete"
    if doc.get("title_locked") is True and doc.get("studio_locked") is True and analyzed and has_tags:
        return "locked"
    return None


_kv_mp_analyze_orig = analyze_media_ai


def analyze_media_ai(media_id: str, storage_path: str, media_type: str, ext: str, raise_errors: bool = False,
                     refresh_metadata: bool = False, archive: bool = False, force: bool = False):
    if not (force or refresh_metadata or archive or getattr(_kv_mp_local, "force_ai", False)):
        try:
            doc = sync_db().media.find_one(
                {"_id": ObjectId(media_id), "storage_path": storage_path, "is_deleted": {"$ne": True}},
                {"title": 1, "ai_analyzed": 1, "ai_metadata_status": 1, "ai_tags": 1, "tags": 1,
                 "title_locked": 1, "studio_locked": 1})
        except PyMongoError:
            doc = None
        reason = _kv_ai_skip_reason(doc) if doc else None
        if reason:
            logger.info("Vision call skipped for %s: metadata %s", media_id, reason)
            return True
    return _kv_mp_analyze_orig(media_id, storage_path, media_type, ext, raise_errors=raise_errors,
                               refresh_metadata=refresh_metadata, archive=archive)


_kv_mp_retag_orig = _ai_retag_worker


def _ai_retag_worker(m, refresh_metadata=False):
    """Retag is an explicit re-run: never skipped as already complete."""
    _kv_mp_local.force_ai = True
    try:
        return _kv_mp_retag_orig(m, refresh_metadata=refresh_metadata)
    finally:
        _kv_mp_local.force_ai = False


def _ai_force_worker(m):
    """Forced AI backfill: re-run even when metadata is already complete."""
    _kv_mp_local.force_ai = True
    try:
        return _ai_worker(m)
    finally:
        _kv_mp_local.force_ai = False

# --- Upload MP4 skip, forced single-item AI, and thread sharing (Dec 16 2026) ---
KV_BROWSER_VIDEO = {"h264": ({"yuv420p", "yuvj420p"},
                             {"baseline", "constrained baseline", "main", "high"})}
KV_BROWSER_AUDIO = {("aac", "lc"), ("mp3", None)}


def _kv_probe_streams(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-show_streams",
         "-show_format", "-of", "json", str(path)],
        capture_output=True, timeout=60, check=True)
    info = json.loads(result.stdout)
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    return video, audio, info.get("format", {})


def _kv_faststart(path):
    """True when the moov atom precedes mdat (progressive playback)."""
    try:
        with open(path, "rb") as handle:
            while True:
                header = handle.read(8)
                if len(header) < 8:
                    return False
                size = int.from_bytes(header[:4], "big")
                kind = header[4:8]
                if kind == b"moov":
                    return True
                if kind == b"mdat":
                    return False
                if size == 1:
                    size = int.from_bytes(handle.read(8), "big")
                    handle.seek(size - 16, 1)
                elif size == 0:
                    return False
                else:
                    handle.seek(size - 8, 1)
    except (OSError, ValueError):
        return False


def _kv_browser_playable(path):
    """Return "ok", "remux" or None for an already browser-playable upload."""
    try:
        video, audio, fmt = _kv_probe_streams(path)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if not video:
        return None
    formats = set((fmt.get("format_name") or "").split(","))
    if not formats & {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"}:
        return None
    rule = KV_BROWSER_VIDEO.get(video.get("codec_name"))
    if not rule or video.get("pix_fmt") not in rule[0]:
        return None
    if (video.get("profile") or "").lower() not in rule[1]:
        return None
    if len(audio) > 1:
        return None
    for stream in audio:
        codec, profile = stream.get("codec_name"), (stream.get("profile") or "").lower()
        if not ((codec == "aac" and profile == "lc") or codec == "mp3"):
            return None
    return "ok" if _kv_faststart(path) else "remux"


_kv_mp_compress_video_orig = compress_video


def compress_video(media_id: str, user_id: str, storage_path: str, ext: str):
    """Keep uploads that already play in browsers; remux only to add faststart."""
    try:
        local = ensure_cached(storage_path)
        verdict = _kv_browser_playable(local)
    except Exception:
        verdict = None
    if verdict == "ok":
        sync_db().media.update_one({"_id": ObjectId(media_id)}, {"$set": {
            "compressed": "skipped", "size_bytes": os.path.getsize(local),
            "content_type": "video/mp4" if ext in ("mp4", "m4v") else "video/quicktime"}})
        logger.info("compress skip %s: already browser-playable", media_id)
        return storage_path, ext
    if verdict == "remux":
        out_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
                out_path = tmp.name
            _run_ffmpeg([_ffmpeg_bin(), "-nostdin", "-v", "error", "-y", "-protocol_whitelist", "file,pipe",
                         "-i", str(local), "-map", "0:V:0", "-map", "0:a?", "-c", "copy",
                         "-movflags", "+faststart", out_path],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=1800)
            if os.path.getsize(out_path) > 0 and _kv_faststart(out_path):
                size = os.path.getsize(out_path)
                with open(out_path, "rb") as handle:
                    put_object_stream(storage_path, handle, "video/mp4", size)
                sync_db().media.update_one({"_id": ObjectId(media_id)}, {"$set": {
                    "compressed": "remuxed", "content_type": "video/mp4", "size_bytes": size}})
                _invalidate_cache(storage_path)
                logger.info("remuxed %s for faststart without re-encoding", media_id)
                return storage_path, ext
        except Exception as e:
            logger.warning("faststart remux failed for %s (%s); re-encoding", media_id, type(e).__name__)
        finally:
            if out_path:
                try:
                    os.remove(out_path)
                except OSError:
                    pass
    return _kv_mp_compress_video_orig(media_id, user_id, storage_path, ext)


def _ai_data_config_worker(m):
    """Single-item AI Data Config: the thumbnail job, then a forced AI re-run."""
    return _ai_force_worker(m)


_kv_mp_single_config_orig = _queue_single_data_config


def _queue_single_data_config(media_id):
    _queue_media_selection("thumbnails", _thumb_worker,
        {"_id": ObjectId(media_id), "is_deleted": {"$ne": True}}, 1, 1, 0)
    _queue_media_selection("media-analysis", _ai_data_config_worker,
        {"_id": ObjectId(media_id), "is_deleted": {"$ne": True}}, 1, 1, 0)


def _kv_thread_budget():
    """Threads per FFmpeg encode so two parallel runs share the container's CPUs."""
    cpus = os.cpu_count() or 1
    return max(1, cpus // 2)


def _kv_add_threads(cmd):
    if not isinstance(cmd, (list, tuple)) or "libx264" not in cmd or "-threads" in cmd or len(cmd) < 2:
        return cmd
    cmd = list(cmd)
    cmd[-1:-1] = ["-threads", str(_kv_thread_budget())]
    return cmd


_kv_mp_run_ffmpeg_threads_prev = _run_ffmpeg


def _run_ffmpeg(*args, **kwargs):
    if args:
        args = (_kv_add_threads(args[0]),) + tuple(args[1:])
    elif "args" in kwargs:
        kwargs["args"] = _kv_add_threads(kwargs["args"])
    return _kv_mp_run_ffmpeg_threads_prev(*args, **kwargs)

'''

PATCHES = (
    ('            analyze_media_ai(media_id, sp, mt, ext)\n',
     '            analyze_media_ai(media_id, sp, mt, ext, force=True)\n',
     "single-item AI Data Config forces a re-run"),
    ('    q = {"is_deleted": {"$ne": True}, "thumb_path": {"$exists": False}}\n',
     '    q = {"is_deleted": {"$ne": True}, "thumb_path": {"$exists": False}, "thumb_status": {"$ne": "failed"}}\n',
     "thumbnail backfill skips failed items"),
    ('target=_fetch_and_backfill, args=(job_id, q, _ai_worker, limit,',
     'target=_fetch_and_backfill, args=(job_id, q, (_ai_force_worker if force else _ai_worker), limit,',
     "forced AI backfill bypasses the complete-metadata skip"),
    ('        "processing": bool(m.get("media_type") == "video" and not m.get("thumb_path")),\n',
     '        "processing": bool(m.get("media_type") == "video" and not m.get("thumb_path") and m.get("thumb_status") != "failed"),\n'
     '        "thumb_status": m.get("thumb_status"),\n',
     "serialized thumbnail state"),
)


def patch_server(source):
    for old, new, label in PATCHES:
        if source.count(old) != 1:
            raise RuntimeError("media_perf: unexpected server source for " + label)
        source = source.replace(old, new, 1)
    if "# --- Media pipeline performance (media_perf.install) ---" in source:
        raise RuntimeError("media_perf: already installed")
    return source.rstrip("\n") + "\n" + RUNTIME


def install(root, out):
    backend = out / "backend" / "server.py"
    backend.write_text(patch_server(backend.read_text(encoding="utf-8")), encoding="utf-8")
