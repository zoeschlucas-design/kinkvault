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
    ids: List[str]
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


@api_router.post("/icloud/import")
async def icloud_import(req: ICloudImportRequest, background_tasks: BackgroundTasks,
                        user: dict = Depends(get_current_user)):
    if not 1 <= len(req.ids) <= icloud_shared.PAGE_SIZE:
        raise HTTPException(status_code=400, detail=f"Select up to {icloud_shared.PAGE_SIZE} files on this page.")
    try:
        album = await run_in_threadpool(icloud_shared.list_album, req.url, req.ids, page=req.album_page())
    except icloud_shared.AlbumError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    from functools import partial

    items = album["items"]
    now = datetime.now(timezone.utc).isoformat()
    job = {
        "user_id": str(user["_id"]), "source": "icloud_import",
        "playlist_title": album["source_title"], "total": len(items), "done": 0, "failed": 0,
        "status": "running", "private": req.private, "created_at": now, "updated_at": now,
        "items": [{"title": item["name"], "status": "queued", "media_id": None,
                   "error": None, "pct": 0} for item in items],
    }
    result = await db.import_jobs.insert_one(job)
    job_id = str(result.inserted_id)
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
