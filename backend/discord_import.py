"""Discord channel importer: pull every message from a channel (paginated) and
return its file attachments so the app can archive them (documents -> Stories,
images/videos -> Media library). Uses the Discord REST API with a Bot token
stored server-side in the backend .env (never in code / never returned to clients)."""
import os
import time
import logging

import requests

logger = logging.getLogger(__name__)

API_BASE = "https://discord.com/api/v10"


def _token() -> str:
    tok = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    if not tok:
        raise RuntimeError("DISCORD_BOT_TOKEN is not configured")
    # Bot tokens must be sent as "Bot <token>". Tolerate a value that already has the prefix.
    return tok if tok.lower().startswith("bot ") else f"Bot {tok}"


def _headers() -> dict:
    return {"Authorization": _token(), "User-Agent": "KinkVaultArchive (https://kinkvault, 1.0)"}


def _get(url: str, params: dict = None):
    for attempt in range(5):
        r = requests.get(url, headers=_headers(), params=params, timeout=30)
        if r.status_code == 429:
            retry = float(r.headers.get("Retry-After", r.json().get("retry_after", 1)))
            time.sleep(min(retry + 0.25, 10))
            continue
        r.raise_for_status()
        return r
    r.raise_for_status()
    return r


def check_channel(channel_id: str) -> dict:
    """Validate access + return basic channel info. Raises on auth/permission errors."""
    r = _get(f"{API_BASE}/channels/{channel_id}")
    d = r.json()
    return {"id": d.get("id"), "name": d.get("name"), "type": d.get("type")}


def iter_attachments(channel_id: str, max_messages: int = 100000):
    """Yield attachment dicts {url, filename, content_type, size, message_id} across
    the FULL channel history, oldest-first pagination via the `before` cursor."""
    before = None
    seen = 0
    while seen < max_messages:
        params = {"limit": 100}
        if before:
            params["before"] = before
        batch = _get(f"{API_BASE}/channels/{channel_id}/messages", params).json()
        if not batch:
            break
        for msg in batch:
            for att in msg.get("attachments", []) or []:
                yield {
                    "url": att.get("url"),
                    "filename": att.get("filename") or "file",
                    "content_type": att.get("content_type") or "",
                    "size": att.get("size") or 0,
                    "message_id": msg.get("id"),
                }
        seen += len(batch)
        before = batch[-1]["id"]  # messages are newest-first; page further back
        if len(batch) < 100:
            break


def download(url: str, timeout: int = 120) -> bytes:
    r = requests.get(url, timeout=timeout)
    r.raise_for_status()
    return r.content
