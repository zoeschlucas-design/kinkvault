"""Wire iCloud Shared Album imports into the existing native import job."""
import shutil

ROUTES = '''
import icloud_shared


class ICloudAlbumRequest(BaseModel):
    url: str
    cursor: str = ""
    offset: int = 0

    def album_page(self):
        if not 0 <= self.offset < icloud_shared.MAX_ITEMS or len(self.cursor) > 8192:
            raise HTTPException(status_code=400, detail="Invalid iCloud album page.")
        return {"cursor": self.cursor, "offset": self.offset}


class ICloudImportRequest(ICloudAlbumRequest):
    ids: List[str] = []
    entire_album: bool = False
    album_media_type: str = "all"
    tags: str = ""
    private: bool = True


@api_router.post("/icloud/preview")
async def icloud_preview(req: ICloudAlbumRequest, response: StarletteResponse,
                         user: dict = Depends(get_current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return await run_in_threadpool(icloud_shared.list_album, req.url, page=req.album_page())
    except icloud_shared.AlbumError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None


def _icloud_album_job(link, tags, user_id, username, private, job_id, media_type):
    collection = sync_db().import_jobs
    job_oid = ObjectId(job_id)

    def cancelled():
        job = collection.find_one({"_id": job_oid}, {"cancel_requested": 1})
        return not job or bool(job.get("cancel_requested"))

    def pages():
        for title, page, batch in icloud_shared.iter_album_batches(link, cancelled, media_type):
            if not batch:
                continue
            result = collection.update_one(
                {"_id": job_oid, "cancel_requested": {"$ne": True}},
                {"$set": {"playlist_title": title, "updated_at": datetime.now(timezone.utc).isoformat()},
                 "$inc": {"total": len(batch)},
                 "$push": {"items": {"$each": [_icloud_job_item(item) for item in batch]}}},
            )
            if result.matched_count == 0:
                return
            for item in batch:
                yield {**item, "album_page": page}

    def download(item, tmpdir, progress=None):
        return icloud_shared.download_file(item, tmpdir, progress, album_link=link,
                                           page=item["album_page"])

    try:
        _drive_import_job(pages(), tags, user_id, username, private, job_id, download)
        if cancelled():
            collection.update_one({"_id": job_oid}, {"$set": {"status": "cancelled"}})
        else:
            collection.update_one(
                {"_id": job_oid, "total": 0},
                {"$set": {"status": "failed", "error": "No supported photos or videos were found."}},
            )
    except Exception as error:
        message = str(error) if isinstance(error, icloud_shared.AlbumError) else "Could not finish reading the iCloud album."
        collection.update_one({"_id": job_oid}, {"$set": {
            "status": "cancelled" if cancelled() else "failed", "error": message,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }})


def _icloud_job_item(item):
    return {"title": item["name"], "status": "queued", "media_id": None, "error": None, "pct": 0}


@api_router.post("/icloud/import")
async def icloud_import(req: ICloudImportRequest, background_tasks: BackgroundTasks,
                        user: dict = Depends(get_current_user)):
    if req.album_media_type not in ("all", "image"):
        raise HTTPException(status_code=400, detail="Invalid iCloud album media type.")
    if not req.entire_album and not 1 <= len(req.ids) <= icloud_shared.PAGE_SIZE:
        raise HTTPException(status_code=400, detail=f"Select up to {icloud_shared.PAGE_SIZE} files on this page.")
    try:
        if req.entire_album:
            icloud_shared.parse_link(req.url)
            album = {"source_title": "iCloud Shared Album", "items": []}
        else:
            album = await run_in_threadpool(icloud_shared.list_album, req.url, req.ids, page=req.album_page())
    except icloud_shared.AlbumError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    from functools import partial

    items = album["items"]
    now = datetime.now(timezone.utc).isoformat()
    job = {
        "user_id": str(user["_id"]), "source": "icloud_import", "entire_album": req.entire_album,
        "playlist_title": album["source_title"], "total": len(items), "done": 0, "failed": 0,
        "status": "running", "private": req.private, "created_at": now, "updated_at": now,
        "items": [_icloud_job_item(item) for item in items],
    }
    result = await db.import_jobs.insert_one(job)
    job_id = str(result.inserted_id)
    if req.entire_album:
        background_tasks.add_task(_icloud_album_job, req.url, req.tags[:2000], str(user["_id"]),
                                  user["username"], req.private, job_id,
                                  "image" if req.album_media_type == "image" else None)
        return {"ok": True, "entire_album": True, "job_id": job_id}
    background_tasks.add_task(_drive_import_job, items, req.tags[:2000], str(user["_id"]),
                              user["username"], req.private, job_id,
                              partial(icloud_shared.download_file, album_link=req.url, page=req.album_page()))
    return {"ok": True, "queued": len(items), "job_id": job_id}


'''


def install(root, out, replace_once):
    shutil.copyfile(root / "backend/icloud_shared.py", out / "backend/icloud_shared.py")
    server = out / "backend/server.py"
    original = "def _drive_import_job(items, tags, user_id, username, private=False, job_id=None):"
    replace_once(server, original, ROUTES + original.replace("job_id=None", "job_id=None, download=None"))
    replace_once(server, "dl = gdrive.download_file(it, GDRIVE_API_KEY, tmpdir, progress=_prog)",
                 "dl = (download(it, tmpdir, progress=_prog) if download else\n"
                 "                  gdrive.download_file(it, GDRIVE_API_KEY, tmpdir, progress=_prog))")
    replace_once(server, 'content_type = MIME.get(ext, it.get("mime_type") or default_ct)',
                 'content_type = dl.get("content_type") or MIME.get(ext, it.get("mime_type") or default_ct)')
    replace_once(server, '''                "source": "gdrive_import",
                "source_url": f"https://drive.google.com/file/d/{it.get('file_id')}",''',
                 '''                "source": "icloud_import" if download else "gdrive_import",
                "source_url": None if download else f"https://drive.google.com/file/d/{it.get('file_id')}",''')

    replace_once(server, '''        "items": j.get("items", []),
        "skipped_duplicates": j.get("skipped_duplicates", 0),''',
                 '''        "items": j.get("items", [])[-100:] if j.get("entire_album") else j.get("items", []),
        "entire_album": bool(j.get("entire_album")),
        "error": j.get("error") if j.get("entire_album") else None,
        "skipped_duplicates": j.get("skipped_duplicates", 0),''')
