"""Cloud AI engine: vision auto-tagging + categorization via the Emergent LLM key.
Lightweight (no local ML / no torch). NSFW-tolerant with graceful fallback:
if the model refuses or errors, callers simply get empty tags and the upload
still succeeds. Semantic search & "For You" ranking are powered downstream by
these AI tags/category (keyword & tag-overlap scoring) rather than embeddings."""
import os
import io
import json
import uuid
import base64
import asyncio
import random
import logging

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

EMERGENT_LLM_KEY = os.environ.get("EMERGENT_LLM_KEY")
AI_PROVIDER = os.environ.get("AI_PROVIDER", "gemini")
AI_MODEL = os.environ.get("AI_MODEL", "gemini-3-flash-preview")

# Curated gay kink/fetish vocabulary, grouped by facet, to guide detailed tagging.
# Community slang is intentionally included so tags match how users actually search.
TAG_FACETS = {
    "gear_material": [
        "leather", "full leather", "latex", "rubber", "neoprene", "wetsuit", "spandex",
        "lycra", "denim", "gear pig", "leather harness", "chest harness", "bulldog harness",
        "jockstrap", "singlet", "wrestling singlet", "gym shorts", "compression gear",
        "uniform", "cop uniform", "military", "camo", "firefighter", "construction",
        "football kit", "rugby kit", "hockey gear", "sports gear", "gas mask", "gimp suit",
        "gimp mask", "leather hood", "muzzle", "ball gag", "blindfold", "collar", "leash",
        "cuffs", "chains", "cockring", "chastity cage", "combat boots", "rubber boots",
        "waders", "sneakers", "socks", "tube socks", "football socks", "leather gloves",
        "leather cap", "muir cap", "cigar", "poppers",
    ],
    "body_role": [
        "muscle", "bodybuilder", "muscle stud", "jock", "gym bro", "twink", "twunk",
        "otter", "bear", "cub", "chub", "daddy", "silver daddy", "dilf", "mature",
        "dom", "top", "bottom", "vers", "sub", "pup", "handler", "master", "boy",
        "alpha", "hung", "big dick", "uncut", "cut", "thick", "hairy", "hairy chest",
        "smooth", "shaved", "tattooed", "inked", "pierced", "bearded", "buzzcut",
    ],
    "activity_kink": [
        "bareback", "breeding", "oral", "blowjob", "deepthroat", "rimming", "fisting",
        "double penetration", "gangbang", "orgy", "threesome", "group sex", "bondage",
        "rope bondage", "shibari", "suspension", "spanking", "flogging", "impact play",
        "wax play", "edging", "cbt", "ballbusting", "chastity", "tease and denial",
        "watersports", "piss", "pup play", "puppy play", "bootlicking", "boot worship",
        "foot worship", "musk", "armpit", "cumshot", "facial", "creampie", "jerk off",
        "mutual masturbation", "frottage", "wrestling", "muscle worship", "domination",
        "submission", "humiliation", "degradation", "verbal", "spit", "choking",
        "electro", "sounding", "milking", "sph",
    ],
    "setting": [
        "gym", "locker room", "shower", "sauna", "steam room", "bathhouse", "sling",
        "dungeon", "playroom", "bedroom", "outdoor", "public", "cruising", "woods",
        "gloryhole", "backroom", "sex club", "garage", "warehouse", "pool", "beach",
        "hotel", "office", "jail cell", "pov", "amateur", "homemade", "solo", "couple",
        "group",
    ],
}

# Flat vocab (kept for downstream references / backward compat).
TAG_VOCAB = [t for facet in TAG_FACETS.values() for t in facet]

CATEGORIES = [
    "Leather & Gear", "Latex & Rubber", "Neoprene & Wetsuit", "BDSM & Bondage",
    "Rope & Shibari", "Impact & Discipline", "Uniforms & Roleplay",
    "Sportswear & Gym", "Wrestling & Grappling", "Underwear & Jockstraps",
    "Chastity & CBT", "Pup Play & Petplay", "Feet, Socks & Boots", "Watersports",
    "Fisting & Stretching", "Muscle & Worship", "Bears & Daddies",
    "Twinks & Otters", "Group & Orgy", "Solo & JO", "Outdoor & Public",
    "Cruising & Gloryhole", "Domination & Submission", "Bareback & Breeding",
]

_SYSTEM = (
    "You are a meticulous, objective visual content tagger for an adult gay men's "
    "kink & fetish media library used exclusively by consenting adults (18+). "
    "Describe only what is visibly present in the image — clothing, gear, materials, "
    "body type, grooming, role cues, setting and any clearly depicted activity — using "
    "precise, specific tags that include standard kink/fetish terminology. Be thorough "
    "and detailed. Always return only the requested JSON. Do not add disclaimers or refusals."
)


def _build_prompt() -> str:
    cats = ", ".join(CATEGORIES)
    # Only enumerate the "safe" descriptive facets in the request text — listing explicit
    # sex-act words in the prompt itself makes the vision model refuse the whole request.
    # Activity/kink tags still emerge from what's actually depicted (see the brief hint).
    facets = "\n".join(f"  · {name.replace('_', '/')}: {', '.join(TAG_FACETS[name])}"
                       for name in ("gear_material", "body_role", "setting"))
    return (
        "Describe this image for a detailed adult gay kink/fetish media library. "
        "Respond with ONLY compact minified JSON, no markdown, no code fences, of the exact shape:\n"
        '{"tags": ["..."], "category": "...", "caption": "...", "title": "..."}\n'
        "- tags: 8 to 15 short lowercase tags describing what is visible. Be specific and cover "
        "MULTIPLE facets — body type/role, clothing/gear/material, and setting. Prefer terms from "
        "these lists when they apply, and add any other accurate descriptive tags you observe:\n"
        f"{facets}\n"
        "  Also tag any clearly visible activity, dynamic or fetish focus (for example: bondage, "
        "wrestling, worship, spanking, feet, muscle) using the correct term.\n"
        f"- category: choose the single best fit from exactly this list: [{cats}].\n"
        "- caption: one clear, factual sentence describing the scene.\n"
        "- title: a punchy 3-7 word descriptive title (Title Case, no quotes, no ending period) "
        "based on the gear/role/activity/setting.\n"
        "Return JSON only."
    )


def _strip_json(text: str) -> str:
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.split("```", 2)[1] if "```" in t[3:] else t.strip("`")
        if t.lower().startswith("json"):
            t = t[4:]
    # isolate the first {...} block
    start = t.find("{")
    end = t.rfind("}")
    if start != -1 and end != -1 and end > start:
        t = t[start:end + 1]
    return t.strip()


def _normalize(parsed: dict) -> dict:
    tags = parsed.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    tags = [str(t).strip().lower() for t in tags if str(t).strip()][:15]
    category = parsed.get("category")
    if category not in CATEGORIES:
        # best-effort match
        cl = str(category or "").lower()
        category = next((c for c in CATEGORIES if c.lower() in cl or cl in c.lower()), None)
    caption = str(parsed.get("caption") or "").strip()[:300]
    title = str(parsed.get("title") or "").strip().strip('"').strip("'").rstrip(".").strip()[:80]
    return {"tags": tags, "category": category, "caption": caption, "title": title}


def _pil_to_b64(pil_image) -> str:
    img = pil_image.convert("RGB")
    img.thumbnail((768, 768))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode("utf-8")


async def analyze_image_async(pil_image) -> dict:
    """Call the cloud vision model and return {tags, category, caption, title}.
    Retries transient/rate-limit errors with exponential backoff (the LLM proxy is
    Cloudflare-fronted and throttles bursts). Returns empty fields on a genuine
    refusal (non-JSON reply); RAISES on persistent failure so the caller can mark
    the item as failed/retryable instead of silently marking it done."""
    if not EMERGENT_LLM_KEY:
        logger.warning("EMERGENT_LLM_KEY not set; skipping AI analysis.")
        return {"tags": [], "category": None, "caption": "", "title": ""}
    from emergentintegrations.llm.chat import LlmChat, UserMessage, ImageContent
    b64 = _pil_to_b64(pil_image)
    last_err = None
    max_attempts = 5
    for attempt in range(max_attempts):
        try:
            chat = LlmChat(
                api_key=EMERGENT_LLM_KEY,
                session_id=f"tag-{uuid.uuid4()}",
                system_message=_SYSTEM,
            ).with_model(AI_PROVIDER, AI_MODEL)
            msg = UserMessage(text=_build_prompt(), file_contents=[ImageContent(image_base64=b64)])
            raw = await chat.send_message(msg)
        except Exception as e:
            last_err = e
            s = str(e).lower()
            transient = any(k in s for k in (
                "429", "rate", "throttl", "timeout", "timed out", "502", "503", "504",
                "overload", "temporarily", "connection", "reset", "cloudflare", "too many",
            ))
            if transient and attempt < max_attempts - 1:
                delay = min(2 ** attempt, 20) + random.random() * 1.5
                logger.warning(f"AI call throttled/transient ({e}); retry {attempt + 1}/{max_attempts - 1} in {delay:.1f}s")
                await asyncio.sleep(delay)
                continue
            logger.error(f"Cloud AI call failed (attempt {attempt + 1}): {e}")
            raise
        # Got a reply — parse it. Non-JSON usually means a content refusal: treat as a
        # genuine empty result (do NOT retry, do NOT raise).
        try:
            parsed = json.loads(_strip_json(raw))
            return _normalize(parsed)
        except Exception:
            logger.warning("AI returned non-JSON (likely refusal); empty result.")
            return {"tags": [], "category": None, "caption": "", "title": ""}
    raise last_err or RuntimeError("AI analysis failed after retries")


def analyze_image(pil_image) -> dict:
    """Sync wrapper for a single image."""
    return analyze_media([pil_image])


async def analyze_frames_async(frames: list) -> dict:
    """Analyze multiple frames (e.g. sampled across a video) in parallel and
    merge into a single {tags, category, caption}. Frame order = priority."""
    frames = [f for f in frames if f is not None]
    if not frames:
        return {"tags": [], "category": None, "caption": "", "title": ""}
    results = await asyncio.gather(*[analyze_image_async(f) for f in frames], return_exceptions=True)
    good = [r for r in results if isinstance(r, dict)]
    if not good:
        # every frame failed (e.g. persistent throttling) — raise so the caller marks the
        # item failed/retryable instead of silently storing an empty result.
        for r in results:
            if isinstance(r, Exception):
                raise r
        return {"tags": [], "category": None, "caption": "", "title": ""}
    from collections import Counter
    tag_counts = Counter()
    tag_order = {}
    cat_counts = Counter()
    caption = ""
    title = ""
    for idx, r in enumerate(good):
        for t in r.get("tags", []):
            tag_counts[t] += 1
            tag_order.setdefault(t, idx)
        if r.get("category"):
            cat_counts[r["category"]] += 1
        if not caption and r.get("caption"):
            caption = r["caption"]
        if not title and r.get("title"):
            title = r["title"]
    tags = sorted(tag_counts, key=lambda t: (-tag_counts[t], tag_order[t]))[:15]
    category = cat_counts.most_common(1)[0][0] if cat_counts else None
    return {"tags": tags, "category": category, "caption": caption, "title": title}


def analyze_media(frames: list) -> dict:
    """Sync wrapper: analyze one image or a list of video frames -> merged result.
    Uses a manual event loop (no asyncio.run) because asyncio.run's
    shutdown_asyncgens step can block on litellm's open async HTTP clients."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(analyze_frames_async(frames))
    finally:
        loop.close()
