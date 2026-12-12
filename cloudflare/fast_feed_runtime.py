"""Install the fast Atlas feed (cloudflare/fast_feed.py) into the generated backend."""
import shutil

LEGACY_SIGNALS = '''    # taste profile from the user's likes
    tag_weights, cat_weights = {}, {}
    watched = {}  # media_id -> max dwell_ms (recent watch history)
    if cu:
        likes = await db.likes.find({"user_id": str(cu["_id"])}).limit(300).to_list(300)
'''
SIGNALS_END = "    now = datetime.now(timezone.utc)\n    scored = []\n    for m in pool:\n        views = m.get(\"views\", 0) or 0\n"
POOL = "    pool = await _candidate_pool(query, cap=1500)\n    if not pool:\n        return []\n"
TAIL = '    ranked = _diversify(head, limit)\n    return ranked\n\n@api_router.get("/feed")'
LIKE = "async def toggle_like(media_id: str, user: dict = Depends(get_current_user)):\n"
ENV = "KSI_IMAGE_UNDERSTANDING:env.KSI_IMAGE_UNDERSTANDING||'0',"


def _once(text, old, new):
    if text.count(old) != 1:
        raise RuntimeError("fast feed patch anchor not found exactly once: " + old.splitlines()[0][:60])
    return text.replace(old, new)


def patch_server(server):
    server = _once(server, "import member_privacy\n", "import member_privacy\nimport fast_feed\n")
    rank = server.index("async def _feed_rank(")
    start = server.index(LEGACY_SIGNALS, rank)
    end = server.index(SIGNALS_END, start)
    block = server[start:end]
    for needle in ("db.watch_events.find", "+ 2.0", "+ 3.0", "dwell >= 4000", "- 0.6", "+ 1.5"):
        if needle not in block:
            raise RuntimeError("feed signal block changed; review fast_feed.legacy_signals")
    server = server[:start] + (
        "    if fast:\n"
        "        tag_weights, cat_weights, watched = await fast_feed.user_signals(db, cu)\n"
        "    else:\n"
        "        tag_weights, cat_weights, watched = await fast_feed.legacy_signals(db, cu)\n"
    ) + server[end:]
    server = _once(server, POOL,
        "    fast = fast_feed.enabled()\n"
        "    if fast:\n"
        "        pool = await fast_feed.candidate_pool(db, query, 1500)\n"
        "    else:\n"
        "        pool = await _candidate_pool(query, cap=1500)\n"
        "    if not pool:\n        return []\n")
    server = _once(server, TAIL,
        "    ranked = _diversify(head, limit)\n"
        "    if fast:\n"
        "        return await fast_feed.hydrate(db, ranked, query)\n"
        "    return ranked\n\n\n"
        "@app.on_event(\"startup\")\n"
        "async def fast_feed_indexes():\n"
        "    import os\n"
        "    if os.environ.get('KV_PROCESSOR_ROLE', 'web') != 'web':\n"
        "        return\n"
        "    threading.Thread(target=lambda: fast_feed.ensure_indexes(sync_db()), daemon=True).start()\n\n"
        "@api_router.get(\"/feed\")")
    server = _once(server, LIKE, LIKE + "    fast_feed.forget(user[\"_id\"])\n")
    # Preserve the existing candidate cap and stable popularity order, but
    # only hydrate the selected page. Reapply the full privacy query.
    server = _once(server,
        '        users = await db.users.find(query, proj).to_list(20000)\n'
        '        users.sort(key=lambda u: fcount.get(str(u["_id"]), 0), reverse=True)\n'
        '        page = users[skip:skip + limit]\n',
        '        users = await db.users.find(query, {"_id": 1}).to_list(20000)\n'
        '        users.sort(key=lambda u: fcount.get(str(u["_id"]), 0), reverse=True)\n'
        '        page_ids = [u["_id"] for u in users[skip:skip + limit]]\n'
        '        page_query = {"$and": [query, {"_id": {"$in": page_ids}}]}\n'
        '        hydrated = await db.users.find(page_query, proj).to_list(len(page_ids)) if page_ids else []\n'
        '        by_id = {u["_id"]: u for u in hydrated}\n'
        '        page = [by_id[i] for i in page_ids if i in by_id]\n')
    # Avoid transferring unused user fields in member search; preserve filters.
    start = server.index('@api_router.get("/search/users")')
    end = server.index('\n@api_router.', start + 1)
    block = server[start:end]
    old = '    }).limit(limit).to_list(limit)'
    if block.count(old) == 1:
        block = block.replace(old, '    }, {"username": 1, "display_name": 1, "avatar_url": 1, "verified": 1, "role": 1}).limit(limit).to_list(limit)')
        server = server[:start] + block + server[end:]
    # Batch unread counts without changing the existing conversation cap.
    old = '''    total = 0
    for c in convs:
        read = await db.conv_reads.find_one({"conversation_id": str(c["_id"]), "user_id": me})
        last_read = read["last_read_at"] if read else "1970-01-01T00:00:00+00:00"
        total += await db.messages.count_documents({
            "conversation_id": str(c["_id"]), "created_at": {"$gt": last_read}, "sender_id": {"$ne": me}})
    return {"unread": total}
'''
    new = '''    ids = [str(c["_id"]) for c in convs]
    if not ids:
        return {"unread": 0}
    reads = {}
    async for row in db.conv_reads.find({"conversation_id": {"$in": ids}, "user_id": me}, {"conversation_id": 1, "last_read_at": 1}):
        reads.setdefault(row["conversation_id"], row["last_read_at"])
    clauses = [{"conversation_id": cid, "created_at": {"$gt": reads.get(cid, "1970-01-01T00:00:00+00:00")}} for cid in ids]
    total = await db.messages.count_documents({"$or": clauses, "sender_id": {"$ne": me}})
    return {"unread": total}
'''
    server = _once(server, old, new)
    # Project search scoring inputs and hydrate only the final page.
    start = server.index("async def _semantic_or_text_search(")
    end = server.index("\n# ---", start)
    block = server[start:end]
    block = _once(block, "    pool = await _candidate_pool(base_query)\n",
        '    pool = await db.media.find(base_query, {"title": 1, "description": 1, "ai_caption": 1, "tags": 1, "category": 1, "featured": 1, "likes_count": 1, "created_at": 1}).sort([("created_at", -1)]).limit(2000).to_list(2000)\n')
    block = _once(block, "    return ranked[skip: skip + limit]",
        "    return await fast_feed.hydrate(db, ranked[skip: skip + limit], base_query)")
    server = server[:start] + block + server[end:]
    return server


def install_fast_feed(root, out):
    backend = out / "backend"
    shutil.copy(root / "cloudflare" / "fast_feed.py", backend / "fast_feed.py")
    path = backend / "server.py"
    path.write_text(patch_server(path.read_text(encoding="utf-8")), encoding="utf-8")
    worker = out / "worker.mjs"
    text = worker.read_text(encoding="utf-8")
    worker.write_text(_once(text, ENV, ENV + "KV_FAST_FEED:env.KV_FAST_FEED||'1',KV_FAST_FEED_INDEXES:env.KV_FAST_FEED_INDEXES||'1',KV_MEMBER_QUERY_INDEXES:env.KV_MEMBER_QUERY_INDEXES||'0',KV_BROWSE_QUERY_INDEXES:env.KV_BROWSE_QUERY_INDEXES||'0',"),
                      encoding="utf-8")
