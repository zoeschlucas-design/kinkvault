"""KSI query, index, and backfill orchestration.

Imported by the patched native backend. Fusion and privacy rules live in ksi_rank
so they can be tested without D1, Vectorize, or Workers AI. This module does not
log query text, titles, or member ids.
"""
import logging
import os
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

import ksi_rank

logger = logging.getLogger(__name__)
KEYWORDS = None
# Last 200 search totals (milliseconds only) for the admin dashboard.
TIMINGS = deque(maxlen=200)
# The embed + vector round trip runs beside the keyword and concept legs.
_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ksi")
_VOCAB = {"at": 0.0, "value": None}
VOCAB_SECS = 300
# Query embeddings by normalized text. Memory only, never logged.
_EMBED_CACHE = {}
EMBED_TTL = 900
EMBED_MAX = 1000


_RERANK_CACHE = {}
_RERANK_PENDING = set()
RERANK_TTL = 900
RERANK_MAX = 1000
_RERANK_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ksi-rerank")


_VECTOR_CACHE = {}


def _remember(cache, key, value, cap=1000):
    if len(cache) >= cap:
        for old, _v in sorted(cache.items(), key=lambda kv: kv[1][0])[:cap // 10]:
            cache.pop(old, None)
    cache[key] = value


def _semantic_budget():
    """Seconds a search waits for the embed + vector leg. 0 disables the budget."""
    try:
        return max(0.0, float(os.environ.get("KSI_SEMANTIC_BUDGET_MS", "450")) / 1000.0)
    except ValueError:
        return 0.45


def warm_queries(sync_db, phrases, pause=0.05):
    """Background: embed and look up common phrases so first searches hit the caches."""
    import workers_ai
    done = 0
    for phrase in phrases:
        phrase = " ".join(str(phrase or "").split())[:80]
        if not phrase:
            continue
        try:
            choice = _index_choice()
            vec, cached = _embed_cached(workers_ai, phrase, choice)
            if vec and not cached:
                vkey = _vector_key(choice, phrase, None, False, ())
                found, name = _vector_hits(sync_db, vec, set(), False, index=choice)
                _remember(_VECTOR_CACHE, vkey, (time.time(), found, name))
                done += 1
                time.sleep(pause)
        except Exception:
            logger.warning("ksi_warm_query_failed")
    logger.info("ksi_warm_queries %s", {"embedded": int(done)})


def _remember_rerank(rkey, rows):
    if len(_RERANK_CACHE) >= RERANK_MAX:
        for old, _v in sorted(_RERANK_CACHE.items(), key=lambda kv: kv[1][0])[:RERANK_MAX // 10]:
            _RERANK_CACHE.pop(old, None)
    _RERANK_CACHE[rkey] = (time.time(), rows)


def _schedule_rerank(rkey, query, texts):
    if rkey in _RERANK_PENDING or len(_RERANK_PENDING) >= 8:
        return
    _RERANK_PENDING.add(rkey)

    def run():
        import workers_ai
        try:
            rows = workers_ai.rerank(query, texts, timeout_s=2.0)
            if rows:
                _remember_rerank(rkey, rows)
        except Exception:
            logger.warning("ksi_rerank_background_failed")
        finally:
            _RERANK_PENDING.discard(rkey)
    _RERANK_POOL.submit(run)


def _index_choice():
    """"v2" only when KSI_INDEX is exactly v2. Anything else serves v1."""
    return "v2" if os.environ.get("KSI_INDEX", "v1").strip().lower() == "v2" else "v1"


def _meta_enabled(index, staff):
    return (_flag("KSI_VECTOR_METADATA") or index == "v2") and not staff


def _vector_key(index, query, filters, staff, blocked):
    filt = ksi_rank.metadata_filter(blocked, metadata_enabled=_meta_enabled(index, staff))
    return (index, " ".join((query or "").lower().split())[:300], bool(filters), bool(staff), repr(filt))


def _embed_cached(workers_ai, query, index="v1"):
    key = ("v2:" if index == "v2" else "") + " ".join((query or "").lower().split())[:300]
    now = time.time()
    hit = _EMBED_CACHE.get(key)
    if hit and now - hit[0] < EMBED_TTL:
        return hit[1], True
    if not workers_ai.enabled():
        vec = []
    elif index == "v2":
        vec = workers_ai.embed_model(query, workers_ai.V2_EMBED_MODEL)
    else:
        vec = workers_ai.embed_text(query)
    if vec:
        if len(_EMBED_CACHE) >= EMBED_MAX:
            for old, _v in sorted(_EMBED_CACHE.items(), key=lambda kv: kv[1][0])[:EMBED_MAX // 10]:
                _EMBED_CACHE.pop(old, None)
        _EMBED_CACHE[key] = (now, vec)
    return vec, False
CONCEPT_ROWS = 800


def _flag(name, default="0"):
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


def _ms(start):
    return int((time.perf_counter() - start) * 1000)


class _KeywordIndex:
    """In-memory exact token index of public titles, tags, categories, and short captions.

    Built from the snapshot the container already loaded. Refresh is infrequent.
    Visibility is checked again on the fused hits, so a hide or delete is not
    stuck for the life of this cache. Private, hidden, deleted, and banned-author
    rows are not inserted.
    """

    REFRESH_SECS = 600
    MAX_DOCS = 20000

    def __init__(self):
        self.lock = threading.Lock()
        self.refreshing = False
        self.built = 0.0
        self.tokens = {}
        self.docs = {}

    def search(self, sync_db, query, limit=80):
        self._ensure(sync_db)
        toks = sorted(ksi_rank.query_tokens(query))
        seen = []
        known = set()
        for tok in toks:
            for media_id in self.tokens.get(tok, ()):
                if media_id in known:
                    continue
                known.add(media_id)
                seen.append(media_id)
                if len(seen) >= 400:
                    break
        docs = [self.docs[media_id] for media_id in seen if media_id in self.docs]
        return ksi_rank.keyword_rank(query, docs)[:limit], len(self.docs)

    def _ensure(self, sync_db):
        if self.docs and time.time() - self.built < self.REFRESH_SECS:
            return
        if self.docs:
            # Stale: rebuild in the background and keep serving the current index, so no
            # search request pays for a full rebuild after the first one.
            if not self.refreshing:
                self.refreshing = True
                threading.Thread(target=self._refresh, args=(sync_db,), daemon=True, name="ksi-keywords").start()
            return
        with self.lock:
            if self.docs:
                return
            self._build(sync_db)

    def _refresh(self, sync_db):
        try:
            with self.lock:
                self._build(sync_db)
        except Exception:
            logger.warning("ksi_keyword_refresh_failed")
        finally:
            self.refreshing = False

    def warm(self, sync_db):
        """Build the index off the request path (called at startup)."""
        def run():
            try:
                self._ensure(sync_db)
            except Exception:
                logger.warning("ksi_keyword_warm_failed")
        threading.Thread(target=run, daemon=True, name="ksi-keywords-warm").start()

    def _build(self, sync_db):
        banned = set()
        try:
            for user in sync_db.users.find({"banned": True}, {"_id": 1}):
                banned.add(str(user["_id"]))
        except Exception:
            logger.warning("ksi_keyword_banned_lookup_failed")
        tokens = {}
        docs = {}
        try:
            cursor = sync_db.media.find(
                {"is_deleted": {"$ne": True}, "is_private": {"$ne": True}, "hidden": {"$ne": True}},
                {"title": 1, "tags": 1, "category": 1, "ai_caption": 1, "author_id": 1,
                 "is_deleted": 1, "is_private": 1, "hidden": 1, "video_scenes": 1})
        except Exception:
            logger.warning("ksi_keyword_build_failed")
            self.built = time.time()
            return
        for count, media in enumerate(cursor):
            if count >= self.MAX_DOCS:
                break
            if not ksi_rank.content_visible(media, (), banned):
                continue
            media_id = str(media.get("_id") or "")
            if not media_id:
                continue
            caption = str(media.get("ai_caption") or "")[:240]
            scenes = " ".join(str((row or {}).get("caption") or "") for row in (media.get("video_scenes") or [])[:4] if isinstance(row, dict))
            if scenes:
                caption = (caption + " " + scenes[:600]).strip()
            doc = {
                "id": media_id,
                "title": media.get("title") or "",
                "tags": list(media.get("tags") or []),
                "category": media.get("category") or "",
                "caption": caption,
                "author_id": media.get("author_id"),
            }
            docs[media_id] = doc
            blob = " ".join([doc["title"], doc["category"], caption, " ".join(str(tag) for tag in doc["tags"])])
            for tok in ksi_rank.keyword_tokens(blob):
                bucket = tokens.setdefault(tok, [])
                if len(bucket) < 500:
                    bucket.append(media_id)
        self.tokens = tokens
        self.docs = docs
        self.built = time.time()


def keyword_index():
    global KEYWORDS
    if KEYWORDS is None:
        KEYWORDS = _KeywordIndex()
    return KEYWORDS


def _vocab_cached(sync_db):
    import ksi
    now = time.time()
    if _VOCAB["value"] is not None and now - _VOCAB["at"] < VOCAB_SECS:
        return _VOCAB["value"]
    syn2key, _concepts = ksi._vocab(sync_db)
    _VOCAB["value"], _VOCAB["at"] = syn2key, now
    return syn2key


def _concept_leg(sync_db, query):
    try:
        syn2key = _vocab_cached(sync_db)
    except Exception:
        logger.warning("ksi_vocab_failed")
        return [], {}
    matched = ksi_rank.match_concepts(syn2key, query)
    hits = {}
    if not matched:
        return matched, hits
    try:
        rows = sync_db.ksi_content_concept.find(
            {"concept_key": {"$in": matched}, "state": {"$in": ["CONFIRMED", "PROBABLE", "POSSIBLE"]}},
            {"media_id": 1, "concept_key": 1, "confidence": 1}).sort("confidence", -1).limit(CONCEPT_ROWS * len(matched))
    except Exception:
        logger.warning("ksi_concept_lookup_failed")
        return matched, hits
    for row in rows:
        media_id = row.get("media_id")
        if not media_id:
            continue
        hits.setdefault(media_id, []).append({"key": row.get("concept_key"), "confidence": row.get("confidence", 0)})
    return matched, hits


def _load_records(sync_db, media_ids):
    from bson import ObjectId
    oids = []
    for media_id in media_ids:
        base = ksi_rank.media_id_from_vector(media_id)
        if ObjectId.is_valid(base):
            oids.append(ObjectId(base))
    if not oids:
        return {}
    found = {}
    try:
        rows = sync_db.media.find(
            {"_id": {"$in": oids[:500]}},
            {"title": 1, "tags": 1, "category": 1, "ai_caption": 1, "author_id": 1,
             "is_deleted": 1, "is_private": 1, "hidden": 1, "created_at": 1, "media_type": 1,
             "likes_count": 1, "views": 1})
    except Exception:
        logger.warning("ksi_access_lookup_failed")
        return {}
    for row in rows:
        found[str(row.get("_id"))] = row
    return found


def _banned_ids(sync_db, records):
    from bson import ObjectId
    oids = []
    for record in records.values():
        author = record.get("author_id")
        if author and ObjectId.is_valid(str(author)):
            oids.append(ObjectId(str(author)))
    if not oids:
        return set()
    try:
        rows = sync_db.users.find({"_id": {"$in": oids[:500]}, "banned": True}, {"_id": 1})
    except Exception:
        logger.warning("ksi_banned_lookup_failed")
        return set()
    return {str(row.get("_id")) for row in rows}


def _vector_hits(sync_db, qvec, blocked, staff, deep=False, index="v1"):
    import ksi
    if not qvec:
        return {}, "v1"
    use_v2 = index == "v2"
    # v2 vectors carry vis/deleted/author metadata, so the filter is always on for them.
    meta_on = _meta_enabled(index, staff)
    filt = ksi_rank.metadata_filter(blocked, metadata_enabled=meta_on)
    try:
        remote = ksi.VECTORS.similarities(sync_db, qvec, 100 if (deep or use_v2) else 80, filt, "v2" if use_v2 else None)
    except Exception:
        logger.warning("ksi_vector_fallback_failed")
        remote = {}
    ranked = sorted((remote or {}).items(), key=lambda item: (-float(item[1] or 0), str(item[0])))
    kept = {media_id: score for media_id, score in ranked if float(score or 0) > 0.15}
    return kept, ("v2" if use_v2 else "v1")


def run_search(sync_db, query, limit=20, blocked_ids=(), staff=False, filters=None, timing=None):
    import workers_ai
    started = time.perf_counter()
    limit = max(1, min(int(limit or 20), 60))
    blocked = set(blocked_ids or ())
    query = (query or "").strip()
    if not query:
        return [], []
    def _semantic():
        t0 = time.perf_counter()
        choice = _index_choice()
        vec, cached = _embed_cached(workers_ai, query, choice)
        e_ms = _ms(t0)
        t1 = time.perf_counter()
        vkey = _vector_key(choice, query, filters, staff, blocked)
        hit = _VECTOR_CACHE.get(vkey)
        if hit and time.time() - hit[0] < EMBED_TTL:
            found, name = hit[1], hit[2]
        else:
            found, name = _vector_hits(sync_db, vec, blocked, staff, deep=bool(filters), index=choice)
            if choice == "v2" and not found:
                # v2 answered nothing: serve v1 with a v1 embedding (the two models do not mix).
                vec1, _c1 = _embed_cached(workers_ai, query, "v1")
                found, name = _vector_hits(sync_db, vec1, blocked, staff, deep=bool(filters), index="v1")
            if vec:
                _remember(_VECTOR_CACHE, vkey, (time.time(), found, name))
        cache_state["embed"] = 1 if cached else 0
        return found, name, e_ms, _ms(t1)

    cache_state = {"embed": 0}
    rerank_state = 0
    semantic_job = _POOL.submit(_semantic)
    keyword_started = time.perf_counter()
    keyword_docs = 0
    try:
        keyword_ids, keyword_docs = keyword_index().search(sync_db, query, 200 if filters else 80)
    except Exception:
        logger.warning("ksi_keyword_failed")
        keyword_ids = []
    keyword_ms = _ms(keyword_started)
    concept_started = time.perf_counter()
    matched, concept_hits = _concept_leg(sync_db, query)
    concept_ms = _ms(concept_started)
    concept_ids = ksi_rank.concept_order(concept_hits)
    budget = _semantic_budget()
    wait = max(0.05, budget - (time.perf_counter() - started)) if budget else 8
    semantic_used = 1
    try:
        sims, index_name, embed_ms, vector_ms = semantic_job.result(timeout=wait)
    except FutureTimeout:
        # Slow embed or vector call: answer with keyword + concept results now. The job
        # keeps running and caches the embedding and neighbours for the next search.
        sims, index_name, embed_ms, vector_ms = {}, "v1", _ms(started), 0
        semantic_used = 0
    except Exception:
        logger.warning("ksi_semantic_leg_failed")
        sims, index_name, embed_ms, vector_ms = {}, "v1", 0, 0
        semantic_used = 0
    vector_ids = list(sims.keys())[:100 if filters else 40]
    fused, _scores = ksi_rank.reciprocal_rank_fusion([vector_ids, keyword_ids, concept_ids])
    records = _load_records(sync_db, fused[:400 if filters else 120])
    banned = set() if staff else _banned_ids(sync_db, records)
    rerank = _flag("KSI_RERANK", "1")
    elapsed = time.perf_counter() - started
    rerank_rows = None
    timed_out = False
    failed = False
    rerank_ms = 0
    rerank_state = 0
    if rerank:
        visible_preview = [media_id for media_id in fused if ksi_rank.content_visible(records.get(media_id), blocked, banned, staff=staff)
                           and ksi_rank.matches_filters(records.get(media_id), filters)][:20]
        texts = [ksi_rank.rerank_passage(records.get(media_id)) for media_id in visible_preview]
        if len([text for text in texts if text]) >= 2:
            rkey = (" ".join(query.lower().split())[:300], repr(sorted((filters or {}).items())), tuple(visible_preview))
            hit = _RERANK_CACHE.get(rkey)
            if hit and time.time() - hit[0] < RERANK_TTL:
                rerank_rows = hit[1]
                rerank_state = 2
            elif _flag("KSI_RERANK_SYNC") and elapsed < 0.45:
                rerank_started = time.perf_counter()
                rows = workers_ai.rerank(query, texts, timeout_s=0.35)
                rerank_ms = _ms(rerank_started)
                if rows is None:
                    timed_out = True
                    failed = True
                else:
                    rerank_rows = rows
                    rerank_state = 1
                    _remember_rerank(rkey, rows)
            else:
                # Fused order now; the reranked order is computed off the request path
                # and used for the same query and candidates for the next 15 minutes.
                _schedule_rerank(rkey, query, texts)
                rerank = False
        else:
            rerank = False
    kept, mode, scores = ksi_rank.assemble_results(
        vector_ids, keyword_ids, concept_ids, records, blocked, banned,
        limit=limit, rerank_rows=rerank_rows, timed_out=timed_out, failed=failed,
        staff=staff, rerank=rerank or timed_out, filters=filters)
    results = []
    for media_id in kept:
        results.append({
            "media_id": media_id,
            "score": round(scores.get(media_id, 0.0), 4),
            "semantic": round(float(sims.get(media_id, 0.0) or 0.0), 3),
            "matched_concepts": concept_hits.get(media_id, []),
        })
    TIMINGS.append(_ms(started))
    logger.info("ksi_timing %s", ksi_rank.timing_record(
        embed_ms=embed_ms, vector_ms=vector_ms, keyword_ms=keyword_ms, concept_ms=concept_ms,
        rerank_ms=rerank_ms, total_ms=_ms(started), candidates=len(fused), returned=len(results),
        rerank=mode, index=index_name, keyword_docs=keyword_docs))
    if isinstance(timing, dict):
        timing.update({"embed": embed_ms, "vector": vector_ms, "keyword": keyword_ms, "concept": concept_ms,
                       "rerank": rerank_ms, "ksi": _ms(started), "embedcache": cache_state["embed"],
                       "rerankmode": rerank_state, "semantic": semantic_used})
    return results, matched


def index_vectors(sync_db, media, concept_labels, notes, now):
    """Embed the lead passage into v1, and every passage (up to four) into v2 for new uploads."""
    import ksi
    import workers_ai
    passages = ksi_rank.prepare_passages(media, concept_labels, notes)
    try:
        _index_v2(media, passages)
    except Exception:
        logger.warning("ksi_v2_write_deferred")
    lead = passages[0][:1500]
    vec = workers_ai.embed_text(lead)
    media_id = str(media.get("_id") or "")
    if not media_id or not vec:
        ksi_rank.image_understanding(_flag("KSI_IMAGE_UNDERSTANDING"), media.get("media_type"))
        return
    sync_db.ksi_embeddings.update_one({"media_id": media_id, "scope": "content"}, {"$set": {
        "media_id": media_id, "scope": "content", "vector": vec, "dim": len(vec),
        "text": lead, "model": workers_ai.EMBED_MODEL, "created_at": now}}, upsert=True)
    meta = ksi_rank.vector_metadata(media) if _flag("KSI_VECTOR_METADATA") else None
    ksi.VECTORS.upsert(media_id, vec, meta)
    ksi_rank.image_understanding(_flag("KSI_IMAGE_UNDERSTANDING"), media.get("media_type"))


def _index_v2(media, passages):
    """Write the bge-m3 passages for one item into v2. Off with KSI_V2_WRITE=0. Never raises into the caller."""
    import ksi
    import workers_ai
    if not _flag("KSI_V2_WRITE", "1") or not passages or not workers_ai.enabled():
        return 0
    media_id = str(media.get("_id") or "")
    if not media_id:
        return 0
    meta = ksi_rank.vector_metadata(media)
    wrote = 0
    for index, passage in enumerate(passages[: ksi_rank.MAX_PASSAGES]):
        vec = workers_ai.embed_model(passage, workers_ai.V2_EMBED_MODEL)
        if not vec or len(vec) != ksi_rank.V2_DIMENSIONS:
            break
        ksi.VECTORS.upsert(f"{media_id}#{index}", vec, meta, index="v2")
        wrote += 1
    return wrote


def backfill_step(sync_db):
    """One rate-limited v2 batch. The cron never calls this. The route is off unless the env flag is set."""
    from datetime import datetime, timezone
    import ksi
    import workers_ai
    if not _flag("KSI_EMBED_BACKFILL"):
        return {"ok": False, "ran": False}
    now = datetime.now(timezone.utc).isoformat()
    state = {}
    try:
        state = sync_db.ksi_backfill.find_one({"_id": "bge-m3-v2"}) or {}
    except Exception:
        state = {}
    if not ksi_rank.backfill_allowed(state.get("updated_at"), now):
        return {"ok": True, "ran": False, "retry": True, "embedded": 0}
    banned = set()
    try:
        banned = {str(user.get("_id")) for user in sync_db.users.find({"banned": True}, {"_id": 1})}
    except Exception:
        logger.warning("ksi_backfill_banned_lookup_failed")
    try:
        docs = list(sync_db.media.find({}, {
            "title": 1, "description": 1, "ai_caption": 1, "tags": 1, "category": 1,
            "original_filename": 1, "is_deleted": 1, "is_private": 1, "hidden": 1,
            "author_id": 1, "media_type": 1}))
    except Exception:
        logger.warning("ksi_backfill_read_failed")
        return {"ok": False, "ran": False, "error": "read_failed"}
    chosen, _cursor = ksi_rank.select_backfill(docs, state.get("last_id") or "", ksi_rank.BACKFILL_LIMIT, banned)
    embedded = 0
    last_id = state.get("last_id") or ""
    error = None
    for media in chosen:
        media_id = str(media.get("_id"))
        passages = ksi_rank.prepare_passages(media, [], "")
        vectors = []
        for passage in passages:
            vec = workers_ai.embed_model(passage, workers_ai.V2_EMBED_MODEL)
            if not vec:
                error = "embed_failed"
                break
            if len(vec) != ksi_rank.V2_DIMENSIONS:
                error = "dimension_mismatch"
                break
            vectors.append(vec)
        last_id = media_id
        if error:
            break
        meta = ksi_rank.vector_metadata(media)
        for index, vec in enumerate(vectors):
            ksi.VECTORS.upsert(f"{media_id}#{index}", vec, meta, index="v2")
        embedded += 1
    try:
        sync_db.ksi_backfill.update_one({"_id": "bge-m3-v2"}, {"$set": {
            "_id": "bge-m3-v2", "last_id": last_id,
            "embedded": int(state.get("embedded") or 0) + embedded,
            "updated_at": now, "error": error, "model": workers_ai.V2_EMBED_MODEL,
            "index": ksi_rank.V2_INDEX}}, upsert=True)
    except Exception:
        logger.warning("ksi_backfill_state_failed")
    return {"ok": error is None, "ran": True, "embedded": embedded, "error": error}


def latency_summary():
    values = sorted(TIMINGS)
    if not values:
        return {"count": 0, "p50_ms": 0, "p95_ms": 0}
    def pick(p):
        return values[min(len(values) - 1, int(round(p / 100.0 * (len(values) - 1))))]
    return {"count": len(values), "p50_ms": pick(50), "p95_ms": pick(95), "max_ms": values[-1]}
