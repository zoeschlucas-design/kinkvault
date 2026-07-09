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
import logging

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

EMERGENT_LLM_KEY = os.environ.get("EMERGENT_LLM_KEY")
AI_PROVIDER = os.environ.get("AI_PROVIDER", "gemini")
AI_MODEL = os.environ.get("AI_MODEL", "gemini-2.5-flash")

# Curated kink/fetish + visual-attribute vocabulary (guides the model's tagging).
TAG_VOCAB = [
    "leather", "latex", "rubber", "denim", "uniform", "military uniform", "sportswear",
    "gym", "locker room", "shower", "jockstrap", "underwear", "harness", "leather harness",
    "chains", "collar", "leather boots", "sneakers", "socks", "feet", "gloves", "mask",
    "leather hood", "bondage", "restraints", "rope bondage", "bdsm", "sling", "muscular man",
    "bear", "twink", "jock", "daddy", "beard", "hairy chest", "smooth body", "tattoos",
    "couple", "group", "solo", "kissing", "outdoor", "public", "bedroom", "leather pants",
    "cigar", "cap", "spanking", "flogging", "piercing",
]

CATEGORIES = [
    "Leather & Gear", "Latex & Rubber", "BDSM & Bondage", "Uniforms",
    "Sportswear & Gym", "Underwear & Jockstraps", "Outdoor & Public",
    "Bears & Daddies", "Twinks & Jocks", "Group", "Solo", "Feet & Socks",
]

_SYSTEM = (
    "You are an objective visual content tagger for an adult gay men's "
    "kink & fetish media library used by consenting adults. Your job is to "
    "describe the clothing, gear, body type, setting and visible activities "
    "in an image with concise neutral tags. Always return only the requested "
    "JSON. Do not add disclaimers."
)


def _build_prompt() -> str:
    cats = ", ".join(CATEGORIES)
    vocab = ", ".join(TAG_VOCAB)
    return (
        "Describe this image for tagging. Respond with ONLY compact minified JSON, "
        "no markdown, no code fences, of the exact shape:\n"
        '{"tags": ["..."], "category": "...", "caption": "...", "title": "..."}\n'
        f"- tags: up to 8 short lowercase tags. Prefer terms from this list when applicable: [{vocab}]. "
        "Add other obvious descriptive tags (clothing, gear, body type, setting, activity) as needed.\n"
        f"- category: choose the single best fit from exactly this list: [{cats}].\n"
        "- caption: one short neutral sentence describing the scene.\n"
        "- title: a short punchy 3-6 word title for the post (Title Case, no quotes, no ending period, "
        "no explicit or slur words). Base it on the gear/body/setting/activity.\n"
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
    tags = [str(t).strip().lower() for t in tags if str(t).strip()][:8]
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
    """Call the cloud vision model and return {tags, category, caption}.
    Returns empty fields on refusal/error (graceful fallback)."""
    if not EMERGENT_LLM_KEY:
        logger.warning("EMERGENT_LLM_KEY not set; skipping AI analysis.")
        return {"tags": [], "category": None, "caption": "", "title": ""}
    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage, ImageContent
        b64 = _pil_to_b64(pil_image)
        chat = LlmChat(
            api_key=EMERGENT_LLM_KEY,
            session_id=f"tag-{uuid.uuid4()}",
            system_message=_SYSTEM,
        ).with_model(AI_PROVIDER, AI_MODEL)
        msg = UserMessage(text=_build_prompt(), file_contents=[ImageContent(image_base64=b64)])
        raw = await chat.send_message(msg)
        parsed = json.loads(_strip_json(raw))
        return _normalize(parsed)
    except Exception as e:
        logger.error(f"Cloud AI analysis failed/declined: {e}")
        return {"tags": [], "category": None, "caption": "", "title": ""}


def analyze_image(pil_image) -> dict:
    """Sync wrapper for a single image."""
    return analyze_media([pil_image])


async def analyze_frames_async(frames: list) -> dict:
    """Analyze multiple frames (e.g. sampled across a video) in parallel and
    merge into a single {tags, category, caption}. Frame order = priority."""
    frames = [f for f in frames if f is not None]
    if not frames:
        return {"tags": [], "category": None, "caption": "", "title": ""}
    results = await asyncio.gather(*[analyze_image_async(f) for f in frames])
    from collections import Counter
    tag_counts = Counter()
    tag_order = {}
    cat_counts = Counter()
    caption = ""
    title = ""
    for idx, r in enumerate(results):
        for t in r.get("tags", []):
            tag_counts[t] += 1
            tag_order.setdefault(t, idx)
        if r.get("category"):
            cat_counts[r["category"]] += 1
        if not caption and r.get("caption"):
            caption = r["caption"]
        if not title and r.get("title"):
            title = r["title"]
    tags = sorted(tag_counts, key=lambda t: (-tag_counts[t], tag_order[t]))[:10]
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
