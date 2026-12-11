"""Install RapidSeedbox routes into the native production build."""
import shutil

def install(root,out):
    shutil.copyfile(root/"backend/rapidseedbox.py",out/"backend/rapidseedbox.py")
    shutil.copyfile(root/"frontend/src/pages/RemoteImport.jsx",out/"frontend/src/pages/RemoteImport.jsx")
    p=out/"backend/server.py"
    s=p.read_text()
    start=s.index("import seedr as seedr_mod")
    end=s.index("async def _archive_query",start)
    block=s[start:end].replace("seedr","rapidseedbox").replace("Seedr","RapidSeedbox")
    block=block.replace("Depends(require_staff)","Depends(require_admin)").replace("bool(req.private)","True")
    block=block.replace('detail=str(e)','detail="Remote operation failed"').replace('error=str(e)','error="Remote transfer failed"')
    block=block.replace('Add your RapidSeedbox login in Settings.','Configure server-side SFTP credentials.')
    block=block.replace('and it.get("folder_id"):',':').replace('it["folder_id"])','it.get("folder_id"))')
    block=block.replace('size = os.path.getsize(local_path)', '''size = os.path.getsize(local_path)
            digest = dl["file_hash"]
            existing = sync.media.find_one({"file_hash": digest, "author_id": user_id, "is_deleted": {"$ne": True}}, {"_id": 1})
            if existing:
                _job_item(i, "done", media_id=str(existing["_id"]), pct=100, inc={"done": 1})
                continue''')
    block=block.replace('"storage_path": result["path"],','"storage_path": result["path"],\n                "file_hash": digest,')
    block=block.replace('for i, it in enumerate(items):','for i, it in enumerate(items):\n        prior = sync.import_jobs.find_one({"_id": job_oid}, {"items": 1})\n        if prior and prior["items"][i]["status"] == "done":\n            continue')
    block=block.replace('"source": "rapidseedbox_import",\n        "playlist_title"', '"source": "rapidseedbox_import",\n        "remote_items": items,\n        "remote_tags": req.tags or "",\n        "remote_username": staff["username"],\n        "playlist_title"')
    block += "\n@api_router.post(\"/rapidseedbox/jobs/{job_id}/resume\")\nasync def rapidseedbox_resume(job_id: str, background_tasks: BackgroundTasks, admin: dict = Depends(require_admin)):\n    if not rapidseedbox_mod.enabled():\n        raise HTTPException(status_code=503, detail=\"Remote source unavailable\")\n    if not ObjectId.is_valid(job_id):\n        raise HTTPException(status_code=404, detail=\"Job not found\")\n    query = {\"_id\": ObjectId(job_id), \"user_id\": str(admin[\"_id\"]), \"source\": \"rapidseedbox_import\",\n             \"status\": {\"$in\": [\"failed\", \"cancelled\", \"completed\", \"interrupted\"]}, \"remote_items\": {\"$exists\": True}}\n    job = await db.import_jobs.find_one(query)\n    if not job:\n        raise HTTPException(status_code=409, detail=\"Job unavailable for resume\")\n    items = job[\"items\"]\n    if all(it[\"status\"] == \"done\" for it in items):\n        raise HTTPException(status_code=409, detail=\"All files already imported\")\n    reset = {\"status\": \"running\", \"cancel_requested\": False, \"failed\": 0,\n             \"done\": sum(it[\"status\"] == \"done\" for it in items), \"updated_at\": datetime.now(timezone.utc).isoformat()}\n    for i,it in enumerate(items):\n        if it[\"status\"] != \"done\":\n            reset.update({f\"items.{i}.status\": \"queued\", f\"items.{i}.pct\": 0, f\"items.{i}.error\": None})\n    result = await db.import_jobs.update_one(query, {\"$set\": reset})\n    if not result.modified_count:\n        raise HTTPException(status_code=409, detail=\"Job already resumed\")\n    background_tasks.add_task(_rapidseedbox_import_job, job[\"remote_items\"], job.get(\"remote_tags\",\"\"),\n                              str(admin[\"_id\"]), admin[\"username\"], True, job_id)\n    return {\"ok\": True, \"job_id\": job_id}\n\n@api_router.get(\"/rapidseedbox/jobs\")\nasync def rapidseedbox_jobs(admin: dict = Depends(require_admin)):\n    rows = await db.import_jobs.find({\"source\":\"rapidseedbox_import\",\"user_id\":str(admin[\"_id\"])},\n                                    {\"status\":1,\"total\":1,\"done\":1,\"failed\":1,\"created_at\":1}).sort(\"created_at\",-1).limit(20).to_list(20)\n    return [{\"job_id\":str(row.pop(\"_id\")), **row} for row in rows]\n"
    p.write_text(s[:end]+block+s[end:])
    p=out/"backend/requirements-test.txt"
    p.write_text(p.read_text()+"\nparamiko>=3.5,<5\n")
    p=out/"frontend/src/App.js"
    s=p.read_text()
    anchor='import SeedrImport from "@/pages/SeedrImport";'
    if anchor not in s:
        raise RuntimeError("Remote import route anchor missing")
    s=s.replace(anchor,anchor+'\nimport RemoteImport from "@/pages/RemoteImport";',1)
    anchor='        <Route path="/import/seedr" element={<ProtectedRoute><SeedrImport /></ProtectedRoute>} />'
    if anchor not in s:
        raise RuntimeError("Remote import route missing")
    p.write_text(s.replace(anchor,anchor+'\n        <Route path="/import/rapidseedbox" element={<ProtectedRoute adminOnly><RemoteImport /></ProtectedRoute>} />',1))
    p=out/"frontend/src/components/Layout.jsx"
    s=p.read_text()
    lines=s.splitlines(keepends=True)
    count=0
    for i,line in reversed(list(enumerate(lines))):
        if 'to="/import/seedr"' not in line:
            continue
        new=line.replace('/import/seedr','/import/rapidseedbox').replace('Seedr import','Remote Import').replace('seedr','rapidseedbox')
        if '{user &&' in new:
            new=new.replace('{user &&','{user && user.role === "admin" &&',1)
        else:
            new='{user.role === "admin" && ('+new.strip()+')}\n'
        lines.insert(i+1,new)
        count+=1
    if count!=2:
        raise RuntimeError("Remote import navigation anchors changed")
    p.write_text("".join(lines))
