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


def metadata_update(result, replace_title, previous=None):
    result = ground_result(result)
    tags = result.get("tags")
    tags = list(dict.fromkeys(tag.strip().lower()[:100] for tag in tags
                              if isinstance(tag, str) and tag.strip()))[:15] if isinstance(tags, list) else []
    values = {}
    for source, destination, limit in (("caption", "ai_caption", 300), ("title", "ai_title", 80)):
        item = result.get(source)
        if isinstance(item, str) and item.strip():
            values[destination] = item.strip()[:limit]
    previous = previous or {}
    studio = previous.get("studio_watermark") if previous.get("studio_locked") is True else watermark_studio(result)
    if studio:
        values["studio_watermark"] = studio
        values["studio_key"] = re.sub(r"[^a-z0-9]", "", studio.lower())
        tags = list(dict.fromkeys([*tags, studio.lower()]))
        base = str(previous.get("title") or values.get("ai_title") or "").strip()
        base = clean_display_title(base)
        old_studio = previous.get("studio_watermark")
        if isinstance(old_studio, str) and base.lower().startswith(old_studio.lower() + ":"):
            base = base[len(old_studio)+1:].strip()
        if base.lower().startswith(studio.lower() + ":"):
            base = base[len(studio)+1:].strip()
        base = normalize_filename_title(base)
        if base and replace_title and previous.get("title_locked") is not True:
            values["title"] = (studio + ": " + base)[:120]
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
    if not studio and replace_title and previous.get("title_locked") is not True and cleaned_existing and cleaned_existing != existing:
        values["title"] = cleaned_existing
    values["ai_tags"] = tags
    category = result.get("category")
    if isinstance(category, str) and category.strip():
        values["category"] = category.strip()[:80]
    if replace_title and previous.get("title_locked") is not True and "ai_title" in values and not studio and "title" not in values:
        values["title"] = values["ai_title"]
    if "title" in values:
        values["title"] = clean_display_title(values["title"]) or values["title"]
    values.update(ai_analyzed=True, ai_metadata_status="complete")
    update = {"$set": values}
    previous = previous or {}
    current = [t for t in previous.get("tags") or [] if isinstance(t, str)]
    # ai_added_tags records only tags the AI introduced, never ones a member typed.
    old_added = {t for t in previous.get("ai_added_tags") or [] if isinstance(t, str)}
    stale = [t for t in current if t in old_added and t not in tags and _needs_evidence(t)]
    kept = [t for t in current if t not in stale]
    values["ai_added_tags"] = [t for t in dict.fromkeys([*old_added, *tags])
                               if t not in stale and (t in old_added or t not in kept)]
    if stale:
        values["tags"] = list(dict.fromkeys([*kept, *tags]))
    elif tags:
        update["$addToSet"] = {"tags": {"$each": tags}}
    return update
