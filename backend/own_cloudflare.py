"""Cloudflare Workers AI vision access using the OWNER'S own Cloudflare account.

Primary engine for AI Data Config (tagging/descriptions). Credentials come from
backend/.env: CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN, CLOUDFLARE_VISION_MODEL.
Images are downscaled to 768px JPEG to keep cost/latency low. The first call to a
Meta model needs a one-time license accept, handled automatically."""
import os
import io
import base64
import logging

import httpx
from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

ACCOUNT_ID = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
API_TOKEN = os.environ.get("CLOUDFLARE_API_TOKEN")
VISION_MODEL = os.environ.get("CLOUDFLARE_VISION_MODEL", "@cf/meta/llama-3.2-11b-vision-instruct")
_licensed = False


def enabled() -> bool:
    return bool(ACCOUNT_ID and API_TOKEN)


def _url() -> str:
    return f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}/ai/run/{VISION_MODEL}"


def _headers() -> dict:
    return {"Authorization": f"Bearer {API_TOKEN}", "Content-Type": "application/json"}


def _data_url(pil_image) -> str:
    img = pil_image.convert("RGB")
    img.thumbnail((768, 768))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("utf-8")


async def _accept_license(client: httpx.AsyncClient):
    global _licensed
    try:
        await client.post(_url(), headers=_headers(), json={"prompt": "agree"}, timeout=30)
    except Exception:
        pass
    _licensed = True


async def generate_vision_async(system: str, prompt: str, pil_images: list) -> str:
    """Send a system prompt, instruction and image(s) to a Workers AI vision model.
    Returns the raw text reply (expected JSON). Raises on a hard failure."""
    if not enabled():
        raise RuntimeError("Cloudflare Workers AI not configured")
    content = [{"type": "text", "text": prompt}]
    for f in pil_images:
        if f is not None:
            content.append({"type": "image_url", "image_url": {"url": _data_url(f)}})
    payload = {
        "messages": [
            {"role": "system", "content": system or "You are a helpful assistant."},
            {"role": "user", "content": content},
        ],
        "max_tokens": 400,
        "temperature": 0.1,
    }
    async with httpx.AsyncClient(timeout=120) as client:
        if not _licensed:
            await _accept_license(client)
        r = await client.post(_url(), headers=_headers(), json=payload)
        if r.status_code >= 400:
            raise RuntimeError(f"Cloudflare AI error ({r.status_code}): {r.text[:200]}")
        env = r.json()
    if not env.get("success", True):
        raise RuntimeError(f"Cloudflare AI request failed: {str(env.get('errors'))[:200]}")
    result = env.get("result", env)
    if isinstance(result, dict):
        return result.get("response") or result.get("output_text") or ""
    return ""


async def generate_text_async(system: str, prompt: str) -> str:
    return await generate_vision_async(system, prompt, [])


def health() -> dict:
    return {"configured": enabled(), "model": VISION_MODEL}
