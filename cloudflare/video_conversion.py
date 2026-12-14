"""Install the admin video playback conversion job."""

RUNTIME = r'''
def _playback_video_probe(path):
    location = str(path)
    input_args = (["-protocol_whitelist", "https,tls,tcp,httpproxy", "-tls_verify", "1",
                   "-ca_file", "/etc/ssl/certs/ca-certificates.crt", "-rw_timeout", "5000000",
                   "-format_whitelist", "mov"] if location.startswith("https://") else
                  ["-protocol_whitelist", "file,pipe"])
    result = subprocess.run(
        ["ffprobe", "-v", "error", *input_args, "-show_streams", "-show_format", "-of", "json", location],
        capture_output=True, check=True, timeout=60)
    info = json.loads(result.stdout)
    streams = info.get("streams", [])
    video = next((stream for stream in streams if stream.get("codec_type") == "video"
                  and not stream.get("disposition", {}).get("attached_pic")), None)
    audio = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
    return video, audio, info.get("format", {})


def _playback_video_codec_ok(video):
    return (video.get("codec_name") == "h264" and video.get("pix_fmt") in ("yuv420p", "yuvj420p")
            and video.get("profile") in ("Baseline", "Constrained Baseline", "Main", "High"))


def _playback_audio_codec_ok(audio):
    return audio is None or (audio.get("codec_name") == "aac" and audio.get("profile") == "LC")


def _playback_mp4_ok(path, video, audio, container):
    return (video and path.lower().endswith((".mp4", ".m4v"))
            and "mp4" in container.get("format_name", "").split(",")
            and video.get("codec_tag_string") == "avc1"
            and _playback_video_codec_ok(video) and _playback_audio_codec_ok(audio))


def _convert_video_for_playback(source, output, video, audio):
    args = [_ffmpeg_bin(), "-nostdin", "-v", "error", "-xerror", "-y",
            "-protocol_whitelist", "file,pipe", "-threads", "2", "-i", str(source),
            "-map", f'0:{video["index"]}']
    if audio:
        args += ["-map", f'0:{audio["index"]}']
    if _playback_video_codec_ok(video):
        args += ["-c:v", "copy"]
    else:
        args += ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                 "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-filter_threads", "1", "-threads:v", "2"]
    if audio:
        args += ["-c:a", "copy"] if _playback_audio_codec_ok(audio) else [
            "-c:a", "aac", "-profile:a", "aac_low", "-b:a", "192k"]
    _run_ffmpeg(args + ["-tag:v", "avc1", "-movflags", "+faststart", str(output)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=7200)


def _video_playback_conversion_worker(item):
    sync = sync_db()
    path = item["storage_path"]
    match = {"_id": ObjectId(item["id"]), "storage_path": path, "media_type": "video",
             "is_deleted": {"$ne": True}, "is_set": {"$ne": True}}
    row = sync.media.find_one(match, {"video_playback.checked_path": 1, "author_id": 1})
    if not row or (row.get("video_playback") or {}).get("checked_path") == path:
        return True
    if not object_exists(path):
        return _PERM + "Original video is missing from storage"

    if path.lower().endswith((".mp4", ".m4v")):
        try:
            video, audio, container = _playback_video_probe(_video_frame_source(path, prefer_remote=True))
        except (subprocess.SubprocessError, ValueError):
            # Range reads are an optimization. Try a local copy before classifying the file.
            video, audio, container = None, None, {}
        if _playback_mp4_ok(path, video, audio, container):
            sync.media.update_one(match, {"$set": {"video_playback.checked_path": path, "content_type": "video/mp4"}})
            return True

    with tempfile.TemporaryDirectory(prefix="kv-playback-") as directory:
        source = Path(directory) / "source"
        try:
            stream_object_to_file(path, source)
            video, audio, container = _playback_video_probe(source)
        except FileNotFoundError:
            return _PERM + "Original video is missing from storage"
        except subprocess.CalledProcessError:
            return _PERM + "Could not read the video streams"
        if not video:
            return _PERM + "No video stream found"
        if _playback_mp4_ok(path, video, audio, container):
            sync.media.update_one(match, {"$set": {"video_playback.checked_path": path, "content_type": "video/mp4"}})
            return True
        output = Path(directory) / "playback.mp4"
        try:
            _convert_video_for_playback(source, output, video, audio)
            converted, converted_audio, _ = _playback_video_probe(output)
        except subprocess.CalledProcessError:
            return _PERM + "FFmpeg could not convert this video"
        if (not converted or not _playback_video_codec_ok(converted) or not _playback_audio_codec_ok(converted_audio)
                or (audio is not None and converted_audio is None) or output.stat().st_size == 0):
            return _PERM + "Converted file did not pass playback validation"
        size = output.stat().st_size
        candidate = f'{APP_NAME}/uploads/{row["author_id"]}/{uuid.uuid4().hex}.mp4'
        with output.open("rb") as stream:
            stored = put_object_stream(candidate, stream, "video/mp4", size)["path"]

    result = sync.media.update_one(match, {"$set": {
        "storage_path": stored, "size_bytes": size, "content_type": "video/mp4",
        "video_playback": {"checked_path": stored, "original_path": path},
    }})
    if not result.matched_count:
        delete_object(stored)
    return True


@api_router.post("/admin/backfill-video-playback")
async def admin_convert_videos(admin: dict = Depends(require_admin), limit: int = Query(100000, ge=1, le=100000),
                               media_id: Optional[str] = None):
    if not _distributed_media_enabled():
        raise HTTPException(status_code=503, detail="Media processor unavailable")
    query = {"is_deleted": {"$ne": True}, "is_set": {"$ne": True}, "media_type": "video",
             "storage_path": {"$type": "string", "$ne": ""}}
    scope = {"kind": "video-conversion"}
    prefix = "playback:"
    if media_id is not None:
        if not ObjectId.is_valid(media_id):
            raise HTTPException(status_code=400, detail="Invalid video ID")
        query["_id"] = ObjectId(media_id)
        if not await db.media.find_one(query, {"_id": 1}):
            raise HTTPException(status_code=404, detail="Standalone video not found")
        prefix += str(query["_id"]) + ":"
        scope["job_id"] = {"$regex": "^" + prefix}
    else:
        query["$expr"] = {"$ne": [{"$ifNull": ["$video_playback.checked_path", ""]}, "$storage_path"]}
        scope["job_id"] = {"$regex": "^playback:[^:]+$"}
    previous = await db.backfill_jobs.find_one(scope,
        {"job_id": 1, "status": 1}, sort=[("created_at", -1), ("_id", -1)])
    if previous and previous["status"] in ("running", "retrying"):
        return {"ok": True, "queued": None, "job_id": previous["job_id"]}
    job_id = prefix + uuid.uuid5(uuid.NAMESPACE_URL, prefix + (previous["job_id"] if previous else "")).hex
    return await run_in_threadpool(_queue_media_selection, "video-conversion", _video_playback_conversion_worker,
                                   query, limit, 1, 0, job_id=job_id)
'''


def install(out, replace_once):
    backend = out / "backend/server.py"
    anchor = '\n@api_router.post("/admin/backfill-archive")'
    replace_once(backend, anchor, RUNTIME + anchor)
    admin = out / "frontend/src/pages/Admin.jsx"
    replace_once(admin, '"archive-processing": "data",', '"archive-processing": "data", "video-conversion": "data",')
    replace_once(admin, '"archive-processing": "Archive Processing",',
                 '"archive-processing": "Archive Processing", "video-conversion": "Video conversion",')
    anchor = '        {isAdmin && <button type="button" className="kv-button" disabled={unlockingTitles}'
    replace_once(admin, anchor, '''        {isAdmin && <button type="button" className="kv-button" data-testid="convert-videos-btn"
          disabled={aiBackfilling} onClick={() => {
            if (window.confirm("Check archive videos for browser playback? Incompatible files get an MP4 copy. Originals are kept, and this job uses storage and Media processor time.")) {
              startJob("/admin/backfill-video-playback", "data", setAiBackfilling, "Video conversion", "No videos to check");
            }
          }}>Convert videos for playback</button>}
''' + anchor)

    detail = out / "frontend/src/pages/MediaDetail.jsx"
    anchor = '      <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]'
    replace_once(detail, anchor, """
      {user?.role === "admin" && media.media_type === "video" && !media.is_set && (
        <button type="button" className="kv-button mb-3" onClick={async () => {
          try {
            await api.post("/admin/backfill-video-playback", null, { params: { media_id: id, limit: 1 } });
            toast.info("Video queued for playback check. Track it in Background jobs.");
          } catch (error) {
            toast.error(formatApiError(error.response?.data?.detail) || "Could not queue the video");
          }
        }}>Convert for playback</button>
      )}
""" + anchor)
