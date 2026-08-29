"""Direct Google Gemini access using the OWNER'S OWN API key (google-genai SDK).
Replaces the Emergent universal LLM key for every AI feature — NO fallback.
Text/vision run on a cheap flash model; image gen on a flash-image model.
Key + model names come from backend/.env (GEMINI_API_KEY, GEMINI_TEXT_MODEL,
GEMINI_IMAGE_MODEL). Sync SDK; async callers wrap with asyncio.to_thread."""
import os
import io
import logging

from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
TEXT_MODEL = os.environ.get("GEMINI_TEXT_MODEL", "gemini-3.6-flash")
IMAGE_MODEL = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image")

_client = None


def enabled() -> bool:
    return bool(GEMINI_API_KEY)


def _c():
    global _client
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY not set")
    if _client is None:
        from google import genai
        _client = genai.Client(api_key=GEMINI_API_KEY)
    return _client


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


def generate_text(system: str, prompt: str, json_mode: bool = False) -> str:
    r = _c().models.generate_content(model=TEXT_MODEL, contents=prompt, config=_cfg(system, json_mode))
    return r.text or ""


def generate_vision(system: str, prompt: str, pil_images: list, json_mode: bool = False) -> str:
    parts = [_pil_part(f) for f in pil_images if f is not None]
    parts.append(prompt)
    r = _c().models.generate_content(model=TEXT_MODEL, contents=parts, config=_cfg(system, json_mode))
    return r.text or ""


def generate_image_bytes(prompt: str) -> bytes:
    from google.genai import types
    r = _c().models.generate_content(
        model=IMAGE_MODEL, contents=prompt,
        config=types.GenerateContentConfig(response_modalities=["IMAGE"]))
    for cand in (r.candidates or []):
        for part in (cand.content.parts or []):
            inline = getattr(part, "inline_data", None)
            if inline and inline.data:
                return inline.data
    raise RuntimeError("The model returned no image (the prompt may have been refused).")
