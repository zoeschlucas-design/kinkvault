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
