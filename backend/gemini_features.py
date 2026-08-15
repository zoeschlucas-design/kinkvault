"""Gemini-powered user features via the Emergent universal LLM key:
- natural-language search query understanding (flash)
- rich long-form post descriptions from media frames (flash, vision)
- multi-turn AI chat assistant (3.1 pro, streaming)
- Nano Banana text-to-image generation (3.1 flash image)

All calls use EMERGENT_LLM_KEY through emergentintegrations. Failures degrade
gracefully so the surrounding request still succeeds where possible."""
import os
import io
import json
import uuid
import base64
import logging

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

EMERGENT_LLM_KEY = os.environ.get("EMERGENT_LLM_KEY")

# Recommended model split (confirmed with user): flash for bulk/cheap work,
# 3.1 pro for the conversational assistant, flash-image for Nano Banana.
TEXT_MODEL = os.environ.get("GEMINI_TEXT_MODEL", "gemini-3-flash-preview")
CHAT_MODEL = os.environ.get("GEMINI_CHAT_MODEL", "gemini-3.1-pro-preview")
IMAGE_MODEL = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image-preview")


def _strip_json(text: str) -> str:
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.split("```", 2)[1] if "```" in t[3:] else t.strip("`")
        if t.lower().startswith("json"):
            t = t[4:]
    start, end = t.find("{"), t.rfind("}")
    if start != -1 and end != -1 and end > start:
        t = t[start:end + 1]
    return t.strip()


def _pil_to_b64(pil_image) -> str:
    img = pil_image.convert("RGB")
    img.thumbnail((768, 768))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode("utf-8")


# ---------------------------------------------------------------------------
# 1. Natural-language search understanding
# ---------------------------------------------------------------------------
async def expand_search_query(query: str) -> dict:
    """Turn a free-text fantasy/scene description into structured search terms.
    Returns {tags, keywords, category}. Empty dict on failure (caller falls back
    to plain keyword search)."""
    if not EMERGENT_LLM_KEY or not (query or "").strip():
        return {}
    from emergentintegrations.llm.chat import LlmChat, UserMessage
    import ai_engine
    vocab = ", ".join(ai_engine.TAG_VOCAB[:120])
    cats = ", ".join(ai_engine.CATEGORIES)
    system = (
        "You expand a search query for an adult gay kink/fetish media library into "
        "structured, objective search terms. Only output the requested JSON."
    )
    prompt = (
        f"A user is searching for media and typed: \"{query.strip()[:400]}\".\n"
        "Return ONLY minified JSON of shape "
        '{"tags":["..."],"keywords":["..."],"category":"..."}.\n'
        f"- tags: 3 to 10 short lowercase tags that best match the request. Prefer terms from: [{vocab}].\n"
        "- keywords: 3 to 8 extra plain search words (synonyms / related descriptors).\n"
        f"- category: single best fit from [{cats}] or empty string if unclear.\n"
        "JSON only."
    )
    try:
        chat = LlmChat(api_key=EMERGENT_LLM_KEY, session_id=f"srch-{uuid.uuid4()}",
                       system_message=system).with_model("gemini", TEXT_MODEL)
        raw = await chat.send_message(UserMessage(text=prompt))
        parsed = json.loads(_strip_json(raw))
        tags = [str(t).strip().lower() for t in (parsed.get("tags") or []) if str(t).strip()][:10]
        kws = [str(t).strip().lower() for t in (parsed.get("keywords") or []) if str(t).strip()][:8]
        cat = parsed.get("category") if parsed.get("category") in ai_engine.CATEGORIES else None
        return {"tags": tags, "keywords": kws, "category": cat}
    except Exception as e:
        logger.warning(f"expand_search_query failed: {e}")
        return {}


# ---------------------------------------------------------------------------
# 2. Rich long-form description from media frames
# ---------------------------------------------------------------------------
async def generate_description(frames: list, hint: str = "") -> str:
    """Write a rich 2-4 sentence description of an adult gay kink media post from
    one or more sampled frames. Returns "" on refusal/failure."""
    if not EMERGENT_LLM_KEY:
        return ""
    frames = [f for f in frames if f is not None][:3]
    if not frames:
        return ""
    from emergentintegrations.llm.chat import LlmChat, UserMessage, ImageContent
    system = (
        "You are an objective content describer for an adult gay men's kink & fetish "
        "media library used by consenting adults (18+). Describe only what is visibly "
        "present — gear, materials, body type, setting, mood and any clear activity — "
        "in vivid but factual language using standard kink/fetish terminology. Never add "
        "disclaimers or refusals."
    )
    hint_line = f" The post is tagged: {hint}." if hint else ""
    prompt = (
        "Write a compelling 2 to 4 sentence description for this media post that would help "
        "viewers find and enjoy it." + hint_line +
        " Be specific about the gear, look, setting and vibe. Return ONLY the description text, "
        "no preamble, no quotes."
    )
    imgs = [ImageContent(image_base64=_pil_to_b64(f)) for f in frames]
    try:
        chat = LlmChat(api_key=EMERGENT_LLM_KEY, session_id=f"desc-{uuid.uuid4()}",
                       system_message=system).with_model("gemini", TEXT_MODEL)
        raw = await chat.send_message(UserMessage(text=prompt, file_contents=imgs))
        txt = (raw or "").strip().strip('"').strip()
        # a JSON-looking or empty reply is a refusal
        if not txt or txt.startswith("{"):
            return ""
        return txt[:1200]
    except Exception as e:
        logger.warning(f"generate_description failed: {e}")
        return ""


# ---------------------------------------------------------------------------
# 3. Multi-turn chat assistant (streaming)
# ---------------------------------------------------------------------------
CHAT_SYSTEM = (
    "You are Vault, the friendly AI concierge for KinkVault — an adult gay men's kink & "
    "fetish media community for consenting adults (18+). You help members discover content, "
    "explain kinks/gear/etiquette factually and non-judgementally, suggest tags and search "
    "ideas, and answer questions about using the site (uploading, importing, tagging, following). "
    "Be warm, sex-positive, concise and practical. You may discuss adult kink topics frankly and "
    "educationally, but never produce sexual content involving minors, non-consent or anything "
    "illegal, and don't give unsafe medical advice — recommend caution and research for risky play."
)


async def chat_stream(message: str, history: list):
    """Async generator yielding assistant text chunks. `history` is a list of
    {role, content} prior turns (role in 'user'/'assistant'). Continuity is provided
    by replaying a compact transcript into the prompt (LlmChat memory is per-instance)."""
    if not EMERGENT_LLM_KEY:
        yield "The AI assistant isn't configured right now."
        return
    from emergentintegrations.llm.chat import LlmChat, UserMessage, TextDelta, StreamDone
    transcript = ""
    for h in (history or [])[-10:]:
        who = "User" if h.get("role") == "user" else "Vault"
        transcript += f"{who}: {h.get('content', '')}\n"
    text = (f"Conversation so far:\n{transcript}\n" if transcript else "") + f"User: {message.strip()}\nVault:"
    chat = LlmChat(api_key=EMERGENT_LLM_KEY, session_id=f"chat-{uuid.uuid4()}",
                   system_message=CHAT_SYSTEM).with_model("gemini", CHAT_MODEL)
    try:
        async for ev in chat.stream_message(UserMessage(text=text)):
            if isinstance(ev, TextDelta):
                if ev.content:
                    yield ev.content
            elif isinstance(ev, StreamDone):
                break
    except Exception as e:
        logger.error(f"chat_stream failed: {e}")
        yield "\n\n(Sorry — I hit an error. Please try again.)"


# ---------------------------------------------------------------------------
# 4. Nano Banana text-to-image generation
# ---------------------------------------------------------------------------
async def generate_image(prompt: str) -> bytes:
    """Generate a single image from a text prompt. Returns raw PNG bytes, or raises."""
    if not EMERGENT_LLM_KEY:
        raise RuntimeError("Image generation isn't configured (no LLM key).")
    from emergentintegrations.llm.chat import LlmChat, UserMessage
    chat = LlmChat(api_key=EMERGENT_LLM_KEY, session_id=f"img-{uuid.uuid4()}",
                   system_message="You are an expert image generation assistant.")
    chat.with_model("gemini", IMAGE_MODEL).with_params(modalities=["image", "text"])
    _text, images = await chat.send_message_multimodal_response(UserMessage(text=prompt.strip()[:1500]))
    if not images:
        raise RuntimeError("The model returned no image (the prompt may have been refused).")
    return base64.b64decode(images[0]["data"])
