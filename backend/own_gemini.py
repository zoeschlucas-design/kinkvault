"""Direct Google Gemini access using the OWNER'S OWN API key (google-genai SDK).
Replaces the Emergent universal LLM key for every AI feature — NO fallback.
Text/vision run on a cheap flash model; image gen on a flash-image model.
Key + model names come from backend/.env (GEMINI_API_KEY, GEMINI_TEXT_MODEL,
GEMINI_IMAGE_MODEL). Sync SDK; async callers wrap with asyncio.to_thread."""
import os
import io
import time
import logging

from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
TEXT_MODEL = os.environ.get("GEMINI_TEXT_MODEL", "gemini-3.6-flash")
IMAGE_MODEL = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image")
EMBED_MODEL = os.environ.get("GEMINI_EMBED_MODEL", "gemini-embedding-001")

# Per-feature model overrides (set at runtime from admin settings in the DB).
# Keys: tagging, descriptions, stories, search, chat, image.
FEATURES = ["tagging", "descriptions", "stories", "search", "chat", "image"]
_OVERRIDES = {}

_client = None

# Transient failures worth retrying (rate limits, server hiccups, timeouts).
_RETRY_MARKERS = ("429", "500", "502", "503", "504", "resource_exhausted",
                  "unavailable", "overloaded", "deadline", "timeout", "temporarily")


def _is_transient(err: Exception) -> bool:
    low = str(err).lower()
    if "perday" in low or "per day" in low:
        return False
    return any(m in low for m in _RETRY_MARKERS)


def _retry(fn, *, tries: int = 4, base: float = 2.5):
    """Run fn() with exponential backoff on transient Gemini errors."""
    last = None
    for attempt in range(tries):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - re-raised below
            last = e
            if attempt == tries - 1 or not _is_transient(e):
                raise
            wait = base * (2 ** attempt)
            logger.warning(f"Gemini transient error (attempt {attempt + 1}/{tries}): {str(e)[:120]} — retrying in {wait:.1f}s")
            time.sleep(wait)
    raise last


def set_model_overrides(overrides: dict):
    """Called by the backend after loading/updating admin AI settings."""
    global _OVERRIDES
    _OVERRIDES = {k: v for k, v in (overrides or {}).items() if v}


def model_for(feature: str) -> str:
    if feature and _OVERRIDES.get(feature):
        return _OVERRIDES[feature]
    return IMAGE_MODEL if feature == "image" else TEXT_MODEL


def enabled() -> bool:
    return bool(GEMINI_API_KEY)


def _c():
    global _client
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY not set")
    if _client is None:
        from google import genai
        try:
            from google.genai import types
            _client = genai.Client(api_key=GEMINI_API_KEY,
                                   http_options=types.HttpOptions(timeout=90_000))
        except TypeError:
            _client = genai.Client(api_key=GEMINI_API_KEY)
    return _client


def list_models() -> dict:
    """Return available models split into text- and image-capable, for the admin UI."""
    text, image = [], []
    for m in _c().models.list():
        name = (m.name or "").replace("models/", "")
        low = name.lower()
        if "embedding" in low or "aqa" in low or "gemma" in low:
            continue
        if "image" in low or "imagen" in low or "nano" in low:
            if low.startswith("gemini") or "imagen" in low or "nano" in low:
                image.append(name)
        elif low.startswith("gemini"):
            text.append(name)
    return {"text": sorted(set(text)), "image": sorted(set(image))}


def health() -> dict:
    """Lightweight probe (uses the free list-models call, no generation cost)."""
    if not GEMINI_API_KEY:
        return {"configured": False, "ok": False, "error": "GEMINI_API_KEY is not set."}
    try:
        next(iter(_c().models.list()), None)
        return {"configured": True, "ok": True, "error": None}
    except Exception as e:
        return {"configured": True, "ok": False, "error": str(e)[:240]}


def _cfg(system: str, json_mode: bool):
    from google.genai import types
    kw = {}
    if system:
        kw["system_instruction"] = system
    if json_mode:
        kw["response_mime_type"] = "application/json"
    return types.GenerateContentConfig(**kw)


def _pil_part(pil_image):
    from google.genai import types
    img = pil_image.convert("RGB")
    img.thumbnail((768, 768))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return types.Part.from_bytes(data=buf.getvalue(), mime_type="image/jpeg")


def generate_text(system: str, prompt: str, json_mode: bool = False, feature: str = "") -> str:
    r = _retry(lambda: _c().models.generate_content(model=model_for(feature), contents=prompt, config=_cfg(system, json_mode)))
    return r.text or ""


def generate_vision(system: str, prompt: str, pil_images: list, json_mode: bool = False, feature: str = "") -> str:
    parts = [_pil_part(f) for f in pil_images if f is not None]
    parts.append(prompt)
    r = _retry(lambda: _c().models.generate_content(model=model_for(feature), contents=parts, config=_cfg(system, json_mode)))
    return r.text or ""


def generate_image_bytes(prompt: str) -> bytes:
    from google.genai import types
    r = _retry(lambda: _c().models.generate_content(
        model=model_for("image"), contents=prompt,
        config=types.GenerateContentConfig(response_modalities=["IMAGE"])))
    for cand in (r.candidates or []):
        for part in (cand.content.parts or []):
            inline = getattr(part, "inline_data", None)
            if inline and inline.data:
                return inline.data
    raise RuntimeError("The model returned no image (the prompt may have been refused).")


def embed_text(text: str) -> list:
    """Return an embedding vector for text (EmbeddingProvider). [] on failure."""
    if not GEMINI_API_KEY:
        return []
    try:
        r = _retry(lambda: _c().models.embed_content(model=EMBED_MODEL, contents=(text or " ")[:8000]), tries=2)
        embs = getattr(r, "embeddings", None)
        if embs:
            return list(embs[0].values)
        one = getattr(r, "embedding", None)
        return list(one.values) if one else []
    except Exception as e:
        logger.warning(f"embed_text failed: {e}")
        return []
