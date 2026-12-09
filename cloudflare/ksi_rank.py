"""Pure KSI retrieval helpers.

No database, no Workers AI calls, and no member records. Search logs stay in the
caller and carry timings and counts only.
"""
import re
from datetime import datetime, timezone

RRF_K = 60
PASSAGE_CHARS = 1200
PASSAGE_OVERLAP = 200
MAX_PASSAGES = 4
V1_MODEL = "@cf/baai/bge-large-en-v1.5"
V2_MODEL = "@cf/baai/bge-m3"
V2_INDEX = "kinkvault-ksi-bge-m3-v2"
V2_DIMENSIONS = 1024
RERANK_MODEL = "@cf/baai/bge-reranker-base"
BACKFILL_LIMIT = 8
BACKFILL_GAP_SECONDS = 2

_WORD = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)?")
_GEAR = re.compile(r"[a-z0-9]+(?:[-/][a-z0-9]+)+")
_SPACE = re.compile(r"\s+")


# Query filler words. They are dropped from keyword matching (not from the vector text) so
# "the best leather outfits" does not pull in every caption that says "the".
STOPWORDS = frozenset((
    "a an and are as at be best by for from get give guys has have i in into is it me my of "
    "on or our show some that the their them these this those to up us we what with you your "
    "any all pics pic posts post stuff things"
).split())


def stem(tok):
    """Light plural folding: boots->boot, harnesses->harness, firefighters->firefighter."""
    if len(tok) <= 3 or not tok.isalpha():
        return tok
    if tok.endswith("ies") and len(tok) > 4:
        return tok[:-3] + "y"
    if tok.endswith("sses") or tok.endswith("xes") or tok.endswith("ches") or tok.endswith("shes"):
        return tok[:-2]
    if tok.endswith("s") and not tok.endswith(("ss", "us", "is")):
        return tok[:-1]
    return tok


def keyword_tokens(text):
    """Words, their plural-folded stems, and hyphenated gear names such as d-ring.

    Short tokens stay so brand codes match. Index and query share this function, so a
    plural on either side meets the singular on the other.
    """
    low = (text or "").lower()
    found = set(_WORD.findall(low))
    found.update(_GEAR.findall(low))
    found.update(stem(tok) for tok in list(found))
    return {tok for tok in found if len(tok) >= 2}


def query_tokens(text):
    """keyword_tokens without filler words. Falls back to every token if only filler is left."""
    toks = keyword_tokens(text)
    kept = {tok for tok in toks if tok not in STOPWORDS}
    return kept or toks


def _stem_phrase(text):
    words = re.sub(r"[_\-.]+", " ", (text or "").lower()).split()
    return " " + " ".join(stem(w) for w in words) + " "


def match_concepts(syn2key, query):
    """Ontology keys whose synonym appears in the query as whole words, plural-folded."""
    qlow = " " + re.sub(r"[_\-.]+", " ", (query or "").lower()) + " "
    qstem = _stem_phrase(query)
    found = set()
    for syn, key in (syn2key or {}).items():
        if not syn or not key:
            continue
        if f" {syn} " in qlow or _stem_phrase(syn) in qstem:
            found.add(key)
    return sorted(found)


def concept_order(concept_hits):
    """Media matching more of the query's concepts first, then the strongest single match."""
    def key(media_id):
        rows = concept_hits.get(media_id) or []
        confs = [float(r.get("confidence") or 0) for r in rows]
        return (-len({r.get("key") for r in rows}), -sum(confs), -max(confs or [0]), str(media_id))
    return sorted(concept_hits, key=key)


def reciprocal_rank_fusion(rankings, k=RRF_K):
    """Fuse ordered id lists. Higher is better. Ties break on the id so the order is stable."""
    scores = {}
    for ranking in rankings:
        seen = set()
        for rank, item in enumerate(ranking or []):
            if item is None or item in seen:
                continue
            seen.add(item)
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank + 1)
    ordered = sorted(scores.items(), key=lambda item: (-item[1], str(item[0])))
    return [item for item, _score in ordered], dict(ordered)


def apply_rerank(ordered_ids, rerank_rows, *, timed_out=False, failed=False):
    """Reorder with reranker scores. A timeout, failure, or unusable payload keeps the input order.

    Rows may only cite indexes into ordered_ids. An unknown index cannot add a hit.
    """
    ordered = list(ordered_ids or [])
    if timed_out or failed or not rerank_rows:
        return ordered, "fallback"
    used = set()
    scored = []
    for row in rerank_rows:
        if not isinstance(row, dict):
            continue
        idx = row.get("id")
        if not isinstance(idx, int) or isinstance(idx, bool) or idx < 0 or idx >= len(ordered) or idx in used:
            continue
        try:
            score = float(row.get("score"))
        except (TypeError, ValueError):
            continue
        used.add(idx)
        scored.append((score, idx))
    if not scored:
        return ordered, "fallback"
    scored.sort(key=lambda item: (-item[0], item[1]))
    ranked = [ordered[idx] for _score, idx in scored]
    ranked.extend(item for idx, item in enumerate(ordered) if idx not in used)
    return ranked, "rerank"


def _flag(value):
    return value is True or value == 1 or value == "true"


def content_visible(record, blocked_ids, banned_ids, *, staff=False):
    """Fail closed. Missing, deleted, private, hidden, blocked, or banned-author rows stay out.

    Staff can review private, hidden, blocked, and banned-author rows. Deleted rows stay out.
    """
    if not isinstance(record, dict):
        return False
    if _flag(record.get("is_deleted")):
        return False
    if staff:
        return True
    if _flag(record.get("is_private")) or _flag(record.get("hidden")):
        return False
    author = record.get("author_id")
    author = "" if author is None else str(author)
    if author and (author in set(blocked_ids or ()) or author in set(banned_ids or ())):
        return False
    return True


def metadata_filter(blocked_ids, *, metadata_enabled):
    """Vectorize metadata filter. Off until the index actually has metadata indexes."""
    if not metadata_enabled:
        return None
    filt = {"deleted": 0, "vis": "public"}
    authors = []
    for author in blocked_ids or ():
        if isinstance(author, str) and 0 < len(author) <= 64 and author not in authors:
            authors.append(author)
        if len(authors) >= 20:
            break
    if authors:
        filt["author"] = {"$nin": authors}
    return filt


def vector_metadata(record):
    """Small indexed metadata. No names, titles, or other member-readable fields."""
    if _flag(record.get("is_private")):
        vis = "private"
    elif _flag(record.get("hidden")):
        vis = "hidden"
    else:
        vis = "public"
    author = record.get("author_id")
    author = "" if author is None else str(author)
    return {"vis": vis, "deleted": 1 if _flag(record.get("is_deleted")) else 0, "author": author[:64]}


def keyword_rank(query, docs):
    """Exact phrase, tag and gear hits outrank a loose word overlap; covering more of the
    query's words beats repeating one of them. Filler words never score."""
    phrase = (query or "").strip().lower()
    wanted = query_tokens(phrase)
    stems = {stem(tok) for tok in wanted}
    scored = []
    for doc in docs or []:
        if not isinstance(doc, dict) or not doc.get("id"):
            continue
        title = str(doc.get("title") or "")
        tags = [str(tag).lower() for tag in (doc.get("tags") or [])]
        category = str(doc.get("category") or "")
        caption = str(doc.get("caption") or "")
        blob = " ".join([title, " ".join(tags), category, caption]).lower()
        score = 0.0
        if phrase and len(phrase) > 2 and phrase in blob:
            score += 5.0
        tagset = set(tags) | {stem(tag) for tag in tags}
        title_toks = keyword_tokens(title)
        fields = tagset | title_toks | keyword_tokens(category) | keyword_tokens(caption)
        exact = wanted & fields
        score += 3.0 * len(wanted & tagset)
        score += 2.0 * len(exact)
        score += 1.0 * len(wanted & title_toks)
        if stems:
            covered = {stem(tok) for tok in exact}
            score += 4.0 * len(covered & stems) / len(stems)
        if score <= 0:
            continue
        scored.append((score, str(doc["id"])))
    scored.sort(key=lambda item: (-item[0], item[1]))
    seen = set()
    ordered = []
    for _score, item in scored:
        if item in seen:
            continue
        seen.add(item)
        ordered.append(item)
    return ordered


def _clean(value):
    return _SPACE.sub(" ", str(value or "")).strip()


def prepare_passages(media, concept_labels=None, notes="", *, chunk_chars=PASSAGE_CHARS, overlap=PASSAGE_OVERLAP, max_passages=MAX_PASSAGES):
    """Lead with title, tags, category, and gear names. Chunk the long caption after that.

    bge-large-en-v1.5 keeps about 512 tokens and the old text put tags last, so names
    fell off the embedding. The lead passage fits the short model. Later passages are
    for the versioned bge-m3 index only.
    """
    media = media or {}
    title = _clean(media.get("title"))
    category = _clean(media.get("category"))
    tags = [_clean(tag) for tag in (media.get("tags") or []) if _clean(tag)]
    concepts = [_clean(label) for label in (concept_labels or []) if _clean(label)]
    filename = _clean(str(media.get("original_filename") or "").rsplit("/", 1)[-1])
    filename = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", filename).replace("_", " ").replace("-", " ")
    bits = []
    if title:
        bits.append("title: " + title)
    if category:
        bits.append("category: " + category)
    if tags:
        bits.append("tags: " + ", ".join(tags[:40]))
    if concepts:
        bits.append("concepts: " + ", ".join(concepts[:40]))
    if filename and filename.lower() not in title.lower():
        bits.append("file: " + filename[:120])
    gear = []
    for source in tags + [title, filename]:
        for token in _GEAR.findall(source.lower()):
            if token not in gear:
                gear.append(token)
    lead = "\n".join(bits)
    if gear:
        lead = (lead + "\n" if lead else "") + "gear: " + ", ".join(gear)
    body_parts = [_clean(media.get("ai_caption")), _clean(media.get("description")), _clean(notes)]
    body = "\n".join(part for part in body_parts if part)
    passages = []
    if lead:
        passages.append(lead[:chunk_chars])
    start = 0
    while body and len(passages) < max_passages and start < len(body):
        piece = body[start:start + chunk_chars].strip()
        if piece:
            passages.append(piece)
        if start + chunk_chars >= len(body):
            break
        start += max(1, chunk_chars - overlap)
    if not passages:
        passages.append(title or "untitled")
    return passages[:max_passages]


def media_id_from_vector(vector_id):
    return str(vector_id or "").split("#", 1)[0]


def collapse_chunk_scores(pairs):
    """One score per media id. Chunk ids look like mediaId#0. The best chunk wins."""
    best = {}
    for vector_id, score in pairs or []:
        media_id = media_id_from_vector(vector_id)
        if not media_id:
            continue
        try:
            value = float(score)
        except (TypeError, ValueError):
            continue
        if media_id not in best or value > best[media_id]:
            best[media_id] = value
    return best


def _when(value):
    if isinstance(value, datetime):
        value = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    return str(value or "")


def _instant(value):
    text = _when(value)
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def matches_filters(record, filters):
    """Natural-language filters (ksi_nl.parse). A record without a usable date fails a date filter."""
    if not filters:
        return True
    if not isinstance(record, dict):
        return False
    kind = filters.get("media_type")
    if kind and str(record.get("media_type") or "") != kind:
        return False
    if filters.get("since") or filters.get("until"):
        at = _instant(record.get("created_at"))
        if at is None:
            return False
        since = _instant(filters.get("since"))
        until = _instant(filters.get("until"))
        if since and at < since:
            return False
        if until and at >= until:
            return False
    return True


def apply_sort(ids, records, sort):
    """newest: created_at descending. popular: likes then views. Relevance order breaks ties."""
    if sort not in ("newest", "popular"):
        return list(ids)
    pos = {media_id: i for i, media_id in enumerate(ids)}
    def key(media_id):
        rec = (records or {}).get(media_id) or {}
        if sort == "newest":
            at = _instant(rec.get("created_at"))
            return (-(at.timestamp() if at else 0), pos[media_id])
        try:
            likes = float(rec.get("likes_count") or 0)
            views = float(rec.get("views") or 0)
        except (TypeError, ValueError):
            likes, views = 0.0, 0.0
        return (-likes, -views, pos[media_id])
    return sorted(ids, key=key)


def assemble_results(vector_ids, keyword_ids, concept_ids, records, blocked_ids, banned_ids, *, limit=20, rerank_rows=None, timed_out=False, failed=False, staff=False, rerank=True, filters=None):
    """Fuse, drop anything the viewer must not see or the query filtered out, then rerank."""
    fused, scores = reciprocal_rank_fusion([vector_ids, keyword_ids, concept_ids])
    visible = [media_id for media_id in fused if content_visible((records or {}).get(media_id), blocked_ids, banned_ids, staff=staff)
               and matches_filters((records or {}).get(media_id), filters)]
    mode = "skipped"
    if rerank and (rerank_rows is not None or timed_out or failed):
        visible, mode = apply_rerank(visible, rerank_rows or [], timed_out=timed_out, failed=failed)
    if filters and filters.get("sort"):
        visible = apply_sort(visible, records, filters.get("sort"))
    kept = visible[: max(0, int(limit))]
    return kept, mode, {media_id: scores.get(media_id, 0.0) for media_id in kept}


def rerank_passage(record):
    """Text sent to the reranker. Titles and tags only, never an author name."""
    if not isinstance(record, dict):
        return ""
    tags = ", ".join(str(tag) for tag in (record.get("tags") or [])[:20])
    parts = [str(record.get("title") or ""), str(record.get("category") or ""), tags, str(record.get("caption") or record.get("ai_caption") or "")[:600]]
    return "\n".join(part for part in parts if part).strip()


def image_understanding(enabled, media_type):
    """Design stub. This never reads image bytes and never calls a model.

    Proposed later step, still behind KSI_IMAGE_UNDERSTANDING and still not run here:
    caption a gear photo with the existing Workers AI vision model, then embed that
    caption as an extra v2 chunk with metadata kind=image. This account's Workers AI
    catalog has no image-embedding model, so caption-then-embed is the path. Video
    would use one existing poster frame, not a new frame extractor.
    """
    proposal = "caption-then-embed"
    if not enabled:
        return {"status": "disabled", "processed": False, "proposal": proposal}
    if media_type not in ("image", "video"):
        return {"status": "skipped", "processed": False, "proposal": proposal}
    return {"status": "stub", "processed": False, "proposal": proposal}


def cap_backfill(limit):
    try:
        count = int(limit)
    except (TypeError, ValueError):
        count = BACKFILL_LIMIT
    return max(1, min(count, BACKFILL_LIMIT))


def backfill_allowed(previous, now, gap_seconds=BACKFILL_GAP_SECONDS):
    if not previous or not now:
        return True
    try:
        prev = datetime.fromisoformat(str(previous).replace("Z", "+00:00"))
        current = datetime.fromisoformat(str(now).replace("Z", "+00:00"))
        if prev.tzinfo is None:
            prev = prev.replace(tzinfo=timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    return (current - prev).total_seconds() >= gap_seconds


def select_backfill(docs, last_id, limit, banned_ids):
    """Next visible documents after last_id, in id order. Does not call a model."""
    last = "" if last_id is None else str(last_id)
    eligible = []
    for doc in docs or []:
        if not isinstance(doc, dict):
            continue
        media_id = doc.get("_id", doc.get("id"))
        media_id = "" if media_id is None else str(media_id)
        if not media_id or (last and media_id <= last):
            continue
        if not content_visible(doc, (), banned_ids):
            continue
        eligible.append((media_id, doc))
    eligible.sort(key=lambda item: item[0])
    chosen = [doc for _media_id, doc in eligible[: cap_backfill(limit)]]
    cursor = str(chosen[-1].get("_id", chosen[-1].get("id"))) if chosen else last
    return chosen, cursor


def timing_record(**values):
    """Ints and short status words only. Callers must not pass query text or ids."""
    allowed = ("embed_ms", "vector_ms", "keyword_ms", "concept_ms", "rerank_ms", "total_ms", "candidates", "returned", "rerank", "index", "keyword_docs")
    out = {}
    for key in allowed:
        if key not in values:
            continue
        value = values[key]
        if key in ("rerank", "index"):
            out[key] = value if value in ("fallback", "rerank", "skipped", "v1", "v2") else "unknown"
        else:
            try:
                out[key] = int(value)
            except (TypeError, ValueError):
                out[key] = 0
    return out
