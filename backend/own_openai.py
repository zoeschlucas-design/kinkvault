"""Direct OpenAI vision/text access using the OWNER'S OWN API key, via the
emergentintegrations LlmChat wrapper. Used as the primary engine for AI Data
Config (tagging/descriptions), with own_gemini kept as an automatic fallback.

Key + model come from backend/.env (OPENAI_API_KEY, OPENAI_VISION_MODEL).
Images are downscaled to 768px JPEG to keep per-item token cost low."""
import os
import io
import base64
import uuid
import logging

from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
VISION_MODEL = os.environ.get("OPENAI_VISION_MODEL", "gpt-5-mini")


def enabled() -> bool:
    return bool(OPENAI_API_KEY)


def _img_b64(pil_image) -> str:
    img = pil_image.convert("RGB")
    img.thumbnail((768, 768))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode("utf-8")


async def generate_vision_async(system: str, prompt: str, pil_images: list) -> str:
    """Send a system prompt, instruction and one or more images to GPT-5 Mini.
    Returns the raw text reply (expected to be JSON). Raises on a hard failure."""
    if not OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY not set")
    from emergentintegrations.llm.chat import LlmChat, UserMessage, ImageContent

    chat = LlmChat(
        api_key=OPENAI_API_KEY,
        session_id=f"aidata-{uuid.uuid4().hex}",
        system_message=system or "You are a helpful assistant.",
    ).with_model("openai", VISION_MODEL)

    images = [ImageContent(image_base64=_img_b64(f)) for f in pil_images if f is not None]
    reply = await chat.send_message(UserMessage(text=prompt, file_contents=images))
    return reply or ""


async def generate_text_async(system: str, prompt: str) -> str:
    if not OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY not set")
    from emergentintegrations.llm.chat import LlmChat, UserMessage

    chat = LlmChat(
        api_key=OPENAI_API_KEY,
        session_id=f"aitext-{uuid.uuid4().hex}",
        system_message=system or "You are a helpful assistant.",
    ).with_model("openai", VISION_MODEL)
    reply = await chat.send_message(UserMessage(text=prompt))
    return reply or ""


def health() -> dict:
    return {"configured": bool(OPENAI_API_KEY), "model": VISION_MODEL}
