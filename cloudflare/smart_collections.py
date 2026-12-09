"""Smart collections: auto-built Explore rows from KSI concepts and public signals.

"New this week in <concept>" and "Trending <concept>". The pure helpers here are copied
into the backend; install() adds the route at build time. Rows are built only from public,
visible media (not deleted, private, hidden, scheduled or from banned authors) and hold
media ids and concept labels only, so the cached copy is public and identical for everyone.
Each request re-hydrates through _media_by_ids (re-checks visibility) and then removes the
viewer's blocked and undiscoverable authors; that per-viewer result is never cached.
"""
import math
from datetime import datetime, timezone
import shutil

MIN_ITEMS = 4        # a row needs at least this many items
MAX_ROW_IDS = 30     # ids kept per row in the public cache
NEW_ROWS = 3
TRENDING_ROWS = 3


def age_days(created_at, now):
    """Age in days for an ISO string or a datetime; unknown dates count as old."""
    try:
        if isinstance(created_at, datetime):
            made = created_at
        else:
            made = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
        if made.tzinfo is None:
            made = made.replace(tzinfo=timezone.utc)
        return max(0.0, (now - made).total_seconds() / 86400)
    except (TypeError, ValueError):
        return 9999.0


def add_tag_concepts(by_media, docs, meta):
    """Add concept keys for tags that equal an active concept key (case-insensitive)."""
    lower = {str(k).lower(): k for k in meta}
    for d in docs:
        mid = str(d["_id"])
        have = set(by_media.get(mid, ()))
        for tag in d.get("tags") or []:
            key = lower.get(str(tag).strip().lower())
            if key and key not in have:
                by_media.setdefault(mid, []).append(key)
                have.add(key)
    return by_media


def trend_score(doc, age_days):
    """Engagement over age, the same signals the feed uses (views, likes, comments)."""
    views = max(0, int(doc.get("views") or 0))
    likes = max(0, int(doc.get("likes_count") or 0))
    comments = max(0, int(doc.get("comments_count") or 0))
    engagement = math.log1p(views) + 1.6 * math.log1p(likes) + 1.2 * math.log1p(comments)
    return engagement / (1.0 + max(0.0, float(age_days)) / 3.0)


def _group(ordered_ids, concepts_by_media, meta):
    groups = {}
    for mid in ordered_ids:
        for key in concepts_by_media.get(mid, ()):
            if key in meta:
                groups.setdefault(key, []).append(mid)
    return groups


GENERIC = {"man", "men", "woman", "women", "person", "people", "black", "white", "red", "blue", "green",
           "hair", "indoor", "outdoor", "amateur", "photo", "video", "male", "adult", "gay"}
# Concept kinds that describe the backdrop or props, not the kink or look.
SKIP_KINDS = {"object", "environment"}


def _specific(key, meta, sizes):
    """Skip generic or near-universal concepts so rows say something."""
    label = str(meta[key][0]).lower()
    if key in GENERIC or label in GENERIC or label.split(" ")[0] in GENERIC:
        return False
    if str(meta[key][1] or "").lower() in SKIP_KINDS:
        return False
    total = sizes.get("_total") or 0
    return not total or sizes.get(key, 0) <= 0.6 * total


def build_rows(new_ids, trending_ids, concepts_by_media, meta, trend_scores=None, new_days=7, sizes=None):
    """new_ids newest first, trending_ids best first -> rows interleaved new/trending.

    meta: {concept_key: (label, kind)} for active concepts only.
    new_days: window used for the "new" rows (7, or 30 when a week is too thin).
    sizes: {concept_key: public item count, "_total": posts considered} to drop generic concepts.
    """
    trend_scores = trend_scores or {}
    sizes = sizes or {}
    label_new = "New this week in " if new_days <= 7 else "New this month in "
    new_groups = _group(new_ids, concepts_by_media, meta)
    picked_new = sorted((k for k, ids in new_groups.items() if len(ids) >= MIN_ITEMS and _specific(k, meta, sizes)),
                        key=lambda k: (-len(new_groups[k]), k))[:NEW_ROWS]
    trend_groups = _group(trending_ids, concepts_by_media, meta)
    used = set(picked_new)
    trend_rank = sorted((k for k, ids in trend_groups.items()
                         if len(ids) >= MIN_ITEMS and k not in used and _specific(k, meta, sizes)),
                        key=lambda k: (-sum(trend_scores.get(m, 0.0) for m in trend_groups[k]), k))[:TRENDING_ROWS]
    new_rows = [{"key": k, "label": meta[k][0], "kind": meta[k][1], "type": "new",
                 "title": label_new + meta[k][0], "media_ids": new_groups[k][:MAX_ROW_IDS]} for k in picked_new]
    trend_rows = [{"key": k, "label": meta[k][0], "kind": meta[k][1], "type": "trending",
                   "title": "Trending " + meta[k][0], "media_ids": trend_groups[k][:MAX_ROW_IDS]} for k in trend_rank]
    rows = []
    for i in range(max(len(new_rows), len(trend_rows))):
        rows.extend(r[i] for r in (new_rows, trend_rows) if i < len(r))
    return rows


def fill_rows(rows, docs_by_id, per):
    """Distribute already visibility-checked docs into rows; drops rows that fall under MIN_ITEMS."""
    out = []
    for row in rows:
        docs = [docs_by_id[m] for m in row["media_ids"] if m in docs_by_id][:per]
        if len(docs) >= MIN_ITEMS:
            out.append((row, docs))
    return out


ROUTE = r'''

# --- Smart collections (smart_collections.install) ---
import smart_collections

_SMART_TTL = 600
_SMART_PUBLIC = {"is_deleted": {"$ne": True}, "is_private": {"$ne": True}, "hidden": {"$ne": True}}


async def _smart_rows_public():
    """Public, non-personalized rows (ids and labels only), cached 10 minutes for everyone."""
    hit = _cache_get("smart_collections", _SMART_TTL)
    if hit is not None:
        return hit
    try:
        now = datetime.now(timezone.utc)
        # No date filter in the query: created_at may be a string or a BSON date, and a string
        # bound would silently drop BSON dates. Newest first, filtered by parsed age below.
        proj = {"created_at": 1, "views": 1, "likes_count": 1, "comments_count": 1, "author_id": 1, "tags": 1}
        recent = await db.media.find(dict(_SMART_PUBLIC), proj).sort("created_at", -1).limit(3000).to_list(3000)
        banned = await _ksi_banned([d.get("author_id") for d in recent])
        ages = {}
        kept = []
        for d in recent:
            if str(d.get("author_id") or "") in banned:
                continue
            age = smart_collections.age_days(d.get("created_at"), now)
            if age <= 30:
                kept.append(d)
                ages[str(d["_id"])] = age
        recent = kept
        new_days = 7
        new_ids = [str(d["_id"]) for d in recent if ages[str(d["_id"])] <= 7]
        if len(new_ids) < 150:
            new_days = 30
            new_ids = [str(d["_id"]) for d in recent]
        scores = {str(d["_id"]): smart_collections.trend_score(d, ages[str(d["_id"])]) for d in recent}
        trending_ids = sorted(scores, key=lambda m: -scores[m])[:400]
        want = list(dict.fromkeys(new_ids[:1500] + trending_ids))
        by_media = {}
        if want:
            rows = await db.ksi_content_concept.find(
                {"media_id": {"$in": want}, "state": {"$in": ["CONFIRMED", "PROBABLE", "POSSIBLE"]}},
                {"media_id": 1, "concept_key": 1}).to_list(30000)
            for r in rows:
                if r.get("concept_key"):
                    by_media.setdefault(r["media_id"], []).append(r["concept_key"])
        meta = {}
        for d in await db.ksi_concepts.find({"active": True}, {"label": 1, "kind": 1}).to_list(5000):
            meta[d["_id"]] = (d.get("label") or d["_id"], d.get("kind") or "")
        # Fallback: posts the KSI has not linked to concepts yet still carry tags; a tag that is an
        # active concept key counts for that concept. Only public posts (filtered above) are used.
        linked = sum(1 for m in want if by_media.get(m))
        if want and linked < 0.5 * len(want):
            smart_collections.add_tag_concepts(by_media, recent, meta)
        sizes = {}
        for ks in by_media.values():
            for k in set(ks):
                sizes[k] = sizes.get(k, 0) + 1
        sizes["_total"] = len(want)
        rows_out = smart_collections.build_rows(new_ids, trending_ids, by_media, meta, scores, new_days, sizes)
        if not rows_out:
            return []  # never cache an empty result for 10 minutes
        return _cache_set("smart_collections", rows_out)
    except Exception:
        logger.warning("smart_collections_failed")
        return []


@api_router.get("/home/smart-collections")
async def home_smart_collections(request: Request, response: StarletteResponse, per: int = 12):
    cu = await optional_user(request)
    per = max(smart_collections.MIN_ITEMS, min(int(per or 12), 20))
    rows = await _smart_rows_public()
    ids = list(dict.fromkeys(m for row in rows for m in row["media_ids"]))
    docs = await _media_by_ids(ids)  # re-checks deleted, private, hidden and banned
    if cu:
        docs = _ksi_keep(docs, await _blocked_pair_ids(str(cu["_id"])), ())
    docs = member_privacy.drop_authors(docs, await member_privacy.discovery_excluded(db, cu))
    filled = smart_collections.fill_rows(rows, {str(d["_id"]): d for d in docs}, per)
    out = []
    for row, row_docs in filled:
        items = await _attach_liked(row_docs, cu)
        out.append({"key": row["key"], "label": row["label"], "kind": row["kind"], "type": row["type"],
                    "title": row["title"], "items": items})
    response.headers["Cache-Control"] = "private, no-store" if cu else "public, max-age=60"
    return {"collections": out}


app.include_router(api_router)
'''


def install(root, out):
    shutil.copy(root / "cloudflare" / "smart_collections.py", out / "backend" / "smart_collections.py")
    path = out / "backend" / "server.py"
    text = path.read_text(encoding="utf-8")
    anchor = "\napp.include_router(api_router)\n"
    if text.count(anchor) != 1:
        raise RuntimeError(f"smart collections anchor not unique ({text.count(anchor)})")
    path.write_text(text.replace(anchor, ROUTE), encoding="utf-8")
    shutil.copy(root / "frontend" / "src" / "components" / "SmartCollections.jsx",
                out / "frontend" / "src" / "components" / "SmartCollections.jsx")
