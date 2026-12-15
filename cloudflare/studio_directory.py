"""Studios directory and studio pages (Dec 13 2026).

Studios come from the studio_watermark field on MongoDB media documents (set by AI watermark
reading or by a manual edit; see metadata_locks.py). Records written before studios existed have
no studio_watermark and are simply left out. Spellings that differ only in case, spaces or
punctuation ("Frat X", "fratx") share one studio, addressed by its slug (the studio_key).

Privacy: every count, cover and post list uses the public media filter (not deleted, not private,
not hidden) plus the viewer's hidden and undiscoverable authors, so nothing private can leak.
"""

import hashlib
import re
import unicodedata
import shutil

PUBLIC = {"is_deleted": {"$ne": True}, "is_private": {"$ne": True}, "hidden": {"$ne": True}}
MAX_GROUPS = 5000


# Domain decoration on studio watermarks (owner request Dec 13: "remove the .com and stuff").
TLD = r"(?:com|net|org|tv|xxx|club|live|info|biz|online|site)"
_SCHEME_RX = re.compile(r"^\s*(?:https?://)?\s*(?:www\s*\.\s*)+", re.I)
_TLD_RX = re.compile(r"(?:\s*\.\s*" + TLD + r")+(?:\s*/.*)?\s*$", re.I)


def clean_studio_name(name):
    """Drop a leading http(s):// or www. and trailing domain suffixes such as .com or .tv."""
    if not isinstance(name, str):
        return ""
    out = _TLD_RX.sub("", _SCHEME_RX.sub("", name.strip())).strip(" .-_/")
    return out or name.strip()


def studio_key(name):
    """Canonical slug. Accepts stored names and URL slugs alike ("StraightUpGuys.com",
    "straightupguys-com", "www-ruscapturedboys-com"), so old links keep working."""
    if not isinstance(name, str):
        return ""
    key = re.sub(r"[^a-z0-9]", "", clean_studio_name(name).lower())
    key = re.sub(r"^(?:www)+(?=[a-z0-9]{2})", "", key)
    stripped = re.sub(TLD + r"$", "", key)
    return stripped if len(stripped) >= 3 else key


def public_match():
    """Public posts that carry a non-empty studio name ($gt "" also skips null and missing)."""
    return {**PUBLIC, "studio_watermark": {"$gt": ""}}


def directory_pipeline(match):
    return [
        {"$match": match},
        {"$sort": {"created_at": -1, "_id": -1}},
        {"$group": {"_id": "$studio_watermark", "n": {"$sum": 1}, "latest": {"$first": "$created_at"},
                    "cover": {"$first": "$_id"}}},
        {"$limit": MAX_GROUPS},
    ]


def merge_groups(rows):
    """Fold per-spelling groups into one studio per slug. The most used spelling names it."""
    out = {}
    for r in rows:
        name = clean_studio_name(r.get("_id"))
        key = studio_key(name)
        if not key or not (name or "").strip():
            continue
        s = out.setdefault(key, {"slug": key, "name": name, "count": 0, "latest": None, "cover_id": None, "_best": -1, "keys": {key}})
        n = int(r.get("n") or 0)
        s["count"] += n
        if n > s["_best"] or (n == s["_best"] and name < s["name"]):
            s["name"], s["_best"] = name.strip(), n
        latest = r.get("latest")
        if latest is not None and (s["latest"] is None or str(latest) > str(s["latest"])):
            s["latest"], s["cover_id"] = latest, r.get("cover")
        elif s["cover_id"] is None:
            s["cover_id"] = r.get("cover")
    for s in out.values():
        s.pop("_best", None)
    return merge_typos(out)


def edit_distance(a, b):
    """Damerau-Levenshtein (adjacent transpositions count as one edit)."""
    la, lb = len(a), len(b)
    d = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        d[i][0] = i
    for j in range(lb + 1):
        d[0][j] = j
    for i in range(1, la + 1):
        for j in range(1, lb + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[la][lb]


def typo_close(a, b):
    """OCR/typo closeness of two studio keys: distance <= 2 when the shorter key has 8+ characters,
    <= 1 when it has 6-7, never below 6. Same first letter and same digits keep unrelated names apart."""
    n = min(len(a), len(b))
    limit = 2 if n >= 8 else 1 if n >= 6 else 0
    if not limit or a[0] != b[0] or abs(len(a) - len(b)) > limit:
        return False
    if re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return False
    return edit_distance(a, b) <= limit


def merge_typos(out):
    """Fold small studios into a close spelling that has strictly more posts. Returns the survivors."""
    canon, buckets = [], {}
    for s in sorted(out.values(), key=lambda x: (-x["count"], x["slug"])):
        target = None
        if len(s["slug"]) >= 6:
            target = next((t for t in buckets.get(s["slug"][0], ()) if t["count"] > s["count"]
                           and typo_close(t["slug"], s["slug"])), None)
        if target is None:
            canon.append(s)
            if len(s["slug"]) >= 6:
                buckets.setdefault(s["slug"][0], []).append(s)
            continue
        target["count"] += s["count"]
        target["keys"] |= s["keys"]
        if s["latest"] is not None and (target["latest"] is None or str(s["latest"]) > str(target["latest"])):
            target["latest"], target["cover_id"] = s["latest"], s["cover_id"]
        elif target["cover_id"] is None:
            target["cover_id"] = s["cover_id"]
    return canon


def find_studio(studios, slug):
    """Studio for a slug, a raw name or a typo spelling that was merged into it."""
    key = studio_key(slug)
    return next((s for s in studios if s["slug"] == key), None) or next((s for s in studios if key in s.get("keys", ())), None)


def storage_key(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def search_and_sort(studios, q=None, sort="popular"):
    if q and q.strip():
        needle, key = q.strip().lower(), studio_key(q)
        studios = [s for s in studios if needle in s["name"].lower() or (key and any(key in k for k in s.get("keys", {s["slug"]})))]
    if sort == "name":
        return sorted(studios, key=lambda s: (s["name"].lower(), s["slug"]))
    if sort == "recent":
        return sorted(studios, key=lambda s: (str(s["latest"] or ""), s["slug"]), reverse=True)
    return sorted(studios, key=lambda s: (-s["count"], s["name"].lower()))


def card(s, cover=None):
    latest = s.get("latest")
    return {"slug": s["slug"], "name": s["name"], "count": s["count"],
            "latest": latest.isoformat() if hasattr(latest, "isoformat") else latest, "cover": cover}


def clamp(limit, skip, top):
    try:
        limit, skip = int(limit), int(skip)
    except (TypeError, ValueError):
        limit, skip = top, 0
    return max(1, min(limit, top)), max(0, skip)


def media_kind(value):
    """'photo(s)'/'image(s)' -> 'image', 'video(s)' -> 'video', anything else -> None (all)."""
    v = value.strip().lower() if isinstance(value, str) else ""
    return "image" if v in ("photo", "photos", "image", "images") else "video" if v in ("video", "videos") else None


_PART = re.compile(r"(?<![\w])(?:part|pt)[ ._-]*(\d{1,4})(?![\w])", re.I)
# Underscores from raw filenames count as separators.
_GENERIC_COLLECTION = {"photo", "image", "video", "clip", "movie", "scene", "untitled", "album", "set"}


def collection_groups(rows):
    """Identify matching series titles and keep photo and video members separately."""
    if __package__:
        from .ai_metadata import archive_title, clean_display_title, strip_studio_prefix
    else:
        from ai_metadata import archive_title, clean_display_title, strip_studio_prefix

    groups = {}
    for row in rows:
        kind = row.get("media_type")
        if kind not in ("image", "video"):
            continue
        original = clean_display_title(row.get("original_filename")).replace("_", " ")
        title = archive_title(row) or clean_display_title(row.get("title"))
        title = strip_studio_prefix(title, row.get("studio_watermark")).replace("_", " ")
        part = _PART.search(original) or _PART.search(title)
        name = _PART.sub("", title)
        name = re.sub(r"\(\s*\)|\[\s*\]", "", name).strip(" ._-:–—")
        key = " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", name).casefold()))
        if len(key) < 3 or key in _GENERIC_COLLECTION or not any(letter.isalpha() for letter in key):
            continue
        sequence = part
        if not sequence and kind == "image":
            sequence = re.search(r"(?:[ ._-]|\()(\d{1,3})\)?$", original)
        natural = re.sub(r"\d+", lambda match: match.group().zfill(12), title.casefold())
        group = groups.setdefault(key, {"id": hashlib.sha256(key.encode()).hexdigest()[:24],
                                        "name": name, "image": [], "video": []})
        group[kind].append((int(sequence.group(1)) if sequence else 0, natural, str(row["_id"]), row["_id"]))

    result = []
    for key, group in sorted(groups.items()):
        if len(group["image"]) + len(group["video"]) < 2:
            continue
        for kind in ("image", "video"):
            group[kind] = [entry[-1] for entry in sorted(group[kind])]
        result.append(group)
    return result


def collection_card(group):
    return {"id": group["id"], "name": group["name"],
            "photos": len(group["image"]), "videos": len(group["video"])}


ITEM_SORTS = {"title": [("title", 1), ("_id", 1)],
              "popular": [("likes_count", -1), ("created_at", -1), ("_id", -1)],
              "oldest": [("created_at", 1), ("_id", 1)]}
RECENT_SORT = [("created_at", -1), ("_id", -1)]


# ---- build-time patch of the generated backend/server.py -------------------------------------

def _once(text, old, new, label):
    if text.count(old) != 1:
        raise RuntimeError(f"studio directory anchor not unique: {label} ({text.count(old)})")
    return text.replace(old, new)


ROUTES = '''
# studios routes begin
async def _studio_scope(request):
    cu = await optional_user(request)
    match = studio_directory.public_match()
    member_privacy.exclude_authors(match, await member_privacy.hidden_authors(db, cu))
    member_privacy.exclude_authors(match, await member_privacy.undiscoverable_authors(db, cu))
    rows = await db.media.aggregate(studio_directory.directory_pipeline(match)).to_list(studio_directory.MAX_GROUPS)
    return cu, match, studio_directory.merge_groups(rows)


@api_router.get("/studios")
async def list_studios(request: Request, q: Optional[str] = None, sort: str = "popular", limit: int = 200, skip: int = 0):
    """Public studio directory: name, slug, public post count and a public cover."""
    cu, match, studios = await _studio_scope(request)
    studios = studio_directory.search_and_sort(studios, q, sort)
    limit, skip = studio_directory.clamp(limit, skip, 500)
    page = studios[skip:skip + limit]
    ids = [s["cover_id"] for s in page if s.get("cover_id") is not None]
    covers = {}
    if ids:
        for m in await db.media.find({**studio_directory.PUBLIC, "_id": {"$in": ids}}).to_list(len(ids)):
            sm = serialize_media(m)
            covers[str(m["_id"])] = {"id": sm.get("id"), "thumb_url": sm.get("thumb_url"), "url": sm.get("url"),
                                     "media_type": sm.get("media_type")}
    return {"total": len(studios), "studios": [studio_directory.card(s, covers.get(str(s.get("cover_id")))) for s in page]}


@api_router.get("/studios/{slug}")
async def get_studio(slug: str, request: Request, sort: str = "recent", limit: int = 60, skip: int = 0, media_type: Optional[str] = None, type: Optional[str] = None,
                     collection: Optional[str] = None, q: Optional[str] = None, browse: bool = False):
    """One studio and its public posts, newest first by default."""
    if not studio_directory.studio_key(slug):
        raise HTTPException(status_code=404, detail="Studio not found")
    cu, match, studios = await _studio_scope(request)
    studio = studio_directory.find_studio(studios, slug)
    if not studio:
        raise HTTPException(status_code=404, detail="Studio not found")
    variants = await db.media.distinct("studio_watermark", match)
    query = {**match, "studio_watermark": {"$in": [v for v in variants if studio_directory.studio_key(v) in studio["keys"]]}}
    kind = studio_directory.media_kind(media_type if media_type is not None else type)
    limit, skip = studio_directory.clamp(limit, skip, 100)
    response = {"studio": studio_directory.card(studio), "total": studio["count"]}
    groups = []
    if collection is not None or browse:
        rows = await db.media.find(query, {"title": 1, "original_filename": 1,
            "media_type": 1, "studio_watermark": 1}).to_list(None)
        groups = studio_directory.collection_groups(rows)
    if collection is not None:
        selected = next((group for group in groups if group["id"] == collection), None)
        if selected is None:
            raise HTTPException(status_code=404, detail="Collection not found")
        kind = kind or ("video" if selected["video"] else "image")
        ids = selected[kind]
        page_ids = ids[skip:skip + limit]
        page = await db.media.find({**query, "_id": {"$in": page_ids}, "media_type": kind}).to_list(limit)
        by_id = {row["_id"]: row for row in page}
        items = [by_id[oid] for oid in page_ids if oid in by_id]
        total = len(ids)
        response["collection"] = studio_directory.collection_card(selected)
    else:
        search = q.strip()[:120] if isinstance(q, str) else ""
        if search:
            term = {"$regex": studio_directory.re.escape(search), "$options": "i"}
            query = {"$and": [query, {"$or": [{"title": term}, {"tags": term}, {"ai_tags": term}]}]}
        if browse:
            response["collections"] = [studio_directory.collection_card(group) for group in groups]
            counts = await db.media.aggregate([{"$match": query},
                {"$group": {"_id": "$media_type", "count": {"$sum": 1}}}]).to_list(None)
            response["media_counts"] = {row["_id"]: row["count"] for row in counts if row["_id"] in ("image", "video")}
        if kind:
            query = {**query, "media_type": kind}
        total = await db.media.count_documents(query) if kind or search else studio["count"]
        cursor = db.media.find(query).sort(studio_directory.ITEM_SORTS.get(sort, studio_directory.RECENT_SORT))
        if sort == "title":
            cursor = cursor.collation({"locale": "en", "strength": 2, "numericOrdering": True})
        items = await cursor.skip(skip).limit(limit).to_list(limit)
    return {**response, "items": await _attach_liked(items, cu), "media_type": kind or "all",
            "filtered_total": total, "has_more": skip + limit < total}



class StudioMergeReq(BaseModel):
    source_studio: Optional[str] = None
    target_studio: Optional[str] = None
    include_locked: bool = False


@api_router.post("/admin/studios/merge")
async def merge_studios(req: StudioMergeReq, admin: dict = Depends(require_admin)):
    """Admin: rename a studio or merge it into another. Rewrites studio_watermark on MongoDB posts only.
    Posts with studio_locked are skipped unless include_locked is true; updated posts become locked."""
    source_key = studio_directory.studio_key(req.source_studio or "")
    target = studio_directory.clean_studio_name(req.target_studio or "").strip()[:60]
    target_slug = studio_directory.studio_key(target)
    if not source_key or not target or not target_slug:
        raise HTTPException(status_code=400, detail="Source and target studio names are required")
    rows = await db.media.aggregate([{"$match": {"studio_watermark": {"$gt": ""}}},
                                     {"$group": {"_id": "$studio_watermark", "n": {"$sum": 1}}}]).to_list(studio_directory.MAX_GROUPS)
    studio = studio_directory.find_studio(studio_directory.merge_groups(rows), req.source_studio)
    variants = [r["_id"] for r in rows if studio and isinstance(r["_id"], str) and studio_directory.studio_key(r["_id"]) in studio["keys"]]
    if not variants:
        raise HTTPException(status_code=404, detail="No posts found for that studio")
    base = {"studio_watermark": {"$in": variants}}
    skipped = 0 if req.include_locked else await db.media.count_documents({**base, "studio_locked": True})
    flt = base if req.include_locked else {**base, "studio_locked": {"$ne": True}}
    res = await db.media.update_many(flt, {"$set": {"studio_watermark": target, "studio_key": studio_directory.storage_key(target), "studio_locked": True}})
    return {"ok": True, "source": studio["slug"], "target": {"name": target, "slug": target_slug},
            "matched": res.matched_count, "modified": res.modified_count, "skipped_locked": skipped}
# studios routes end
'''

PAGES = ("frontend/src/pages/Studios.jsx", "frontend/src/pages/StudioPage.jsx")


def patch_server(server):
    server = _once(server, "import metadata_locks\n", "import metadata_locks\nimport studio_directory\n", "import")
    # Before the feed route, outside the edit_media..MENTION_RX block that test_metadata_locks extracts.
    return _once(server, '\n@api_router.get("/feed")\n', ROUTES + '\n@api_router.get("/feed")\n', "routes")


def patch_app(app):
    app = _once(app, 'import ConceptPage from "@/pages/ConceptPage";\n',
                'import ConceptPage from "@/pages/ConceptPage";\nimport Studios from "@/pages/Studios";\n'
                'import StudioPage from "@/pages/StudioPage";\n', "app imports")
    return _once(app, '<Route path="/concepts" element={<Concepts />} />',
                 '<Route path="/concepts" element={<Concepts />} />\n'
                 '        <Route path="/studios" element={<Studios />} />\n'
                 '        <Route path="/studios/:slug" element={<StudioPage />} />', "app routes")


def install(root, out):
    """Runs after metadata_locks.install (needs its import line) and before perf_routes."""
    shutil.copy(root / "cloudflare" / "studio_directory.py", out / "backend" / "studio_directory.py")
    path = out / "backend" / "server.py"
    path.write_text(patch_server(path.read_text(encoding="utf-8")), encoding="utf-8")
    for rel in PAGES:
        shutil.copyfile(root / rel, out / rel)
    app = out / "frontend" / "src" / "App.js"
    app.write_text(patch_app(app.read_text(encoding="utf-8")), encoding="utf-8")
