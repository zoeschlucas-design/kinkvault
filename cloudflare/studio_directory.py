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


# Grouping v2 (Dec 16 2026): photos and videos of one set often carry different filenames
# ("sliders-(78).jpg" next to "SUG_sliders_720p.mp4"). Keys are normalized before grouping and
# near-identical keys within one studio are folded. Saved state still wins: see studio_collections.view.
GROUPING_V2 = True

_QUALITY = re.compile(r"(?:\d{3,4}p|\d{1,2}k|uhd|fhd|fullhd|hd|sd|hq|lq|web|webrip|webdl|dl|x26[45]|h26[45]|hevc|avc"
                      r"|mp4|wmv|mov|avi|mkv|m4v|flv|mpg|mpeg|jpe?g|png|gif|webp|heic)")
_NOISE = {"video", "videos", "vid", "vids", "clip", "clips", "pics", "pic", "photo", "photos", "picture", "pictures",
          "image", "images", "img", "imgs", "gallery", "galleries", "set", "sets", "full", "scene", "scenes",
          "preview", "previews", "trailer", "trailers", "movie", "movies", "mobile", "final", "export", "render",
          "copy", "download", "version", "edit"}


def _group_id(key):
    return hashlib.sha256(key.encode()).hexdigest()[:24]


def _studio_tokens(studio):
    """Ways a studio name shows up inside filenames: its slug and its initials ("sug")."""
    name = clean_studio_name(studio) if isinstance(studio, str) else ""
    words = [w.casefold() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", name)]
    out = set()
    slug = "".join(words)
    if len(slug) >= 3:
        out.add(slug)
    if len(words) >= 2:
        out.add("".join(w[0] for w in words))
    return out, words


def _is_date(tokens, i):
    """Length of a date that starts at tokens[i] (2023 05 01, 05 01 23, 20230501), else 0."""
    t = tokens[i]
    if t.isdigit() and 6 <= len(t) <= 8:
        return 1
    if t.isdigit() and len(t) == 4 and 1990 <= int(t) <= 2039:
        if i + 2 < len(tokens) and all(x.isdigit() and len(x) <= 2 for x in tokens[i + 1:i + 3]):
            return 3
        return 1
    if i + 2 < len(tokens) and all(x.isdigit() for x in tokens[i:i + 3]) and len(t) <= 2 \
            and len(tokens[i + 1]) <= 2 and len(tokens[i + 2]) in (2, 4) and 1 <= int(t) <= 31 and 1 <= int(tokens[i + 1]) <= 31:
        return 3
    return 0


def normalize_key(key, studio=None):
    """Collection key without quality/format tokens, generic words, studio prefixes, dates and
    trailing counters. Falls back to the original key when too little would be left."""
    tokens = key.split()
    slugs, words = _studio_tokens(studio)
    # Studio name at the start or end, as one token, initials, or split into its words.
    for _ in range(2):
        if tokens and tokens[0] in slugs:
            tokens = tokens[1:]
        elif len(words) >= 2 and tokens[:len(words)] == words:
            tokens = tokens[len(words):]
        if tokens and tokens[-1] in slugs:
            tokens = tokens[:-1]
        elif len(words) >= 2 and len(tokens) > len(words) and tokens[-len(words):] == words:
            tokens = tokens[:-len(words)]
    out, i = [], 0
    while i < len(tokens):
        size = _is_date(tokens, i)
        if size:
            i += size
            continue
        token = tokens[i]
        if not (token in _NOISE or _QUALITY.fullmatch(token)):
            out.append(token)
        i += 1
    while out and out[-1].isdigit():
        out.pop()
    result = " ".join(out)
    if len(result) < 3 or sum(c.isalpha() for c in result) < 3 or result in _GENERIC_COLLECTION:
        return key
    return result


def _singular(word):
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("ches", "shes", "sses", "xes", "zes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def _singular_key(key):
    return " ".join(_singular(w) for w in key.split())


def _digits(key):
    return re.findall(r"\d+", key)


def _one_letter_typo(a, b):
    """One inserted, dropped or swapped letter in a word of 5+ letters ("aftr"/"after",
    "invsion"/"invasion"). Substitutions ("gag"/"dad", "boxer"/"biker") and verb endings
    ("tape"/"taped", "track"/"tracked") do not count."""
    short, long = sorted((a, b), key=len)
    if len(long) < 5 or short[0] != long[0]:
        return False
    if len(long) == len(short):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]
    if len(long) - len(short) != 1 or long.startswith(short) and long[len(short):] in ("d", "s"):
        return False
    return any(long[:i] + long[i + 1:] == short for i in range(len(long)))


def near_close(a, b):
    """Plural/singular, spacing, or one small typo in one word. Digits must match."""
    if a == b:
        return True
    if _digits(a) != _digits(b):
        return False
    sa, sb = _singular_key(a), _singular_key(b)
    if sa == sb or sa.replace(" ", "") == sb.replace(" ", ""):
        return True
    wa, wb = sa.split(), sb.split()
    if len(wa) != len(wb) or len(sa.replace(" ", "")) < 6:
        return False
    diff = [(x, y) for x, y in zip(wa, wb) if x != y]
    return len(diff) == 1 and _one_letter_typo(*diff[0])


def merge_near_keys(sizes, kinds=None):
    """{key: size} -> {key: canonical key}. Smaller keys fold into a near-identical larger one. A key
    whose words lead exactly one other key (and vice versa) folds too, but only when one side is
    photos and the other videos ("hazed jock" pics + "hazed jock assault" video) or the shorter key
    has 4+ words (a truncated filename); "clear tape" and "clear tape gag" videos stay apart."""
    kinds = kinds or {}
    order = sorted(sizes, key=lambda k: (-sizes[k], k))
    target, canon, by_singular, by_compact, buckets = {}, [], {}, {}, {}
    for key in order:
        compact = key.replace(" ", "")
        hit = by_singular.get((_singular_key(key), tuple(_digits(key)))) or by_compact.get(compact) \
            or by_compact.get(_singular_key(key).replace(" ", ""))
        if hit is None and len(compact) >= 6:
            hit = next((c for c in buckets.get(compact[0], ()) if abs(len(c.replace(" ", "")) - len(compact)) <= 2
                        and near_close(c, key)), None)
        if hit is not None:
            target[key] = hit
            continue
        target[key] = key
        canon.append(key)
        by_singular.setdefault((_singular_key(key), tuple(_digits(key))), key)
        by_compact.setdefault(compact, key)
        by_compact.setdefault(_singular_key(key).replace(" ", ""), key)
        if len(compact) >= 6:
            buckets.setdefault(compact[0], []).append(key)
    # Leading-word prefixes: "sliders" and "sliders locker room" when neither is ambiguous.
    extensions, prefixes = {}, {}
    words = {key: tuple(_singular_key(key).split()) for key in canon}
    lookup = {}
    for key in canon:
        lookup.setdefault(words[key], key)
    for key in canon:
        w = words[key]
        for n in range(1, len(w)):
            short = lookup.get(w[:n])
            if short and short != key and len("".join(w[:n])) >= 5 and _digits(short) == _digits(" ".join(w[:n])):
                extensions.setdefault(short, set()).add(key)
                prefixes.setdefault(key, set()).add(short)
    for short, longs in extensions.items():
        if len(longs) != 1:
            continue
        long, = longs
        if prefixes.get(long) != {short} or extensions.get(long) or prefixes.get(short):
            continue
        if _digits(short) != _digits(long):
            continue
        ks, kl = kinds.get(short, set()), kinds.get(long, set())
        cross = len(ks) == 1 and len(kl) == 1 and ks != kl
        if not cross and len(short.split()) < 4:
            continue
        small, big = sorted((short, long), key=lambda k: (sizes[k], k == short))
        for key, value in target.items():
            if value == small:
                target[key] = big
    return target


def collection_groups(rows, *, filenames_only=False, v2=None):
    """Identify matching series titles and keep photo and video members separately.
    Every group lists its "parts": the v1 (title-only) group ids it absorbed, with their members,
    so saved state recorded against v1 ids keeps applying."""
    if __package__:
        from .ai_metadata import archive_filename, archive_title, clean_display_title, strip_studio_prefix
    else:
        from ai_metadata import archive_filename, archive_title, clean_display_title, strip_studio_prefix
    if v2 is None:
        v2 = GROUPING_V2

    legacy = {}
    for row in rows:
        kind = row.get("media_type")
        if kind not in ("image", "video"):
            continue
        original = clean_display_title(row.get("original_filename")).replace("_", " ")
        if filenames_only:
            source = archive_filename(row)
            if not source:
                continue
            title = archive_title({**row, "original_filename": source})
            if not title:
                continue
        else:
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
        entry = legacy.setdefault(key, {"name": name, "rows": [], "studios": {}})
        entry["rows"].append((kind, (int(sequence.group(1)) if sequence else 0, natural, str(row["_id"]), row["_id"])))
        studio = row.get("studio_watermark")
        entry["studios"][studio] = entry["studios"].get(studio, 0) + 1

    if v2:
        normal = {key: normalize_key(key, max(entry["studios"], key=lambda s: (entry["studios"][s], str(s))))
                  for key, entry in legacy.items()}
        sizes, kinds = {}, {}
        for key, value in normal.items():
            sizes[value] = sizes.get(value, 0) + len(legacy[key]["rows"])
            kinds.setdefault(value, set()).update(kind for kind, _ in legacy[key]["rows"])
        folded = merge_near_keys(sizes, kinds)
        canonical = {key: folded[value] for key, value in normal.items()}
    else:
        canonical = {key: key for key in legacy}

    merged = {}
    for key in sorted(legacy):
        merged.setdefault(canonical[key], []).append(key)
    result = []
    for ckey, keys in sorted(merged.items()):
        total = sum(len(legacy[key]["rows"]) for key in keys)
        if total < 2:
            continue
        keys.sort(key=lambda key: (-len(legacy[key]["rows"]), key != ckey, key))
        group = {"id": _group_id(keys[0]), "name": legacy[keys[0]]["name"], "image": [], "video": [],
                 "parts": {_group_id(key): [] for key in keys}, "keys": keys}
        for key in keys:
            for kind, entry in legacy[key]["rows"]:
                group[kind].append(entry)
                group["parts"][_group_id(key)].append(entry[2])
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



async def _studio_collection_scope(slug, request):
    cu, visibility, studios = await _studio_scope(request)
    studio = studio_directory.find_studio(studios, slug)
    if not studio:
        raise HTTPException(status_code=404, detail="Studio not found")
    variants = await db.media.distinct("studio_watermark", visibility)
    query = {**visibility, "studio_watermark": {"$in": [
        value for value in variants if studio_directory.studio_key(value) in studio["keys"]]}}
    return cu, visibility, studio, query


def _studio_search(query, q):
    search = q.strip()[:120] if isinstance(q, str) else ""
    if not search:
        return query
    term = {"$regex": studio_directory.re.escape(search), "$options": "i"}
    return {"$and": [query, {"$or": [{"title": term}, {"tags": term}, {"ai_tags": term},
                                    {"original_filename": term}]}]}


async def _studio_collection_detail(slug, collection, request, sort, limit, skip, media_type, q):
    requested = studio_directory.studio_key(slug)
    state = await studio_collections.load(db, requested)
    if redirect := state.get("redirects", {}).get(collection):
        await _studio_collection_scope(redirect["studio"], request)
        return {"redirect": redirect}
    cu, visibility, studio, query = await _studio_collection_scope(slug, request)
    if requested != studio["slug"]:
        state = await studio_collections.load(db, studio["slug"])
        if redirect := state.get("redirects", {}).get(collection):
            await _studio_collection_scope(redirect["studio"], request)
            return {"redirect": redirect}
    groups, by_id = await studio_collections.read_view(db, state, query, visibility)
    group = groups.get(collection) or studio_collections.legacy_group(state, by_id, query, collection)
    if group is None:
        raise HTTPException(status_code=404, detail="Collection not found")
    card = studio_collections.card(collection, group, by_id, media_url)
    if not card["total"] and (group["members"] or group.get("automatic")) and (cu or {}).get("role") != "admin":
        raise HTTPException(status_code=404, detail="Collection not found")
    kind = studio_directory.media_kind(media_type) or ("video" if card["videos"] else "image")
    ids = [ObjectId(oid) for oid in studio_collections.sorted_members(group, by_id)
           if by_id[oid].get("media_type") == kind]
    selection = _studio_search({**visibility, "_id": {"$in": ids}, "media_type": kind}, q)
    limit, skip = studio_directory.clamp(limit, skip, 100)
    if sort == "sequence":
        if q and q.strip():
            matching = await db.media.find(selection, {"_id": 1}).to_list(None)
            accepted = {row["_id"] for row in matching}
            ids = [oid for oid in ids if oid in accepted]
        total = len(ids)
        page_ids = ids[skip:skip + limit]
        page = await db.media.find({**visibility, "_id": {"$in": page_ids}, "media_type": kind}).to_list(limit)
        found = {row["_id"]: row for row in page}
        items = [found[oid] for oid in page_ids if oid in found]
    else:
        total = await db.media.count_documents(selection)
        cursor = db.media.find(selection).sort(studio_directory.ITEM_SORTS.get(sort, studio_directory.RECENT_SORT))
        if sort == "title":
            cursor = cursor.collation({"locale": "en", "strength": 2, "numericOrdering": True})
        items = await cursor.skip(skip).limit(limit).to_list(limit)
    result = {"studio": studio_directory.card(studio), "collection": card, "items": await _attach_liked(items, cu),
              "media_type": kind, "total": card["total"], "filtered_total": total, "has_more": skip + limit < total}
    if (cu or {}).get("role") == "admin":
        result.update(revision=state["revision"], collections=[
            studio_collections.card(key, entry, by_id, media_url) for key, entry in groups.items()])
    return result


@api_router.get("/studios/{slug}/collections/{collection}")
async def get_studio_collection(slug: str, collection: str, request: Request, sort: str = "sequence",
                               limit: int = 60, skip: int = 0, media_type: Optional[str] = None, q: Optional[str] = None,
                               response: StarletteResponse = None):
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
    return await _studio_collection_detail(slug, collection, request, sort, limit, skip, media_type, q)


@api_router.get("/studios/{slug}")
async def get_studio(slug: str, request: Request, sort: str = "recent", limit: int = 60, skip: int = 0,
                     media_type: Optional[str] = None, type: Optional[str] = None, collection: Optional[str] = None,
                     q: Optional[str] = None, browse: bool = False, response: StarletteResponse = None):
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
    if collection is not None:
        return await _studio_collection_detail(slug, collection, request, "sequence", limit, skip, media_type or type, q)
    cu, visibility, studio, query = await _studio_collection_scope(slug, request)
    kind = studio_directory.media_kind(media_type if media_type is not None else type)
    limit, skip = studio_directory.clamp(limit, skip, 100)
    result = {"studio": studio_directory.card(studio), "total": studio["count"]}
    if browse:
        state = await studio_collections.load(db, studio["slug"])
        groups, by_id = await studio_collections.read_view(db, state, query, visibility)
        cards = [studio_collections.card(key, group, by_id, media_url) for key, group in groups.items()]
        admin = (cu or {}).get("role") == "admin"
        result.update(collections=[card for card in cards if card["total"] or admin],
                      media_counts={media_kind: sum(row.get("media_type") == media_kind
                                    and row.get("studio_watermark") in query["studio_watermark"]["$in"]
                                    for row in by_id.values()) for media_kind in ("image", "video")})
        if admin:
            result["revision"] = state["revision"]
    selection = _studio_search(query, q)
    if kind:
        selection = {**selection, "media_type": kind}
    total = await db.media.count_documents(selection) if kind or q else studio["count"]
    cursor = db.media.find(selection).sort(studio_directory.ITEM_SORTS.get(sort, studio_directory.RECENT_SORT))
    if sort == "title":
        cursor = cursor.collation({"locale": "en", "strength": 2, "numericOrdering": True})
    items = await cursor.skip(skip).limit(limit).to_list(limit)
    return {**result, "items": await _attach_liked(items, cu), "media_type": kind or "all",
            "filtered_total": total, "has_more": skip + limit < total}


@api_router.post("/admin/studios/{slug}/collections")
async def edit_studio_collections(slug: str, request: Request, admin: dict = Depends(require_admin)):
    _, visibility, studio, query = await _studio_collection_scope(slug, request)
    data = await request.json()
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="Expected a collection action")
    state = await studio_collections.load(db, studio["slug"])
    try:
        if type(data.get("revision")) is not int or data["revision"] != state["revision"]:
            raise studio_collections.CollectionError("Collections changed. Refresh and try again.", 409)
        groups, by_id = await studio_collections.read_view(db, state, query, visibility)
        for key in (data.get("id"), data.get("source")):
            if isinstance(key, str) and key not in groups:
                legacy = studio_collections.legacy_group(state, by_id, query, key)
                if legacy:
                    groups[key] = legacy
        if data.get("action") == "selection":
            selected = data.get("id")
            if selected:
                if selected not in groups:
                    raise studio_collections.CollectionError("Collection not found", 404)
                selection = {**visibility, "_id": {"$in": [ObjectId(oid) for oid in groups[selected]["members"]
                                                          if oid in by_id]}}
            else:
                selection = query
            kind = studio_directory.media_kind(data.get("kind"))
            if kind:
                selection = {**selection, "media_type": kind}
            rows = await db.media.find(_studio_search(selection, data.get("q")), {"_id": 1}).limit(
                studio_collections.MAX_BATCH + 1).to_list(None)
            if len(rows) > studio_collections.MAX_BATCH:
                raise studio_collections.CollectionError("Too many results to select at once. Narrow the filter or select pages.")
            return {"media": [str(row["_id"]) for row in rows]}
        if data.get("action") == "suggestions":
            ids = studio_collections.selected_ids(data.get("media"), by_id)[:100]
            reference = list(dict.fromkeys([*ids, *(oid for group in groups.values()
                                                       for oid in group["members"][:40])]))[:2500]
            samples = await db.media.find({**visibility, "_id": {"$in": [ObjectId(oid) for oid in reference]}},
                {"ai_title": 1, "ai_tags": 1}).to_list(None)
            evidence = await db.ksi_content.find({"media_id": {"$in": reference}},
                {"media_id": 1, "concept_dna": 1}).to_list(None)
            return studio_collections.suggestions(groups, {str(row["_id"]): row for row in samples}, ids,
                {row["media_id"]: row for row in evidence}, state["assignment_locks"])
        if data.get("action") == "move_studio":
            target_name = data.get("target_studio")
            if not isinstance(target_name, str) or not target_name.strip():
                raise studio_collections.CollectionError("Enter a destination studio.")
            _, target_visibility, target_studio, target_query = await _studio_collection_scope(target_name, request)
            if target_studio["slug"] == studio["slug"]:
                raise studio_collections.CollectionError("Choose a different studio.")
            target = await studio_collections.load(db, target_studio["slug"])
            target_groups, _ = await studio_collections.read_view(db, target, target_query, target_visibility)
            key = studio_collections.move_collection(state, target, groups, target_groups, data.get("id"))
            async def store_move(session):
                await studio_collections.save(db, state, session)
                await studio_collections.save(db, target, session)
            async with await db.client.start_session() as session:
                await session.with_transaction(store_move)
            return {"id": key, "studio": target["slug"]}
        key = studio_collections.apply(state, groups, by_id, data)
        revision = await studio_collections.save(db, state)
        return {"id": key, "revision": revision}
    except studio_collections.CollectionError as error:
        raise HTTPException(status_code=error.status, detail=str(error)) from error
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=400, detail="Invalid collection action") from error
    except PyMongoError as error:
        logger.warning("Studio collection write failed (%s)", type(error).__name__)
        raise HTTPException(status_code=503, detail="Could not save collections. Refresh and try again.") from error


@app.on_event("startup")
async def studio_collection_indexes():
    if os.environ.get("KV_PROCESSOR_ROLE", "web") != "web":
        return
    async def ensure():
        try:
            await db.media.create_index("studio_watermark")
        except PyMongoError:
            logger.warning("Could not initialize the studio media index")
    asyncio.create_task(ensure())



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
    fields = {"studio_watermark": target, "studio_key": studio_directory.storage_key(target), "studio_locked": True}
    registry = await studio_collections.load(db, studio["slug"])
    if registry["revision"] and studio["slug"] != target_slug and skipped == 0:
        destination = await studio_collections.load(db, target_slug)
        studio_collections.merge_registries(registry, destination)
        async def store_rename(session):
            await studio_collections.save(db, registry, session)
            await studio_collections.save(db, destination, session)
            return await db.media.update_many(flt, {"$set": fields}, session=session)
        try:
            async with await db.client.start_session() as session:
                res = await session.with_transaction(store_rename)
        except studio_collections.CollectionError as error:
            raise HTTPException(status_code=error.status, detail=str(error)) from error
    else:
        res = await db.media.update_many(flt, {"$set": fields})
    return {"ok": True, "source": studio["slug"], "target": {"name": target, "slug": target_slug},
            "matched": res.matched_count, "modified": res.modified_count, "skipped_locked": skipped}

@api_router.get("/admin/studios/grouping-export")
async def studio_grouping_export(admin: dict = Depends(require_admin), response: StarletteResponse = None):
    """Admin, read-only: the fields collection grouping reads, for offline review of grouping rules."""
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
    rows = await db.media.find(studio_directory.public_match(), studio_collections.PROJECTION).to_list(None)
    states = await db.studio_collections.find({}).to_list(None)
    keep = ("_id", "collections", "suppressed", "assignment_locks", "order")
    return {"rows": [{"id": str(r["_id"]), "title": r.get("title"), "original_filename": r.get("original_filename"),
                      "studio_watermark": r.get("studio_watermark"), "media_type": r.get("media_type"),
                      "thumb_url": media_url(r["thumb_path"]) if r.get("thumb_path") else None} for r in rows],
            "states": [{k: v for k, v in state.items() if k in keep} for state in states]}
# studios routes end
'''

PAGES = ("frontend/src/pages/Studios.jsx", "frontend/src/pages/StudioPage.jsx",
         "frontend/src/pages/StudioCollectionControls.jsx")


def patch_server(server):
    server = _once(server, "import metadata_locks\n", "import metadata_locks\nimport studio_directory\nimport studio_collections\n", "import")
    # Before the feed route, outside the edit_media..MENTION_RX block that test_metadata_locks extracts.
    return _once(server, '\n@api_router.get("/feed")\n', ROUTES + '\n@api_router.get("/feed")\n', "routes")


def patch_app(app):
    app = _once(app, 'import ConceptPage from "@/pages/ConceptPage";\n',
                'import ConceptPage from "@/pages/ConceptPage";\nimport Studios from "@/pages/Studios";\n'
                'import StudioPage from "@/pages/StudioPage";\n', "app imports")
    return _once(app, '<Route path="/concepts" element={<Concepts />} />',
                 '<Route path="/concepts" element={<Concepts />} />\n'
                 '        <Route path="/studios" element={<Studios />} />\n'
                 '        <Route path="/studios/:slug" element={<StudioPage />} />\n'
                 '        <Route path="/studios/:slug/collections/:collectionId" element={<StudioPage />} />', "app routes")


def install(root, out):
    """Runs after metadata_locks.install (needs its import line) and before perf_routes."""
    shutil.copy(root / "cloudflare" / "studio_directory.py", out / "backend" / "studio_directory.py")
    shutil.copy(root / "cloudflare" / "studio_collections.py", out / "backend" / "studio_collections.py")
    path = out / "backend" / "server.py"
    path.write_text(patch_server(path.read_text(encoding="utf-8")), encoding="utf-8")
    for rel in PAGES:
        shutil.copyfile(root / rel, out / rel)
    app = out / "frontend" / "src" / "App.js"
    app.write_text(patch_app(app.read_text(encoding="utf-8")), encoding="utf-8")
