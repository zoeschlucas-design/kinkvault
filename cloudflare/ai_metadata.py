"""Translate validated vision output into a safe, grounded media update.

The vision model is asked to describe only what is visible, but small models
still pad tag lists with library vocabulary (for example category names such as
"Cruising & Gloryhole" split into tags). Every tag that names an act, dynamic,
role or setting that cannot be inferred from appearance must therefore be backed
by the model's own scene caption. Titles must agree with the caption too.
"""

import re

# Terms that describe acts, dynamics, roles or settings. A tag or title word from
# this set is kept only when the caption (the model's description of the visible
# scene) also mentions it. Plain visual tags (shirtless, tattoo, jeans) pass.
NEEDS_EVIDENCE = {
    "bareback", "breeding", "breed", "oral", "blowjob", "deepthroat", "rimming", "fisting",
    "double penetration", "gangbang", "orgy", "threesome", "group sex", "group", "couple",
    "spanking", "flogging", "impact play", "wax play", "edging", "cbt", "ballbusting",
    "tease and denial", "watersports", "piss", "pup play", "puppy play", "bootlicking",
    "boot worship", "foot worship", "muscle worship", "worship", "musk", "cumshot", "facial",
    "creampie", "jerk off", "mutual masturbation", "frottage", "domination", "dom",
    "submission", "sub", "humiliation", "degradation", "verbal", "spit", "choking", "electro",
    "sounding", "milking", "sph", "top", "bottom", "vers", "master", "handler", "alpha",
    "pig", "gear pig", "slave", "public", "cruising", "gloryhole", "glory hole", "backroom",
    "sex club", "bathhouse", "dungeon", "playroom", "sling", "jail cell", "hotel", "office",
    "locker room", "sauna", "steam room", "shower", "gym", "pool", "beach", "woods",
    "garage", "warehouse", "bedroom", "harness", "leather harness", "chest harness",
    "bulldog harness", "bondage", "rope bondage", "shibari", "suspension", "chastity",
    "chastity cage", "gag", "ball gag", "blindfold", "hood", "leather hood", "gimp mask",
    "gimp suit", "muzzle", "gas mask", "collar", "leash", "cuffs", "chains", "cockring",
    "jockstrap", "singlet", "uniform", "cop uniform", "military", "poppers", "cigar",
    "latex", "rubber", "neoprene", "wetsuit", "hung", "big dick", "uncut", "cut",
    "butt", "bare butt", "buttocks", "bare buttocks", "ass", "bare ass", "penis", "bare penis",
    "genitals", "exposed genitals", "nude", "naked", "balls", "over the knee", "over knee", "otk",
}

_STOP = {"a", "an", "the", "and", "or", "of", "in", "on", "with", "at", "to", "his",
         "her", "their", "is", "are", "man", "men", "guy", "male", "photo", "image"}


_ALIASES = {"buttock": "butt", "buttocks": "butt", "ass": "butt", "briefs": "underwear", "brief": "underwear",
            "underpants": "underwear", "boxers": "underwear", "tidy": "underwear"}


def _stem(word):
    # Whole-word normalization. A shared prefix is not evidence: "bare" is not "bareback".
    word = _ALIASES.get(word, word)
    if not word.endswith("ss"):
        for suffix in ("ing", "es", "ed", "s"):
            if word.endswith(suffix) and len(word) - len(suffix) >= 4:
                word = word[: -len(suffix)]
                break
    return _ALIASES.get(word, word)


def _stems(text):
    words = re.findall(r"[a-z]+", (text or "").lower())
    return {_stem(w) for w in words if w not in _STOP}


def _supported(term, evidence):
    words = [w for w in re.findall(r"[a-z]+", term.lower()) if w not in _STOP]
    return bool(words) and all(_stem(w) in evidence for w in words)


def _needs_evidence(term):
    term = term.lower().strip()
    return term in NEEDS_EVIDENCE or any(w in NEEDS_EVIDENCE for w in re.findall(r"[a-z]+", term))


def _caption_title(caption):
    first = re.split(r"[.;:!?,]", caption, maxsplit=1)[0]
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z'-]*", first) if w.lower() not in {"a", "an", "the"}][:6]
    while words and words[-1].lower() in _STOP:
        words.pop()
    return " ".join(w.capitalize() for w in words)


def ground_result(result):
    """Drop tags, title and category the caption does not support."""
    caption = result.get("caption") if isinstance(result.get("caption"), str) else ""
    # Evidence is what the model itself listed as visible, plus its caption.
    evidence_text = " ".join(x for x in (caption, result.get("visible"), result.get("evidence")) if isinstance(x, str) and x)
    evidence = _stems(evidence_text)
    grounded = dict(result)
    tags = result.get("tags") if isinstance(result.get("tags"), list) else []
    grounded["tags"] = [t for t in tags if isinstance(t, str) and t.strip()
                        and (not _needs_evidence(t) or not evidence or _supported(t, evidence))]
    if not evidence:
        grounded["tags"] = [t for t in grounded["tags"] if not _needs_evidence(t)]
    title = result.get("title") if isinstance(result.get("title"), str) else ""
    visual = _stems(" ".join([evidence_text, *grounded["tags"]]))
    if title.strip():
        words = title.split()
        kept = [w for w in words if not re.findall(r"[a-z]+", w.lower())
                or all(x in _STOP or _stem(x) in visual
                       for x in re.findall(r"[a-z]+", w.lower()))]
        if len(kept) != len(words):
            meaningful = [w for w in kept if w.lower() not in _STOP]
            grounded["title"] = " ".join(kept) if len(meaningful) >= 2 else _caption_title(caption)
    category = result.get("category")
    if isinstance(category, str) and category.strip():
        parts = [p for p in re.split(r"\s*[&,/]\s*|\s+and\s+", category) if p.strip()]
        # Facets naming acts, dynamics or settings must be visible ("Muscle & Worship"
        # needs worship); otherwise at least one facet must be visible.
        strict = [p for p in parts if _needs_evidence(p)]
        loose = [p for p in parts if not _needs_evidence(p)]
        if not (all(_supported(p, visual) for p in strict)
                and (not loose or any(_supported(p, visual) for p in loose))):
            grounded["category"] = None
    return grounded


def watermark_studio(result):
    raw = result.get("watermark")
    if not isinstance(raw, str):
        return None
    raw = raw.strip()
    # Accept a studio URL only when the entire reading is a recognizable domain.
    domain = re.fullmatch(r"(?:https?://)?(?:www\.)?([A-Za-z0-9][A-Za-z0-9-]{0,59})\.(?:com|net|org|tv|xxx|club|live|info|biz|online|site)/?",
                          raw, flags=re.I)
    if domain:
        raw = domain.group(1)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .&'_-]{1,59}", raw):
        return None
    if raw.lower() in {"none", "unknown", "unclear", "null", "watermark", "no watermark"}:
        return None
    key = re.sub(r"[^a-z0-9]", "", raw.lower())
    key = re.sub(r"(?:com|net|org)$", "", key) if "." in raw else key
    aliases = {"fratx": "FratX", "fratlx": "FratX", "fratix": "FratX",
               "straightmenin trouble".replace(" ", ""): "Straight Men In Trouble",
               "wwwstraightmenintrouble": "Straight Men In Trouble"}
    return aliases.get(key, re.sub(r"[ _-]+", " ", raw).strip())


def merge_watermarks(readings):
    """Keep consistent readings of a visible mark, including equivalent domains."""
    names = [name for raw in readings if (name := watermark_studio({"watermark": raw}))]
    keys = {re.sub(r"[^a-z0-9]", "", name.casefold()) for name in names}
    if len(keys) != 1:
        return None
    return max(names, key=lambda name: (name.count(" "), any(c.islower() for c in name)))


def clean_display_title(title):
    if not isinstance(title, str):
        return ""
    return re.sub(r"(?:\.(?:mp4|mov|mkv|avi|webm|wmv|m4v|mpeg|mpg|3gp|flv|ts|mts|m2ts|jpg|jpeg|png|webp|gif|heic|heif|avif|bmp|tiff?|jxl|jfif|svg|apng))+$", "", title.strip(), flags=re.I).rstrip()


def normalize_filename_title(title):
    title = clean_display_title(title)
    title = re.sub(r"[_]+", " ", title)
    title = re.sub(r"\b(?:1080p|720p|2160p|480p|fullhd|x264|x265|hevc)\b", "", title, flags=re.I)
    title = re.sub(r"\s+\d{6,}(?=\s|$)", "", title)
    title = re.sub(r"\s+(?:final|export|render)$", "", title, flags=re.I)
    title = re.sub(r"\bpt\s*(\d+)\b", r"Part \1", title, flags=re.I)
    title = " ".join(title.split()).strip(" -")
    return title.title() if title.islower() or title.isupper() else title


# ---- filename-aware titles (Dec 13 2026) -------------------------------------------------------
_ABBREV = {"cntryclub": "country club", "cntry": "country", "bldg": "building", "apt": "apartment",
           "univ": "university", "coll": "college", "wrstlg": "wrestling", "wrestlng": "wrestling",
           "lckrm": "locker room"}
_HINT_NOISE = {"mobile", "hd", "fullhd", "final", "export", "render", "x264", "x265", "hevc", "mp4", "sd",
               "web", "copy", "pt", "part", "xxx", "1080p", "720p", "480p", "2160p", "4k"}
_HINT_GENERIC = {"video", "videos", "clip", "scene", "movie", "img", "vid", "untitled", "mobile", "photo",
                 "image", "pic", "download", "file", "media", "imported"}
_FILENAME_PART = re.compile(r"(?<![A-Za-z0-9])(?:part|pt)[\s._-]*(\d{1,4})(?![A-Za-z0-9])", re.I)
_HINT_SKIP = re.compile(r"(?:\d+p|\d+k|pt\d*|part\d+|p\d+|vol\d+|ep\d+|\d{5,})", re.I)


_PICKER_TEMP = re.compile(r"^rn[\s_.-]+image[\s_.-]+picker[\s_.-]+lib[\s_.-]+temp(?:[\s_.-]|$)", re.I)


def is_picker_temp_title(title):
    return isinstance(title, str) and bool(_PICKER_TEMP.match(title.strip().replace(chr(92), "/").rsplit("/", 1)[-1]))


_ORIGINAL_PLACEHOLDER = re.compile(
    r"(?:(?:img|dscn?|pxl|vid)[\s_.-]+)?(?:[0-9]+[\s_.-]+)?original(?:[\s_.-]+[0-9]+)?",
    re.I,
)


def is_placeholder_filename_title(title):
    if is_picker_temp_title(title):
        return True
    if not isinstance(title, str):
        return False
    basename = title.strip().replace(chr(92), "/").rsplit("/", 1)[-1]
    return bool(_ORIGINAL_PLACEHOLDER.fullmatch(clean_display_title(basename)))


def upload_display_title(title, media_type):
    if is_placeholder_filename_title(title):
        return "Video" if media_type == "video" else "Photo"
    return title.strip()


def _hint_from_name(name):
    if not isinstance(name, str) or is_placeholder_filename_title(name):
        return None
    base = clean_display_title(name.strip().rsplit("/", 1)[-1])
    base = re.sub(r"[\s_-]*\(\d{1,5}\)\s*$", "", base)
    part = _FILENAME_PART.search(base)
    suffix = f" (Part {int(part.group(1))})" if part else ""
    if part:
        base = re.sub(r"\(\s*\)", "", _FILENAME_PART.sub("", base))
    tokens = [t for t in re.split(r"[\s_.\-]+", base) if t]
    # Site/series prefix such as "wkv_120_": 3-5 letters followed by a short number.
    if len(tokens) >= 3 and re.fullmatch(r"[A-Za-z]{3,5}", tokens[0]) and re.fullmatch(r"\d{1,4}", tokens[1]) \
            and any(re.search(r"[A-Za-z]{3}", t) for t in tokens[2:]):
        tokens = tokens[2:]
    words = []
    for token in tokens:
        low = token.lower()
        if low in _HINT_NOISE or _HINT_SKIP.fullmatch(low):
            continue
        if low in _ABBREV:
            words.extend(_ABBREV[low].split())
        elif low.isdigit():
            words.append(low)
        elif low.isalpha():
            words.append(low)
        # mixed letter/digit codes (scene1, a1b2) are dropped for precision
    while words and words[-1].isdigit():
        words.pop()
    if not words or sum(len(w) for w in words if w.isalpha()) < 3 or all(w in _HINT_GENERIC for w in words):
        return None
    # An unexpanded abbreviation (letters with no vowel) would read as garbage: leave the title to the AI.
    if any(len(w) >= 3 and w.isalpha() and not re.search(r"[aeiouy]", w) for w in words):
        return None
    return " ".join(w.capitalize() for w in words)[:80 - len(suffix)].rstrip() + suffix


def extract_title_hint_from_filename(*names):
    """Readable title from a raw filename, e.g. wkv_120_cntryclub_120913_pt1 -> "Country Club".
    Preserves part numbers, strips series prefixes, dates and trailing indexes, and expands known
    abbreviations. Returns None when nothing reliable is left."""
    for name in names:
        hint = _hint_from_name(name)
        if hint:
            return hint
    return None


def is_raw_filename_title(title):
    """True for a title that is still a coded filename (no spaces, underscores, an extension, a
    trailing (309) index or a 6-8 digit date) and so is safe to replace automatically."""
    t = title.strip() if isinstance(title, str) else ""
    if is_placeholder_filename_title(t) or clean_display_title(t) != t:
        return True
    if len(t) < 5 or re.search(r"\s", t):
        return False
    return bool("_" in t or re.search(r"\(\d+\)$", t)
                or re.search(r"(?:^|[-.])\d{6,8}(?:$|[-.])", t))


def strip_studio_prefix(title, studio):
    if isinstance(title, str) and isinstance(studio, str) and title.casefold().startswith(studio.casefold() + ":"):
        return title.split(":", 1)[1].strip() or title
    return title


def detect_studio_updates(doc, studio):
    """Write a detected studio and its tag, and title only from a known filename."""
    values = {"studio_detection_status": "complete" if studio else "not_found"}
    update = {"$set": values}
    if studio:
        tag = studio.lower()
        values.update(studio_watermark=studio, studio_key=re.sub(r"[^a-z0-9]", "", tag))
        update["$addToSet"] = {"tags": tag}
        if tag not in (doc.get("tags") or []):
            update["$addToSet"]["ai_added_tags"] = tag
    if doc.get("title_locked") is not True:
        raw = doc.get("title") if is_raw_filename_title(doc.get("title")) else None
        cleaned = extract_title_hint_from_filename(doc.get("original_filename"), raw)
        without_prefix = strip_studio_prefix(doc.get("title"), studio)
        if cleaned or without_prefix != doc.get("title"):
            values["title"] = (cleaned or without_prefix)[:120]
            if raw and not doc.get("original_filename"):
                values["original_filename"] = raw[:255]
    return update


def archive_description(doc):
    description = str(doc.get("description") or "").replace("\\n", "\n")
    return re.sub(r"(?im)^\s*Visible studio watermark:[^\n]*", "", description).strip()


def archive_filename(doc):
    """Use recorded filenames, with a fallback for recognizable legacy filenames."""
    title = doc.get("title")
    return doc.get("original_filename") or (title if is_raw_filename_title(title) else "")


def archive_title(doc, ai_title=None, studio=None):
    source = archive_filename(doc)
    basename = clean_display_title(source.replace(chr(92), "/").rsplit("/", 1)[-1])
    basename = strip_studio_prefix(strip_studio_prefix(basename, doc.get("studio_watermark")), studio)
    part = _FILENAME_PART.search(basename)
    suffix = f" (Part {int(part.group(1))})" if part else ""

    without_part = re.sub(r"\(\s*\)", "", _FILENAME_PART.sub("", basename)).strip(" -")
    hint = extract_title_hint_from_filename(without_part)
    # A lone token next to an identifier is usually a source prefix, not a title.
    if hint and len(hint.split()) == 1 and re.search(r"\d", without_part):
        hint = None
    if hint and re.search(r"[bcdfghjklmnpqrstvwxyz]{5,}|[a-f0-9]{12,}", hint, re.I):
        hint = None

    existing = doc.get("title") if not source else None
    candidates = (hint, existing, ai_title)
    for candidate in candidates:
        candidate = strip_studio_prefix(strip_studio_prefix(candidate, doc.get("studio_watermark")), studio)
        title = clean_display_title(candidate)
        if source or candidate == ai_title:
            title = re.sub(r"\(\s*\)", "", _FILENAME_PART.sub("", title)).strip(" -")
        if title and re.search(r"[^\W\d_]", title) and title.lower() not in _HINT_GENERIC:
            return title[:120 - len(suffix)].rstrip() + suffix
    return None


def metadata_update(result, replace_title, previous=None, *, refresh_metadata=False, archive=False):
    result = ground_result(result)
    previous = previous or {}
    model_title = result.get("title")
    raw_title = previous.get("title_locked") is not True and is_raw_filename_title(previous.get("title"))
    filename_hint = extract_title_hint_from_filename(previous.get("original_filename"))
    hint = (filename_hint or extract_title_hint_from_filename(previous.get("title"))) if raw_title else None
    if raw_title:
        replace_title = True
    if hint:
        result = {**result, "title": hint}
    tags = result.get("tags")
    tags = list(dict.fromkeys(tag.strip().lower()[:100] for tag in tags
                              if isinstance(tag, str) and tag.strip()))[:15] if isinstance(tags, list) else []
    refresh_tags = refresh_metadata and bool(tags)
    values = {}
    for source, destination, limit in (("caption", "ai_caption", 300), ("title", "ai_title", 80)):
        item = result.get(source)
        if isinstance(item, str) and item.strip():
            values[destination] = item.strip()[:limit]
    previous = previous or {}
    studio = previous.get("studio_watermark") if previous.get("studio_locked") is True else watermark_studio(result)
    if archive and not studio:
        studio = previous.get("studio_watermark")
    if studio:
        values["studio_watermark"] = studio
        values["studio_key"] = re.sub(r"[^a-z0-9]", "", studio.lower())
        tags = list(dict.fromkeys([*tags, studio.lower()]))
        base = str(previous.get("title") or values.get("ai_title") or "").strip()
        if filename_hint:
            base = filename_hint
        elif raw_title or refresh_metadata:
            base = hint or values.get("ai_title") or base
        base = clean_display_title(base)
        old_studio = previous.get("studio_watermark")
        base = normalize_filename_title(strip_studio_prefix(strip_studio_prefix(base, old_studio), studio))
        existing_title = previous.get("title")
        without_prefix = strip_studio_prefix(strip_studio_prefix(existing_title, old_studio), studio)
        if previous.get("title_locked") is not True:
            if base and (replace_title or filename_hint):
                values["title"] = base[:120]
            elif without_prefix != existing_title:
                values["title"] = without_prefix[:120]
        if "title" in values:
            values["ai_title"] = values["title"][:80]
        desc = str(previous.get("description") or "").strip()
        marker = "Visible studio watermark: "
        desc = re.sub(r"(?:^|\\n)Visible studio watermark: [^\\n]*", "", desc).strip()
        values["description"] = (desc + "\\n" if desc else "") + marker + studio + "."
        caption = values.get("ai_caption", "")
        suffix = "Visible studio watermark: " + studio + "."
        values["ai_caption"] = (caption[:max(0,299-len(suffix))].rstrip() + " " + suffix).strip()
    if not tags and not values:
        return None
    if "ai_title" in values:
        cleaned = clean_display_title(values["ai_title"])
        if cleaned:
            values["ai_title"] = cleaned
    existing = previous.get("title")
    cleaned_existing = clean_display_title(existing)
    if not studio and replace_title and previous.get("title_locked") is not True and cleaned_existing and cleaned_existing != existing \
            and (not (raw_title or refresh_metadata) or not values.get("ai_title")):
        values["title"] = cleaned_existing
    if tags or not refresh_metadata:
        values["ai_tags"] = tags
    category = result.get("category")
    if isinstance(category, str) and category.strip():
        values["category"] = category.strip()[:80]
    if replace_title and previous.get("title_locked") is not True and "ai_title" in values and not studio and "title" not in values:
        values["title"] = values["ai_title"]
    if "title" in values:
        if raw_title and not previous.get("original_filename"):
            values["original_filename"] = previous["title"][:255]
        values["title"] = clean_display_title(values["title"]) or values["title"]
    if archive:
        values.pop("title", None)
        if previous.get("title_locked") is not True:
            title = archive_title(previous, model_title, studio)
            if title:
                values["title"] = title
                source = archive_filename(previous)
                if source and not previous.get("original_filename"):
                    values["original_filename"] = source[:255]
            else:
                values.pop("original_filename", None)
        if archive_description(previous):
            values.pop("description", None)
        elif values.get("ai_caption"):
            values["description"] = values["ai_caption"]
        if previous.get("studio_locked") is not True:
            values["studio_detection_status"] = "complete" if studio else "not_found"
    values.update(ai_analyzed=True, ai_metadata_status="complete")
    update = {"$set": values}
    previous = previous or {}
    current = [t for t in previous.get("tags") or [] if isinstance(t, str)]
    # ai_added_tags records only tags the AI introduced, never ones a member typed.
    old_added = {t for t in previous.get("ai_added_tags") or [] if isinstance(t, str)}
    stale = [t for t in current if t in old_added and t not in tags and (refresh_tags or _needs_evidence(t))]
    kept = [t for t in current if t not in stale]
    values["ai_added_tags"] = [t for t in dict.fromkeys([*old_added, *tags])
                               if t not in stale and (t in old_added or t not in kept)]
    if stale:
        values["tags"] = list(dict.fromkeys([*kept, *tags]))
    elif tags:
        update["$addToSet"] = {"tags": {"$each": tags}}
    return update
