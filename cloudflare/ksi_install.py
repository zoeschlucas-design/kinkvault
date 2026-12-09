"""Build-time patches that wire hybrid KSI retrieval into the native archive.

The archive checksum stays the same. Nothing here changes the adapter's read path.
"""
import shutil


def install(out, replace_once, root):
    shutil.copy(root / "cloudflare" / "ksi_rank.py", out / "backend" / "ksi_rank.py")
    shutil.copy(root / "cloudflare" / "ksi_query.py", out / "backend" / "ksi_query.py")
    shutil.copy(root / "cloudflare" / "ksi_nl.py", out / "backend" / "ksi_nl.py")
    shutil.copy(root / "cloudflare" / "ksi_prefs.py", out / "backend" / "ksi_prefs.py")
    shutil.copy(root / "cloudflare" / "ksi_graph.py", out / "backend" / "ksi_graph.py")
    _patch_workers_ai(out, replace_once)
    _patch_bridge(out, replace_once)
    _patch_worker(out, replace_once)
    _patch_ksi(out, replace_once)
    _patch_server(out, replace_once)


def _patch_workers_ai(out, replace_once):
    replace_once(out / "backend/workers_ai.py",
        """def embed_text(text):
    if not text or not enabled():return []
    try:
        result=_call('embed',{'text':[str(text)[:12000]]});vec=result['data'][0]
        if len(vec)!=1024:raise ValueError('Unexpected embedding dimensions')
        return vec
    except Exception:
        import logging
        logging.getLogger(__name__).exception('Cloudflare embedding failed');return []
""",
        """V2_EMBED_MODEL='@cf/baai/bge-m3'
RERANK_MODEL='@cf/baai/bge-reranker-base'
def embed_text(text):
    return embed_model(text, EMBED_MODEL)
def embed_model(text, model=None):
    if not text or not enabled():return []
    kind='embed_v2' if model==V2_EMBED_MODEL else 'embed'
    payload={'text':[str(text)[:8000]],'truncate_inputs':True} if kind=='embed_v2' else {'text':[str(text)[:12000]]}
    try:
        result=_call(kind,payload);vec=result['data'][0]
        if len(vec)!=1024:raise ValueError('Unexpected embedding dimensions')
        return vec
    except Exception:
        import logging
        logging.getLogger(__name__).warning('Cloudflare embedding failed');return []
def rerank(query, texts, timeout_s=0.35):
    # Short timeout. None means the caller keeps reciprocal-rank order.
    if not enabled():return None
    q=str(query or '').strip()[:2000]
    indexed=[]
    for i,text in enumerate(texts or []):
        cleaned=str(text or '').strip()[:1500]
        if cleaned:indexed.append((i,cleaned))
    if len(indexed)<2 or not q:return None
    payload={'query':q,'contexts':[{'text':text} for _i,text in indexed],'top_k':len(indexed)}
    try:
        r=requests.post(os.environ['KV_BRIDGE_URL'].rstrip('/')+'/__internal/ai',headers={'Authorization':'Bearer '+os.environ['KV_BRIDGE_TOKEN']},json={'kind':'rerank','input':payload},timeout=(2,timeout_s),allow_redirects=False)
        if not r.ok:return None
        rows=r.json().get('result',{}).get('response') or []
        mapped=[]
        for row in rows:
            if not isinstance(row,dict) or not isinstance(row.get('id'),int) or isinstance(row.get('id'),bool):continue
            src=row['id']
            if src<0 or src>=len(indexed):continue
            mapped.append({'id':indexed[src][0],'score':row.get('score')})
        return mapped
    except Exception:
        return None
""")


def _patch_bridge(out, replace_once):
    replace_once(out / "bridge.mjs",
        "const hash=async p=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',encoder.encode(p))),x=>x.toString(16).padStart(2,'0')).join('');",
        """const hash=async p=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',encoder.encode(p))),x=>x.toString(16).padStart(2,'0')).join('');
function ksiIndex(env,which){return which==='v2'?(env.VECTORS_V2||null):(env.VECTORS||null);}
function ksiMeta(meta){if(!meta||typeof meta!=='object')return undefined;const out={};for(const key of ['vis','deleted','author']){const value=meta[key];if(typeof value==='string'&&value.length<=64)out[key]=value;else if(typeof value==='number'&&Number.isFinite(value))out[key]=value;else if(typeof value==='boolean')out[key]=value;}return Object.keys(out).length?out:undefined;}
""")
    replace_once(out / "bridge.mjs",
        "  const models={text:'@cf/meta/llama-3.1-8b-instruct-fp8',vision:'@cf/meta/llama-3.2-11b-vision-instruct',embed:'@cf/baai/bge-large-en-v1.5',image:'@cf/black-forest-labs/flux-1-schnell'};",
        "  const models={text:'@cf/meta/llama-3.1-8b-instruct-fp8',vision:'@cf/meta/llama-3.2-11b-vision-instruct',embed:'@cf/baai/bge-large-en-v1.5',embed_v2:'@cf/baai/bge-m3',rerank:'@cf/baai/bge-reranker-base',image:'@cf/black-forest-labs/flux-1-schnell'};")
    replace_once(out / "bridge.mjs",
        """ if(path==='vector-upsert'){
  if(!env.VECTORS||typeof data.id!=='string'||!Array.isArray(data.values)||data.values.length!==1024||!data.values.every(Number.isFinite))return json({error:'invalid vector'},400);
  return json(await env.VECTORS.upsert([{id:data.id,values:data.values}]));
 }
 if(path==='vector-query'){
  if(!env.VECTORS||!Array.isArray(data.values)||data.values.length!==1024||!data.values.every(Number.isFinite))return json({error:'invalid vector'},400);
  return json(await env.VECTORS.query(data.values,{topK:100,returnValues:false,returnMetadata:'none'}));
 }
 if(path==='vector-delete'){
  if(!env.VECTORS||typeof data.id!=='string')return json({error:'invalid vector'},400);
  return json(await env.VECTORS.deleteByIds([data.id]));
 }
""",
        """ if(path==='vector-upsert'){
  const index=ksiIndex(env,data.index==='v2'?'v2':'v1');
  if(!index||typeof data.id!=='string'||data.id.length>128||!Array.isArray(data.values)||data.values.length!==1024||!data.values.every(Number.isFinite))return json({error:'invalid vector'},400);
  const row={id:data.id,values:data.values};const meta=ksiMeta(data.metadata);if(meta)row.metadata=meta;
  return json(await index.upsert([row]));
 }
 if(path==='vector-query'){
  const index=ksiIndex(env,data.index==='v2'?'v2':'v1');
  if(!index||!Array.isArray(data.values)||data.values.length!==1024||!data.values.every(Number.isFinite))return json({error:'invalid vector'},400);
  const topK=Number.isInteger(data.topK)&&data.topK>=1&&data.topK<=100?data.topK:100;
  const opts={topK,returnValues:false,returnMetadata:'none'};
  if(data.filter&&typeof data.filter==='object'&&!Array.isArray(data.filter))opts.filter=data.filter;
  return json(await index.query(data.values,opts));
 }
 if(path==='vector-get'){
  const index=ksiIndex(env,data.index==='v2'?'v2':'v1');
  const ids=Array.isArray(data.ids)?data.ids.filter(id=>typeof id==='string'&&id.length>0&&id.length<=128).slice(0,100):[];
  if(!index||!ids.length)return json({error:'invalid vector'},400);
  const got=await index.getByIds(ids);
  const vectors=Array.isArray(got)?got:((got&&got.vectors)||[]);
  return json({vectors:vectors.filter(v=>v&&typeof v.id==='string'&&Array.isArray(v.values)).map(v=>({id:v.id,values:v.values}))});
 }
 if(path==='vector-delete'){
  const index=ksiIndex(env,data.index==='v2'?'v2':'v1');
  if(!index||typeof data.id!=='string')return json({error:'invalid vector'},400);
  return json(await index.deleteByIds([data.id]));
 }
""")


def _patch_worker(out, replace_once):
    replace_once(out / "worker.mjs",
        "this.envVars={KV_CLOUD_PREVIEW:'1',KV_BRIDGE_URL:",
        "this.envVars={KV_CLOUD_PREVIEW:'1',KSI_INDEX:env.KSI_INDEX||'v1',KSI_RERANK:env.KSI_RERANK||'1',KSI_VECTOR_METADATA:env.KSI_VECTOR_METADATA||'0',KSI_EMBED_BACKFILL:env.KSI_EMBED_BACKFILL||'0',KSI_RERANK_SYNC:env.KSI_RERANK_SYNC||'0',KSI_SEMANTIC_BUDGET_MS:env.KSI_SEMANTIC_BUDGET_MS||'450',KSI_IMAGE_UNDERSTANDING:env.KSI_IMAGE_UNDERSTANDING||'0',KV_BRIDGE_URL:")


def _patch_ksi(out, replace_once):
    replace_once(out / "backend/ksi.py",
        """    def upsert(self, media_id, vec):
        with self.lock:
            self._ingest([{"media_id": media_id, "vector": vec, "model": workers_ai.EMBED_MODEL}])
        try:
            from remote_store import Bridge
            Bridge().call('vector-upsert',{'id':media_id,'values':vec})
        except Exception: logger.warning('Vectorize update deferred; D1 vector retained')

    def similarities(self, sync_db, qvec):
        \"\"\"-> {media_id: cosine} for every indexed item (one matrix-vector multiply).\"\"\"
        self.sync(sync_db)
        if self.mat is None or not qvec or len(qvec) != self.mat.shape[1]:
            return {}
        sims = self.mat @ self._norm(qvec)
        local=dict(zip(self.ids, sims.tolist()))
        try:
            from remote_store import Bridge
            for hit in Bridge().call('vector-query',{'values':qvec}).get('matches',[]):
                if hit['id'] in local: local[hit['id']]=float(hit['score'])
        except Exception: pass
        return local

    def vectors(self, sync_db, media_ids):
        self.sync(sync_db)
        return [self.mat[self.pos[m]] for m in media_ids if m in self.pos]
""",
        """    def upsert(self, media_id, vec, metadata=None, index=None):
        with self.lock:
            if index != "v2":
                self._ingest([{"media_id": media_id, "vector": vec, "model": workers_ai.EMBED_MODEL}])
        body = {"id": str(media_id), "values": [float(x) for x in vec]}
        if metadata:
            body["metadata"] = metadata
        if index:
            body["index"] = index
        try:
            from remote_store import Bridge
            Bridge().call("vector-upsert", body)
        except Exception:
            if metadata:
                try:
                    from remote_store import Bridge
                    plain = {"id": body["id"], "values": body["values"]}
                    if index:
                        plain["index"] = index
                    Bridge().call("vector-upsert", plain)
                    return
                except Exception:
                    pass
            logger.warning("Vectorize update deferred; D1 vector retained")

    def _remote_query(self, qvec, top_k=100, metadata_filter=None, index=None):
        if not qvec or len(qvec) != 1024:
            return None
        try:
            from remote_store import Bridge
            import ksi_rank
            body = {"values": [float(x) for x in qvec], "topK": int(top_k)}
            if metadata_filter:
                body["filter"] = metadata_filter
            if index:
                body["index"] = index
            payload = Bridge().call("vector-query", body)
            matches = payload.get("matches") or []
        except Exception:
            logger.warning("ksi_vector_query_failed")
            if metadata_filter or index == "v2":
                return self._remote_query(qvec, top_k, None, None)
            return None
        if metadata_filter and not matches:
            return self._remote_query(qvec, top_k, None, index)
        if index == "v2" and not matches:
            return self._remote_query(qvec, top_k, None, None)
        return ksi_rank.collapse_chunk_scores((hit.get("id"), hit.get("score")) for hit in matches if hit.get("id"))

    def similarities(self, sync_db, qvec, top_k=100, metadata_filter=None, index=None):
        remote = self._remote_query(qvec, top_k, metadata_filter, index)
        if remote is not None:
            return remote
        self.sync(sync_db)
        if self.mat is None or not qvec or len(qvec) != self.mat.shape[1]:
            return {}
        sims = self.mat @ self._norm(qvec)
        return dict(zip(self.ids, [float(x) for x in sims.tolist()]))

    def vectors(self, sync_db, media_ids):
        wanted = [str(m) for m in media_ids if m][:100]
        if not wanted:
            return []
        try:
            from remote_store import Bridge
            payload = Bridge().call("vector-get", {"ids": wanted})
            rows = payload.get("vectors") if isinstance(payload, dict) else []
            found = {}
            for row in rows or []:
                values = row.get("values")
                if values and len(values) == 1024:
                    found[row.get("id")] = self._norm(values)
            if found or rows is not None:
                return [found[m] for m in wanted if m in found]
        except Exception:
            logger.warning("ksi_vector_get_failed")
        self.sync(sync_db)
        if self.mat is None:
            return []
        return [self.mat[self.pos[m]] for m in wanted if m in self.pos]
""")
    replace_once(out / "backend/ksi.py",
        """def search(sync_db, query, limit=20):
    \"\"\"Hybrid shadow search: semantic vector (in-Mongo cosine) + ontology-concept lexical
    boost. Returns ranked media_ids with an explainable 'why'. Read-only, shadow.\"\"\"
    syn2key, concepts = _vocab(sync_db)
    qlow = " " + re.sub(r"[_\\-.]+", " ", (query or "").lower()) + " "
    matched = sorted({key for syn, key in syn2key.items() if f" {syn} " in qlow})
    qvec = workers_ai.embed_text(query)

    # candidate concept-hit map
    concept_hits = {}
    if matched:
        for cc in sync_db.ksi_content_concept.find({"concept_key": {"$in": matched},
                                                     "state": {"$in": ["CONFIRMED", "PROBABLE", "POSSIBLE"]}}):
            concept_hits.setdefault(cc["media_id"], []).append((cc["concept_key"], cc.get("confidence", 0)))

    scored = {}
    if qvec:
        for mid, sim in VECTORS.similarities(sync_db, qvec).items():
            if sim > 0.15:
                scored[mid] = {"semantic": round(sim, 3), "concepts": []}
    for mid, hits in concept_hits.items():
        rec = scored.setdefault(mid, {"semantic": 0.0, "concepts": []})
        rec["concepts"] = [{"key": k, "confidence": c} for k, c in hits]

    ranked = []
    for mid, rec in scored.items():
        concept_boost = sum(0.25 * c["confidence"] for c in rec["concepts"])
        final = 0.7 * rec["semantic"] + concept_boost
        ranked.append((final, mid, rec))
    ranked.sort(reverse=True)
    return [{"media_id": mid, "score": round(f, 3), "semantic": rec["semantic"],
             "matched_concepts": rec["concepts"]} for f, mid, rec in ranked[:limit]], matched
""",
        """def search(sync_db, query, limit=20, blocked_ids=None, staff=False, filters=None, timing=None):
    \"\"\"Hybrid retrieval. Vector neighbors, exact keyword hits, and ontology concepts
    are fused, privacy-filtered, then reranked. The result shape is unchanged.\"\"\"
    from ksi_query import run_search
    return run_search(sync_db, query, limit, blocked_ids or (), staff=staff, filters=filters, timing=timing)
""")
    replace_once(out / "backend/ksi.py",
        """    # Phase 3b: store a semantic text embedding of the item for vector search.
    confident = [concepts[k]["label"] for k, v in results.items()
                 if v["state"] in ("CONFIRMED", "PROBABLE", "POSSIBLE")]
    semantic = " ".join([media.get("title", ""), media.get("description", ""),
                         obs.get("notes", ""), " ".join(confident),
                         " ".join(media.get("tags") or [])]).strip()
    vec = workers_ai.embed_text(semantic)
    if vec:
        sync_db.ksi_embeddings.update_one({"media_id": media_id, "scope": "content"}, {"$set": {
            "media_id": media_id, "scope": "content", "vector": vec, "dim": len(vec),
            "text": semantic[:600], "model": workers_ai.EMBED_MODEL, "created_at": now}}, upsert=True)
        VECTORS.upsert(media_id, vec)
""",
        """    confident = [concepts[k]["label"] for k, v in results.items()
                 if v["state"] in ("CONFIRMED", "PROBABLE", "POSSIBLE")]
    try:
        from ksi_query import index_vectors
        index_vectors(sync_db, media, confident, obs.get("notes", ""), now)
    except Exception:
        logger.warning("KSI vector update deferred")
""")


def _patch_server(out, replace_once):
    replace_once(out / "backend/server.py",
        "import ksi\nimport scraper\n",
        "import ksi\nimport ksi_rank\nimport ksi_query\nimport ksi_nl\nimport ksi_prefs\nimport ksi_graph\nimport scraper\n")
    replace_once(out / "backend/server.py",
        '''async def _media_by_ids(ids: list) -> list:
    """Fetch public media for ids in ONE query, preserving the given order."""
    oids = [ObjectId(i) for i in ids if ObjectId.is_valid(i)]
    if not oids:
        return []
    rows = await db.media.find({"_id": {"$in": oids}, "is_deleted": {"$ne": True},
                                "is_private": {"$ne": True}}).to_list(len(oids))
    by_id = {str(r["_id"]): r for r in rows}
    return [by_id[i] for i in ids if i in by_id]
''',
        '''async def _ksi_banned(author_ids):
    oids, seen = [], set()
    for author in author_ids or []:
        if not author or str(author) in seen:
            continue
        seen.add(str(author))
        if ObjectId.is_valid(str(author)):
            oids.append(ObjectId(str(author)))
    if not oids:
        return set()
    rows = await db.users.find({"_id": {"$in": oids[:500]}, "banned": True}, {"_id": 1}).to_list(len(oids[:500]))
    return {str(row["_id"]) for row in rows}

def _ksi_keep(docs, blocked, banned):
    return [doc for doc in docs if ksi_rank.content_visible(doc, blocked or (), banned or ())]

async def _media_by_ids(ids: list) -> list:
    """Fetch public media for ids in ONE query, preserving the given order.

    Re-checks deleted, private, hidden, and banned authors. Blocked authors are
    viewer-specific and are removed by the caller.
    """
    oids = [ObjectId(i) for i in ids if ObjectId.is_valid(i)]
    if not oids:
        return []
    rows = await db.media.find({"_id": {"$in": oids}, "is_deleted": {"$ne": True},
                                "is_private": {"$ne": True}, "hidden": {"$ne": True}}).to_list(len(oids))
    by_id = {str(r["_id"]): r for r in rows}
    ordered = [by_id[i] for i in ids if i in by_id]
    return _ksi_keep(ordered, (), await _ksi_banned([r.get("author_id") for r in ordered]))
''')
    replace_once(out / "backend/server.py",
        '''@api_router.post("/ksi/search")
async def public_ksi_search(req: AiSearchReq, request: Request):
    """KSI-powered public search: semantic (embeddings) + ontology concepts, with a
    keyword fallback so coverage stays complete while the library finishes indexing."""
    cu = await optional_user(request)
    q = (req.query or "").strip()
    if not q:
        return {"items": [], "stories": [], "concepts": []}
    results, expanded = await run_in_threadpool(ksi.search, sync_db(), q, 60)
    docs, seen = [], set()
    for r in results:
        try:
            d = await db.media.find_one({"_id": ObjectId(r["media_id"]), "is_deleted": {"$ne": True},
                                         "is_private": {"$ne": True}})
        except Exception:
            d = None
        if d:
            docs.append(d)
            seen.add(str(d["_id"]))
    if len(docs) < 40:
        kw = [t for t in re.split(r"\\W+", q.lower()) if len(t) > 2]
        or_terms = [{"title": {"$regex": re.escape(q), "$options": "i"}},
                    {"ai_caption": {"$regex": re.escape(q), "$options": "i"}}]
        if kw:
            or_terms.append({"tags": {"$in": kw}})
        cur = await db.media.find({"is_deleted": {"$ne": True}, "is_private": {"$ne": True},
                                   "$or": or_terms}).sort("created_at", -1).limit(60).to_list(60)
        for d in cur:
            if str(d["_id"]) not in seen:
                docs.append(d)
                seen.add(str(d["_id"]))
    items = await _attach_liked(docs[:60], cu)
    stories = await _search_stories(q, limit=12)
    return {"items": items, "stories": stories, "concepts": expanded,
            "interpreted": {"tags": expanded, "keywords": []}, "count": len(items)}
''',
        '''@api_router.post("/ksi/search")
async def public_ksi_search(req: AiSearchReq, request: Request, response: StarletteResponse):
    """KSI search: natural-language filters, then vector + keyword + concepts, then a second access check."""
    cu = await optional_user(request)
    q = (req.query or "").strip()
    if not q:
        return {"items": [], "stories": [], "concepts": []}
    blocked = await _blocked_pair_ids(str(cu["_id"])) if cu else set()
    t_route = time.perf_counter()
    timing = {}
    parsed = ksi_nl.parse(q)
    text, nl_filters = parsed["query"], (parsed["filters"] or None)
    stories_task = asyncio.create_task(_search_stories(text, limit=12)) if text else None
    if text:
        results, expanded = await run_in_threadpool(ksi.search, sync_db(), text, 60, blocked, False, nl_filters, timing)
    else:
        results, expanded = [], []
    t_step = time.perf_counter()
    docs = await _media_by_ids([r["media_id"] for r in results])
    docs = _ksi_keep(docs, blocked, set())
    timing["hydrate"] = int((time.perf_counter() - t_step) * 1000)
    seen = {str(d["_id"]) for d in docs}
    t_step = time.perf_counter()
    if len(docs) < 40:
        base = {"is_deleted": {"$ne": True}, "is_private": {"$ne": True}, "hidden": {"$ne": True}}
        if nl_filters and nl_filters.get("media_type"):
            base["media_type"] = nl_filters["media_type"]
        if nl_filters and nl_filters.get("since"):
            base["created_at"] = {"$gte": nl_filters["since"]}
            if nl_filters.get("until"):
                base["created_at"]["$lt"] = nl_filters["until"]
        if text:
            kw = [t for t in re.split(r"\\W+", text.lower()) if len(t) > 2]
            or_terms = [{"title": {"$regex": re.escape(text), "$options": "i"}},
                        {"ai_caption": {"$regex": re.escape(text), "$options": "i"}}]
            if kw:
                or_terms.append({"tags": {"$in": kw}})
            base["$or"] = or_terms
        cap = 200 if nl_filters else 60
        cur = await db.media.find(base).sort("created_at", -1).limit(cap).to_list(cap)
        cur = [d for d in cur if ksi_rank.matches_filters(d, nl_filters)]
        extra = _ksi_keep([d for d in cur if str(d["_id"]) not in seen], blocked, await _ksi_banned([d.get("author_id") for d in cur]))
        docs.extend(extra)
    if nl_filters and nl_filters.get("sort"):
        by_id = {str(d["_id"]): d for d in docs}
        docs = [by_id[i] for i in ksi_rank.apply_sort(list(by_id), by_id, nl_filters["sort"])]
    timing["fallback"] = int((time.perf_counter() - t_step) * 1000)
    t_step = time.perf_counter()
    items = await _attach_liked(docs[:60], cu)
    timing["attach"] = int((time.perf_counter() - t_step) * 1000)
    t_step = time.perf_counter()
    stories = (await stories_task) if stories_task else []
    stories = _ksi_keep(
        [{"author_id": s.get("author_id"), "is_deleted": False, "is_private": False, "hidden": False, "_story": s} for s in stories],
        blocked, await _ksi_banned([s.get("author_id") for s in stories]))
    stories = [row["_story"] for row in stories]
    timing["stories"] = int((time.perf_counter() - t_step) * 1000)
    timing["app"] = int((time.perf_counter() - t_route) * 1000)
    # Durations only (no query text, no ids), so the header is harmless to show publicly.
    response.headers["Server-Timing"] = ", ".join(f"{k};dur={int(v)}" for k, v in timing.items() if isinstance(v, (int, float)))
    return {"items": items, "stories": stories, "concepts": expanded,
            "interpreted": {"tags": expanded, "keywords": [], "filters": parsed["chips"], "query": text}, "count": len(items)}
''')
    replace_once(out / "backend/server.py",
        "    results, expanded = await run_in_threadpool(ksi.search, sync_db(), req.query, min(req.limit, 50))\n",
        "    results, expanded = await run_in_threadpool(lambda: ksi.search(sync_db(), req.query, min(req.limit, 50), staff=True))\n")
    replace_once(out / "backend/server.py",
        """    return {"ok": True, "queued": "all" if all else eff_limit}
""",
        """    return {"ok": True, "queued": "all" if all else eff_limit}


@app.on_event("startup")
async def _ksi_warm_keywords():
    try:
        ksi_query.keyword_index().warm(sync_db())
    except Exception:
        logger.warning("ksi keyword warm skipped")
    try:
        labels = [c.get("label") for c in await db.ksi_concepts.find({"active": True}, {"label": 1}).to_list(150)]
        threading.Thread(target=ksi_query.warm_queries, args=(sync_db(), labels), daemon=True, name="ksi-warm-queries").start()
    except Exception:
        logger.warning("ksi query warm skipped")


@api_router.post("/admin/ksi/embed-backfill")
async def ksi_embed_backfill(staff: dict = Depends(require_staff)):
    \"\"\"One resumable bge-m3 batch. Hidden unless KSI_EMBED_BACKFILL=1. The cron does not call this.\"\"\"
    if os.environ.get("KSI_EMBED_BACKFILL") != "1":
        raise HTTPException(status_code=404, detail="Not found")
    return await run_in_threadpool(ksi_query.backfill_step, sync_db())
""")
    replace_once(out / "backend/server.py",
        """    top = candidates[:limit]
    want = {k for m in top for k in sorted(concept_hits.get(str(m["_id"]), {}), key=concept_hits.get(str(m["_id"]), {}).get, reverse=True)[:3]}
""",
        """    pool = candidates[: max(limit, limit * 3)]
    blocked = await _blocked_pair_ids(str(cu["_id"])) if cu else set()
    top = _ksi_keep(pool, blocked, await _ksi_banned([m.get("author_id") for m in pool]))[:limit]
    want = {k for m in top for k in sorted(concept_hits.get(str(m["_id"]), {}), key=concept_hits.get(str(m["_id"]), {}).get, reverse=True)[:3]}
""")
    replace_once(out / "backend/server.py",
        """        s += min(m.get("likes_count", 0), 30) * 0.05 + min(m.get("views", 0), 200) * 0.005
        return s

    out = []
    seen = set()
    for m in sorted(candidates, key=score, reverse=True):
""",
        """        s += min(m.get("likes_count", 0), 30) * 0.05 + min(m.get("views", 0), 200) * 0.005
        return s

    blocked = await _blocked_pair_ids(str(cu["_id"])) if cu else set()
    candidates = _ksi_keep(candidates, blocked, await _ksi_banned([m.get("author_id") for m in candidates]))
    out = []
    seen = set()
    for m in sorted(candidates, key=score, reverse=True):
""")
    _patch_for_you(out, replace_once)
    _patch_concepts(out, replace_once)
    replace_once(out / "backend/server.py",
        '    ("/api/ai/search", (60, 600)),\n',
        '    ("/api/ai/search", (60, 600)),\n    ("/api/ksi/search", (60, 600)),\n')


def _patch_for_you(out, replace_once):
    """Member controls for For You: pause personalization and "show less like this"."""
    server = out / "backend/server.py"
    replace_once(server,
        """    ckey = ("foryou", uid, len(liked), len(saved))
    cached = None if (refresh and skip == 0) else _cache_get(ckey, 900)
    if cached is None:
        cached = _cache_set(ckey, await run_in_threadpool(ksi.recommend, sync_db(), liked, saved, [], 600))
    recs, interest = cached
""",
        """    prefs = ksi_prefs.normalize(await db.ksi_prefs.find_one({"_id": uid}) or {})
    ckey = ("foryou", uid, len(liked), len(saved), ksi_prefs.version(prefs))
    cached = None if (refresh and skip == 0) else _cache_get(ckey, 900)
    if cached is None:
        if prefs["paused"]:
            cached = _cache_set(ckey, ([], []))
        else:
            raw_recs, raw_interest = await run_in_threadpool(ksi.recommend, sync_db(), liked, saved, prefs["hidden"], 600)
            cached = _cache_set(ckey, (ksi_prefs.apply(raw_recs, prefs), ksi_prefs.interest(raw_interest, prefs)))
    recs, interest = cached
""")
    replace_once(server,
        """"_id": {"$nin": rec_oids}}).sort("created_at", -1).skip(offset).limit(limit - len(docs)).to_list(limit)
    items = await _attach_liked(docs, user)
""",
        """"_id": {"$nin": rec_oids + [ObjectId(h) for h in prefs["hidden"] if ObjectId.is_valid(h)]}}).sort("created_at", -1).skip(offset).limit(limit - len(docs)).to_list(limit)
    docs = _ksi_keep(docs, await _blocked_pair_ids(uid), await _ksi_banned([d.get("author_id") for d in docs]))
    items = await _attach_liked(docs, user)
""")
    replace_once(server,
        """    return {"items": items, "interest": interest, "count": len(items),
            "personalized": bool(reasons), "has_more": len(items) >= limit}
""",
        """    return {"items": items, "interest": interest, "count": len(items),
            "personalized": bool(reasons), "has_more": len(items) >= limit, "paused": prefs["paused"]}


class KsiPrefsReq(BaseModel):
    paused: Optional[bool] = None
    reset: bool = False


class KsiLessReq(BaseModel):
    media_id: str


@api_router.get("/ksi/prefs")
async def ksi_prefs_get(request: Request):
    user = await get_current_user(request)
    return ksi_prefs.public_view(await db.ksi_prefs.find_one({"_id": str(user["_id"])}) or {})


@api_router.put("/ksi/prefs")
async def ksi_prefs_put(req: KsiPrefsReq, request: Request):
    user = await get_current_user(request)
    uid = str(user["_id"])
    prefs = ksi_prefs.update(await db.ksi_prefs.find_one({"_id": uid}) or {}, paused=req.paused, reset=req.reset)
    await db.ksi_prefs.update_one({"_id": uid}, {"$set": prefs}, upsert=True)
    return ksi_prefs.public_view(prefs)


@api_router.post("/ksi/less")
async def ksi_show_less(req: KsiLessReq, request: Request):
    user = await get_current_user(request)
    uid = str(user["_id"])
    if not ObjectId.is_valid(req.media_id):
        raise HTTPException(status_code=400, detail="Invalid media id")
    rows = await db.ksi_content_concept.find(
        {"media_id": req.media_id, "state": {"$in": ["CONFIRMED", "PROBABLE", "POSSIBLE"]}},
        {"concept_key": 1, "confidence": 1}).sort("confidence", -1).limit(3).to_list(3)
    prefs = ksi_prefs.add_less(await db.ksi_prefs.find_one({"_id": uid}) or {}, req.media_id, [r.get("concept_key") for r in rows])
    await db.ksi_prefs.update_one({"_id": uid}, {"$set": prefs}, upsert=True)
    return ksi_prefs.public_view(prefs)
""")


def _patch_concepts(out, replace_once):
    """Concept pages list broader, narrower and co-occurring concepts as links."""
    server = out / "backend/server.py"
    replace_once(server,
        """    docs = await _media_by_ids(list(dict.fromkeys(cc["media_id"] for cc in ccs)))
    items = await _attach_liked(docs, cu)
""",
        """    docs = await _media_by_ids(list(dict.fromkeys(cc["media_id"] for cc in ccs)))
    related = await _ksi_related_concepts(key, concept, [str(d["_id"]) for d in docs])
    items = await _attach_liked(docs, cu)
""")
    replace_once(server,
        """"synonyms": concept.get("synonyms", []), "following": following}, "items": items, "count": len(items)}
""",
        """"synonyms": concept.get("synonyms", []), "following": following}, "items": items, "count": len(items),
            "related": related}


async def _ksi_related_concepts(key, concept, media_ids):
    ckey = ("concept_related", key)
    hit = _cache_get(ckey, 600)
    if hit is not None:
        return hit
    try:
        states = {"$in": ["CONFIRMED", "PROBABLE", "POSSIBLE"]}
        co = {}
        if media_ids:
            rows = await db.ksi_content_concept.find(
                {"media_id": {"$in": media_ids[:200]}, "state": states, "concept_key": {"$ne": key}},
                {"concept_key": 1}).limit(3000).to_list(3000)
            for row in rows:
                k = row.get("concept_key")
                if k:
                    co[k] = co.get(k, 0) + 1
        totals = await _concept_counts()
        parents = [p for p in (concept.get("parents") or []) if isinstance(p, str)]
        children = [d["_id"] for d in await db.ksi_concepts.find({"active": True, "parents": key}, {"_id": 1}).to_list(50)]
        want = list(set(co) | set(parents) | set(children))
        meta = {}
        if want:
            for d in await db.ksi_concepts.find({"_id": {"$in": want}, "active": True}, {"label": 1, "kind": 1}).to_list(len(want)):
                meta[d["_id"]] = (d.get("label") or d["_id"], d.get("kind") or "")
        return _cache_set(ckey, ksi_graph.related_concepts(key, co, totals, meta, parents, children))
    except Exception:
        logger.warning("ksi_related_concepts_failed")
        return []
""")
