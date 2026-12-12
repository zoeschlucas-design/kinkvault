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
    block=block.replace("Depends(require_staff)","Depends(require_admin)").replace("bool(req.private)","False")
    block=block.replace('detail=str(e)','detail=_remote_error(e)').replace('error=str(e)','error="Remote transfer failed"')
    block=block.replace('Add your RapidSeedbox login in Settings.','Configure server-side SFTP credentials.')
    block=block.replace('and it.get("folder_id"):',':').replace('it["folder_id"])','it.get("folder_id"))')
    block=block.replace('bool(private)', 'False')
    import_start = block.index('async def rapidseedbox_import(')
    job_start = block.index('def _rapidseedbox_import_job(', import_start)
    route = block[import_start:job_start]
    old_limit = '    except Exception as e:\n        raise HTTPException(status_code=502, detail=_remote_error(e))\n    items = items[:1000]'
    if route.count(old_limit) != 1:
        raise RuntimeError("RapidSeedbox import limit anchor missing")
    route = route.replace(old_limit, '            rapidseedbox_mod.check_file_limit(len(items))\n'
        '    except rapidseedbox_mod.ImportSelectionLimit as e:\n'
        '        raise HTTPException(status_code=400, detail=str(e))\n'
        '    except Exception as e:\n        raise HTTPException(status_code=502, detail=_remote_error(e))')
    route = route.replace('    res = await db.import_jobs.insert_one(job)', '    from bson import BSON\n    if len(BSON.encode(job)) > 8 * 1024 * 1024:\n        raise HTTPException(status_code=400, detail="Import manifest exceeds safe storage size. Nothing was queued.")\n    res = await db.import_jobs.insert_one(job)')
    block = block[:import_start] + route + block[job_start:]
    block=block.replace('size = os.path.getsize(local_path)', '''size = os.path.getsize(local_path)
            digest = dl["file_hash"]
            claim = user_id + ":" + digest
            from pymongo.errors import DuplicateKeyError
            try:
                sync.remote_hash_claims.insert_one({"_id":claim,"job":job_id,"item":i})
            except DuplicateKeyError:
                existing = sync.media.find_one({"author_id":user_id,"file_hash":digest,"is_deleted":{"$ne":True}})
                if existing:
                    _job_item(i,"done",media_id=str(existing["_id"]),pct=100,inc={"done":1})
                    return
                raise RuntimeError("Duplicate transfer already in progress")
            existing = sync.media.find_one({"author_id":user_id,"file_hash":digest,"is_deleted":{"$ne":True}})
            if existing:
                _job_item(i,"done",media_id=str(existing["_id"]),pct=100,inc={"done":1})
                return''')
    block=block.replace('"storage_path": result["path"],','"storage_path": result["path"],\n                "file_hash": digest,')
    block=block.replace('    for i, it in enumerate(items):','    def transfer(i,it):\n        claim = None\n        prior = sync.import_jobs.find_one({"_id":job_oid},{"items":{"$slice":[i,1]}})\n        if prior and prior.get("items") and prior["items"][0]["status"] == "done":\n            return')
    block=block.replace('            shutil.rmtree(tmpdir, ignore_errors=True)','            if claim:\n                sync.remote_hash_claims.delete_one({"_id":claim,"job":job_id,"item":i})\n            shutil.rmtree(tmpdir, ignore_errors=True)')
    block=block.replace('    _job_set({"status": "cancelled" if _cancelled() else "completed"})','    from concurrent.futures import ThreadPoolExecutor\n    with ThreadPoolExecutor(max_workers=10) as pool:\n        for start in range(0, len(items), 100):\n            if _cancelled():\n                break\n            for _ in pool.map(lambda pair: transfer(*pair), enumerate(items[start:start+100], start)):\n                pass\n    _job_set({"status": "cancelled" if _cancelled() else "completed"})')
    block=block.replace('"source": "rapidseedbox_import",\n        "playlist_title"', '"source": "rapidseedbox_import",\n        "remote_items": items,\n        "remote_tags": req.tags or "",\n        "remote_username": staff["username"],\n        "playlist_title"')
    old_processing = "            try:\n                if mtype == \"video\":\n                    process_video_media(mid, user_id, result[\"path\"], ext)\n                else:\n                    process_image_media(mid, user_id, result[\"path\"], ext)\n            except Exception as e:\n                logger.error(f\"RapidSeedbox import processing failed for {mid}: {e}\")"
    if old_processing not in block:
        raise RuntimeError("Remote processing anchor missing")
    block = block.replace(old_processing, "            sync.media.update_one({\"_id\":res.inserted_id},{\"$set\":{\"remote_processing\":{\"status\":\"queued\",\"ext\":ext,\"attempts\":0}}})", 1)
    block = block.replace('"file_hash": digest,', '"file_hash": digest,\n                "remote_processing": {"status":"queued","ext":ext,"attempts":0},')
    block = block.replace("            sync.media.update_one({\"_id\":res.inserted_id},{\"$set\":{\"remote_processing\":{\"status\":\"queued\",\"ext\":ext,\"attempts\":0}}})", "", 1)
    block += "\nasync def _remote_media_loop():\n    import asyncio\n    from datetime import timedelta\n    from pymongo import ReturnDocument\n    def process_one():\n        sync=sync_db()\n        now=datetime.now(timezone.utc)\n        row=sync.media.find_one_and_update({\"source\":\"rapidseedbox_import\",\"is_deleted\":{\"$ne\":True},\"remote_processing.attempts\":{\"$lt\":3},\"$or\":[{\"remote_processing.status\":\"queued\"},{\"remote_processing.status\":\"running\",\"remote_processing.started\":{\"$lt\":(now-timedelta(hours=2)).isoformat()}}]}, {\"$set\":{\"remote_processing.status\":\"running\",\"remote_processing.started\":now.isoformat()},\"$inc\":{\"remote_processing.attempts\":1}},return_document=ReturnDocument.AFTER)\n        if not row: return False\n        try:\n            fn=process_video_media if row[\"media_type\"]==\"video\" else process_image_media\n            fn(str(row[\"_id\"]),row[\"author_id\"],row[\"storage_path\"],row[\"remote_processing\"][\"ext\"])\n            sync.media.update_one({\"_id\":row[\"_id\"]},{\"$set\":{\"remote_processing.status\":\"done\"}})\n        except Exception:\n            logger.exception(\"Remote media processing failed\")\n            sync.media.update_one({\"_id\":row[\"_id\"]},{\"$set\":{\"remote_processing.status\":\"failed\" if row[\"remote_processing\"][\"attempts\"]>=3 else \"queued\"}})\n        return True\n    while True:\n        try:\n            worked=await asyncio.to_thread(process_one)\n            await asyncio.sleep(1 if worked else 10)\n        except Exception:\n            logger.exception(\"Remote media queue failed\")\n            await asyncio.sleep(30)\n"
    block += "\n@api_router.post(\"/rapidseedbox/jobs/{job_id}/resume\")\nasync def rapidseedbox_resume(job_id: str, background_tasks: BackgroundTasks, admin: dict = Depends(require_admin)):\n    if not rapidseedbox_mod.enabled():\n        raise HTTPException(status_code=503, detail=\"Remote source unavailable\")\n    if not ObjectId.is_valid(job_id):\n        raise HTTPException(status_code=404, detail=\"Job not found\")\n    query = {\"_id\": ObjectId(job_id), \"user_id\": str(admin[\"_id\"]), \"source\": \"rapidseedbox_import\",\n             \"status\": {\"$in\": [\"failed\", \"cancelled\", \"completed\", \"interrupted\"]}, \"remote_items\": {\"$exists\": True}}\n    job = await db.import_jobs.find_one(query)\n    if not job:\n        raise HTTPException(status_code=409, detail=\"Job unavailable for resume\")\n    items = job[\"items\"]\n    if all(it[\"status\"] == \"done\" for it in items):\n        raise HTTPException(status_code=409, detail=\"All files already imported\")\n    reset = {\"status\": \"running\", \"cancel_requested\": False, \"failed\": 0,\n             \"done\": sum(it[\"status\"] == \"done\" for it in items), \"updated_at\": datetime.now(timezone.utc).isoformat()}\n    for i,it in enumerate(items):\n        if it[\"status\"] != \"done\":\n            reset.update({f\"items.{i}.status\": \"queued\", f\"items.{i}.pct\": 0, f\"items.{i}.error\": None})\n    result = await db.import_jobs.update_one(query, {\"$set\": reset})\n    if not result.modified_count:\n        raise HTTPException(status_code=409, detail=\"Job already resumed\")\n    background_tasks.add_task(_rapidseedbox_import_job, job[\"remote_items\"], job.get(\"remote_tags\",\"\"),\n                              str(admin[\"_id\"]), admin[\"username\"], True, job_id)\n    return {\"ok\": True, \"job_id\": job_id}\n\n@api_router.get(\"/rapidseedbox/jobs\")\nasync def rapidseedbox_jobs(admin: dict = Depends(require_admin)):\n    rows = await db.import_jobs.find({\"source\":\"rapidseedbox_import\",\"user_id\":str(admin[\"_id\"])},\n                                    {\"status\":1,\"total\":1,\"done\":1,\"failed\":1,\"created_at\":1}).sort(\"created_at\",-1).limit(20).to_list(20)\n    return [{\"job_id\":str(row.pop(\"_id\")), **row} for row in rows]\n"
    block += "\nimport json as _remote_json\nimport os as _remote_os\nfrom cryptography.fernet import Fernet as _RemoteFernet\n\ndef _remote_cipher():\n    key = _remote_os.environ.get(\"RAPIDSEEDBOX_ENCRYPTION_KEY\")\n    if not key:\n        import hashlib, hmac, base64\n        secret = _remote_os.environ[\"JWT_SECRET\"].encode(\"utf-8\")\n        key = base64.urlsafe_b64encode(hmac.new(secret, b\"kinkvault/rapidseedbox/credentials/v1\", hashlib.sha256).digest()).decode(\"ascii\")\n    return _RemoteFernet(key.encode(\"ascii\"))\n\ndef _load_remote_settings():\n    row = sync_db().remote_connections.find_one({\"_id\":\"rapidseedbox\"})\n    if not row:\n        return None\n    return _remote_json.loads(_remote_cipher().decrypt(row[\"encrypted\"].encode(\"ascii\")))\n\nrapidseedbox_mod.configure_loader(_load_remote_settings)\n\nclass RapidSeedboxConnectionRequest(BaseModel):\n    host: str\n    port: int = 22\n    username: str\n    password: str\n    root: str = \".\"\n    host_key: str = \"\"\n    protocol: str = \"sftp\"\n\n@api_router.post(\"/rapidseedbox/connect\")\nasync def rapidseedbox_connect(req: RapidSeedboxConnectionRequest, admin: dict = Depends(require_admin)):\n    import asyncio\n    config = req.model_dump() if hasattr(req,\"model_dump\") else req.dict()\n    if config[\"protocol\"] not in (\"https\",\"sftp\"):\n        raise HTTPException(status_code=400, detail=\"Unsupported protocol\")\n    if any(len(str(value)) > 4096 for value in config.values()):\n        raise HTTPException(status_code=400, detail=\"Invalid connection settings\")\n    try:\n        cipher = _remote_cipher()\n    except Exception:\n        raise HTTPException(status_code=503, detail=\"Credential encryption is not configured\")\n    try:\n        await asyncio.to_thread(rapidseedbox_mod.test_connection, config)\n    except Exception as exc:\n        raise HTTPException(status_code=400, detail=_remote_error(exc))\n    encrypted = cipher.encrypt(_remote_json.dumps(config).encode()).decode(\"ascii\")\n    await db.remote_connections.update_one({\"_id\":\"rapidseedbox\"}, {\"$set\":{\"encrypted\":encrypted}}, upsert=True)\n    return {\"configured\":True}\n"
    block += "\n@api_router.get(\"/rapidseedbox/host-key\")\nasync def rapidseedbox_host_key(host: str, port: int = 22, admin: dict = Depends(require_admin)):\n    try:\n        return await run_in_threadpool(rapidseedbox_mod.discover_host_key, host, port)\n    except Exception as exc:\n        import socket\n        logger.exception(\"SSH host key discovery failed\")\n        if isinstance(exc, ModuleNotFoundError):\n            detail = \"SSH dependency missing from backend container\"\n        elif isinstance(exc, TimeoutError):\n            detail = \"SSH connection timed out; check port and server firewall\"\n        elif isinstance(exc, ConnectionRefusedError):\n            detail = \"SSH port refused the connection\"\n        elif isinstance(exc, OSError):\n            detail = \"Network connection to SSH server failed\"\n        elif isinstance(exc, ValueError):\n            detail = \"Invalid public SSH endpoint\"\n        else:\n            detail = \"SSH discovery failed (\" + type(exc).__name__ + \"). Check backend logs for details.\"\n        raise HTTPException(status_code=400, detail=detail)\n"
    block += "\nasync def _remote_recovery_loop():\n    import asyncio\n    while True:\n        try:\n            if rapidseedbox_mod.enabled():\n                query={\"source\":\"rapidseedbox_import\",\"status\":\"interrupted\",\"cancel_requested\":{\"$ne\":True},\"remote_items\":{\"$exists\":True}}\n                job=await db.import_jobs.find_one(query)\n                if job:\n                    owner=await db.users.find_one({\"_id\":ObjectId(job[\"user_id\"]),\"role\":\"admin\"})\n                    if not owner:\n                        await db.import_jobs.update_one({**query,\"_id\":job[\"_id\"]},{\"$set\":{\"status\":\"failed\"}})\n                    else:\n                        reset={\"status\":\"running\",\"failed\":0,\"done\":sum(x[\"status\"]==\"done\" for x in job[\"items\"]),\"updated_at\":datetime.now(timezone.utc).isoformat()}\n                        for i,item in enumerate(job[\"items\"]):\n                            if item[\"status\"]!=\"done\":\n                                reset.update({f\"items.{i}.status\":\"queued\",f\"items.{i}.pct\":0,f\"items.{i}.error\":None})\n                        result=await db.import_jobs.update_one({**query,\"_id\":job[\"_id\"]},{\"$set\":reset})\n                        if result.modified_count:\n                            await db.remote_hash_claims.delete_many({\"job\":str(job[\"_id\"])})\n                            await asyncio.to_thread(_rapidseedbox_import_job,job[\"remote_items\"],job.get(\"remote_tags\",\"\"),job[\"user_id\"],owner[\"username\"],True,str(job[\"_id\"]))\n        except Exception:\n            logger.exception(\"Remote recovery iteration failed\")\n        await asyncio.sleep(60)\n"
    block += "\ndef _remote_error(exc):\n    import requests\n    logger.exception(\"Remote import operation failed\")\n    if isinstance(exc, requests.exceptions.SSLError):\n        return \"HTTPS certificate verification failed\"\n    if isinstance(exc, requests.exceptions.Timeout):\n        return \"HTTPS request timed out\"\n    if isinstance(exc, requests.exceptions.ConnectionError):\n        return \"HTTPS network connection failed\"\n    if isinstance(exc, ValueError):\n        message = str(exc)\n        if message.startswith(\"HTTPS downloads returned HTTP \") and message.rsplit(\" \",1)[-1].isdigit():\n            return message\n        if message in (\"No recognizable directory links; verify downloads URL\",\"Directory listing too large\",\"Invalid relative path\",\"Invalid remote path\",\"Remote path outside import root\",\"Non-public endpoint\",\"Use a valid seedbox.vip HTTPS downloads URL\"):\n            return message\n    return \"Remote operation failed (\"+type(exc).__name__+\")\"\n"
    block += "\ndef _remote_publish_filter(admin):\n    return {\"source\":\"rapidseedbox_import\",\"author_id\":str(admin[\"_id\"]),\"media_type\":\"video\",\"is_private\":True,\"is_deleted\":{\"$ne\":True},\"hidden\":{\"$ne\":True}}\n\n@api_router.get(\"/rapidseedbox/publish-videos\")\nasync def remote_publish_count(admin: dict = Depends(require_admin)):\n    return {\"count\":await db.media.count_documents(_remote_publish_filter(admin))}\n\n@api_router.post(\"/rapidseedbox/publish-videos\")\nasync def remote_publish_videos(admin: dict = Depends(require_admin)):\n    result=await db.media.update_many(_remote_publish_filter(admin),{\"$set\":{\"is_private\":False}})\n    logger.info(\"Remote bulk publish admin=%s count=%s\",str(admin[\"_id\"]),result.modified_count)\n    return {\"published\":result.modified_count}\n"
    p.write_text(s[:end]+block+s[end:]+"\n@app.on_event(\"startup\")\nasync def _start_remote_recovery():\n    import asyncio, os\n    if os.environ.get('KV_PROCESSOR_ROLE', 'web') != 'web':\n        return\n    app.state.remote_recovery_task = asyncio.create_task(_remote_recovery_loop())\n    app.state.remote_media_task = asyncio.create_task(_remote_media_loop())\n")
    p=out/"backend/requirements-test.txt"
    p.write_text(p.read_text()+"\nparamiko>=3.5,<5\ncryptography>=44\n")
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
