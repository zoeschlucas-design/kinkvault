"""Integrate member routes into the generated shared web server."""
import shutil


def install(root, out):
    frontend = out / "frontend"
    lib = frontend / "src/lib"
    shutil.copyfile(root / "cloudflare/iphone.mjs", lib / "iphone.mjs")
    for asset in ("rope", "pending", "person"):
        name = "iphone-" + asset + ".svg"
        shutil.copyfile(root / "cloudflare" / name, frontend / "public" / name)
    api = lib / "api.js"
    api.write_text('import { installPhone } from "./iphone.mjs";\n' + api.read_text() + '\ninstallPhone(api);\n')
    settings = frontend / "src/pages/Settings.jsx"
    source = settings.read_text()
    if source.count("<PrivacySettings />") != 1:
        raise ValueError("Missing shared Settings screen")
    settings.write_text(source.replace("<PrivacySettings />", """
      {window.webkit?.messageHandlers?.kinkvault && <button type="button" className="mx-btn"
        onClick={() => window.webkit.messageHandlers.kinkvault.postMessage("settings")}>This iPhone · Lock, uploads and account</button>}
      <PrivacySettings />"""))
    backend = out / 'backend'
    for name in ('mobile', 'apns', 'mobile_scan', 'mobile_chat'):
        shutil.copyfile(root / 'cloudflare' / (name+'.py'), backend / (name+'.py'))
    path = backend / 'server.py'
    s = path.read_text(encoding='utf-8')

    def replace(old, new):
        nonlocal s
        if s.count(old) != 1:
            raise ValueError(f'Cloud source changed near {old[:60]}')
        s = s.replace(old, new)
    def splice(start, end, new):
        i = s.index(start)
        replace(s[i:s.index(end, i+len(start))], new)

    from cloudflare.chat_install import install as install_chat
    install_chat(frontend, replace, splice)
    splice('async def toggle_follow(', '    if existing:', '''async def toggle_follow(user_id: str, user: dict = Depends(get_current_user)):
    if user_id == str(user["_id"]):
        raise HTTPException(status_code=400, detail="Cannot follow yourself")
    uid = str(user["_id"])
    if user_id in await _blocked_pair_ids(uid):
        raise HTTPException(403, "Unavailable")
    target = await db.users.find_one({"_id": ObjectId(user_id)}) if ObjectId.is_valid(user_id) else None
    if not target:
        raise HTTPException(404, "Unknown account")
    existing = await db.follows.find_one({"follower_id": uid, "following_id": user_id})
    if not existing and target.get("approve_followers"):
        return await mobile.request_access(db, uid, user_id, "follow")
''')
    splice('async def logout(response:', '    response.delete_cookie("access_token"', '''async def logout(response: Response, request: Request):
    try:
        user = await get_current_user(request)
        await mobile.revoke(db, str(user["_id"]), request.state.sid)
    except HTTPException:
        pass
''')
    splice('async def _publish_due_drafts()', 'async def _send_weekly_digest()', '''async def _publish_due_drafts():
    now = datetime.now(timezone.utc).isoformat()
    due = await db.media.find({"is_private": True, "publish_at": {"$ne": None, "$lte": now}}).to_list(500)
    for m in due:
        claim = await db.media.update_one({"_id": m["_id"], "is_private": True, "publish_at": m["publish_at"],
            "hidden": {"$ne": True}, "is_deleted": {"$ne": True}},
            {"$set": {"is_private": False}, "$unset": {"publish_at": ""}})
        if not claim.modified_count:
            continue
        fresh = await db.media.find_one({"_id": m["_id"]})
        author = await db.users.find_one({"_id": ObjectId(m["author_id"])}) if ObjectId.is_valid(m.get("author_id", "")) else None
        if author:
            await _sync_post_people(fresh, author)
        await notify_new_post(fresh)

''')
    splice('async def upload_init(', 'async def _create_uploaded_media(', '''async def upload_init(req: ChunkInitReq, user: dict = Depends(get_current_user)):
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="Title required")
    upload_id = uuid.uuid4().hex
    logger.info(f"upload/init user={user['_id']} role={user.get('role','user')} file={req.filename!r} size={req.size} upload_id={upload_id}")
    if req.publish_at and (not req.publish_at.tzinfo or req.publish_at <= datetime.now(timezone.utc)):
        raise HTTPException(400, "Choose a future publish time")
    await db.upload_sessions.insert_one({
        "upload_id": upload_id, "user_id": str(user["_id"]), "username": user["username"],
        "publish_at": req.publish_at.astimezone(timezone.utc).isoformat() if req.publish_at else None,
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
    # Claim assembly across workers. Retain chunks on storage failures for resumption.
    claimed = await db.upload_sessions.update_one({"_id": session["_id"], "assembling": {"$ne": True}},
                                                   {"$set": {"assembling": True}})
    if not claimed.modified_count:
        raise HTTPException(409, "Already finishing this upload")
    local_part = CHUNK_DIR / f"{upload_id}.part"
    completed = False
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
        if actual != session["size"]:
            raise HTTPException(400, "Incomplete upload")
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
        result_doc = await _create_uploaded_media(session, result["path"], media_type, content_type, ext, actual, background_tasks)
        completed = True
        return result_doc
    finally:
        try:
            os.remove(local_part)
        except OSError:
            pass
        if completed:
            await db.upload_chunks.delete_many({"upload_id": upload_id})
            await db.upload_sessions.delete_one({"upload_id": upload_id})
        else:
            await db.upload_sessions.update_one({"_id": session["_id"]}, {"$unset": {"assembling": ""}})

''')
    splice('        # dedupe existing dm', '    else:\n        if len([m for m in member_ids', '''        target = await db.users.find_one({"_id": ObjectId(others[0])}) if ObjectId.is_valid(others[0]) else None
        if not target:
            raise HTTPException(404, "Unknown account")
        # dedupe existing dm
        existing = await db.conversations.find_one({
            "type": "dm", "member_ids": {"$all": [me, others[0]], "$size": 2},
        })
        if existing:
            return await serialize_conversation(existing, me)
        if target.get("approve_messages") and not await db.follows.find_one(
                {"follower_id": others[0], "following_id": me}) and not await db.mobile_requests.find_one(
                {"sender": me, "recipient": others[0], "kind": "message", "accepted": True}):
            return await mobile.request_access(db, me, others[0], "message")
''')
    replace('    return conv\n\n', '''    if conv.get("type") == "dm" and set(conv["member_ids"]) & await _blocked_pair_ids(str(user["_id"])):
        raise HTTPException(403, "Conversation unavailable")
    return conv

''')
    replace('    if cu:\n        viewer_id =', '    if cu and member_privacy.identified_view_allowed(cu):\n        viewer_id =')
    replace('def delete_object(path: str):', 'def delete_object(path: str, strict=False):')
    replace('        logger.warning(f"delete_object failed', '        if strict: raise\n        logger.warning(f"delete_object failed')
    replace('payload = {"sub": user_id, "email": email,', 'payload = {"sub": user_id, "email": email, "jti": uuid.uuid4().hex,')
    replace('        if time.time() - _SEEN_AT.get(uid, 0) > 300:', '''        if user.get("suspended_until", "") > datetime.now(timezone.utc).isoformat() or user.get("deleting"):
            raise HTTPException(403, "Account unavailable")
        request.state.sid = payload.get("sid")
        if not request.state.sid:
            # Existing signed credentials remain usable up to their original expiry.
            # Keep revocation markers until TTL so a stale token cannot re-enrol.
            request.state.sid = hashlib.sha256(token.encode()).hexdigest()
            await db.device_sessions.update_one({"_id": request.state.sid}, {"$setOnInsert": {
                "user_id": uid, "device": request.headers.get("user-agent", "Existing session")[:120],
                "issued": "Existing session", "expires": datetime.fromtimestamp(payload["exp"], timezone.utc)
            }}, upsert=True)
        if not await db.device_sessions.find_one(
                {"_id": request.state.sid, "user_id": uid, "revoked": {"$ne": True}}):
            raise HTTPException(401, "Session ended. Sign in again.")
        if member_privacy.identified_view_allowed(user) and time.time() - _SEEN_AT.get(uid, 0) > 60:''')
    replace('    token = create_access_token(str(user["_id"]), email)', '''    if user.get("deleting") or user.get("suspended_until", "") > datetime.now(timezone.utc).isoformat():
        raise HTTPException(403, "Account unavailable")
    token = create_access_token(str(user["_id"]), email)''')
    replace('async def login(req: LoginReq, response: Response):', 'async def login(req: LoginReq, response: Response, request: Request):')
    replace('    token = create_access_token(str(user["_id"]), email)', """    token = create_access_token(str(user["_id"]), email)
    await db.device_sessions.insert_one({
        "_id": hashlib.sha256(token.encode()).hexdigest(), "user_id": str(user["_id"]),
        "issued": mobile.now(), "device": request.headers.get("user-agent", "Device")[:120],
        "expires": datetime.now(timezone.utc) + timedelta(days=7)
    })""")
    replace('app.include_router(api_router)', '''import sys
import mobile
mobile.install(sys.modules[__name__])

@app.on_event("startup")
async def start_mobile():
    if os.environ.get("KV_PROCESSOR_ROLE", "web") != "web":
        return
    await db.mobile_delete_limits.create_index("created", expireAfterSeconds=600)
    await db.device_sessions.create_index("expires", expireAfterSeconds=0)
    if os.getenv("KV_MOBILE_SCAN", "1") == "1":
        app.state.scan_worker = asyncio.create_task(mobile.mobile_scan.run(sys.modules[__name__]))
    app.state.mobile_worker = asyncio.create_task(mobile.worker(sys.modules[__name__]))

@app.on_event("shutdown")
async def stop_mobile():
    if hasattr(app.state, "scan_worker"):
        app.state.scan_worker.cancel()
    if hasattr(app.state, "mobile_worker"):
        app.state.mobile_worker.cancel()

app.include_router(api_router)''')
    replace('class ChunkInitReq(BaseModel):', 'class ChunkInitReq(BaseModel):\n    publish_at: Optional[datetime] = None')
    replace('    if _ai_ready():\n        doc["ai_metadata_status"] = "queued"\n    res = await db.media.insert_one(doc)\n    doc["_id"] = res.inserted_id\n    asyncio.create_task(notify_new_post(doc))\n    logger.info(f"upload OK user={session', """    if _ai_ready():
        doc["ai_metadata_status"] = "queued"
    if session.get("publish_at"):
        doc.update(is_private=True, publish_at=session["publish_at"])
    res = await db.media.insert_one(doc)
    doc["_id"] = res.inserted_id
    if not doc.get("is_private"):
        asyncio.create_task(notify_new_post(doc))
    logger.info(f"upload OK user={session""")
    compile(s, 'server.py', 'exec')
    path.write_text(s, encoding="utf-8")
    with (backend / 'requirements-test.txt').open('a') as f:
        f.write("\nh2>=4,<5\n")
    # Only the ONNX weights are needed. Avoid a conflicting second OpenCV package.
    docker = backend / 'Dockerfile'
    anchor = 'COPY *.py ./'
    if docker.read_text().count(anchor) != 1:
        raise ValueError("Unexpected Dockerfile layout")
    docker.write_text(docker.read_text().replace(anchor,
        "RUN echo 'nudenet==3.4.2 --hash=sha256:5937dbd84e5d8e5de038f08ffea5a1bb50a08475776bf2b4795914ce0eaf0331' "
        "| pip install --no-cache-dir --no-deps --require-hashes -r /dev/stdin\n" + anchor))
    push = backend / 'push.py'
    data = push.read_text()
    anchor = '    if not all(os.environ.get(k) for k in ("VAPID_PRIVATE_KEY"'
    if data.count(anchor) != 1:
        raise ValueError('Unexpected push transport')
    push.write_text(data.replace(anchor, '    import apns\n    await apns.send(db, list(user_ids))\n'+anchor))
