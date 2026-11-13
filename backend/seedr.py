"""Import media from the owner's Seedr.cc account.

Uses the stable Seedr V1 REST API with HTTP basic auth (account email +
password). Lists folders/files, resolves temporary direct-download URLs and
streams file bytes to disk for object storage. Mirrors gdrive.py."""
import os
import logging
import time

import requests

logger = logging.getLogger(__name__)

BASE = "https://www.seedr.cc/rest"

_IMAGE_EXT = {"jpg", "jpeg", "png", "webp", "gif", "heic", "heif", "bmp", "tiff"}
_VIDEO_EXT = {"mp4", "mov", "webm", "mkv", "avi", "mpeg", "mpg", "m4v", "wmv", "flv", "ts"}


def enabled() -> bool:
    return bool(os.environ.get("SEEDR_EMAIL") and os.environ.get("SEEDR_PASSWORD"))


def _auth():
    return (os.environ.get("SEEDR_EMAIL"), os.environ.get("SEEDR_PASSWORD"))


def media_type_for(name: str):
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext in _IMAGE_EXT:
        return "image"
    if ext in _VIDEO_EXT:
        return "video"
    return None


def _friendly(status: int, body: str) -> str:
    low = (body or "").lower()
    if status in (401, 403) or "unauthor" in low or "invalid" in low:
        return "Seedr login failed. Check the email and password in Settings (Google-only accounts need a Seedr password set)."
    if status == 404 or "not found" in low:
        return "That Seedr folder no longer exists."
    if status == 429 or "rate" in low:
        return "Seedr is rate-limiting requests. Try again shortly."
    return "Couldn't reach Seedr. Try again in a moment."


def list_folder(folder_id=None) -> dict:
    """Return {folder_id, name, parent, folders:[{id,name}], files:[{file_id,name,size,media_type}]}."""
    url = f"{BASE}/folder" if not folder_id else f"{BASE}/folder/{folder_id}"
    r = requests.get(url, auth=_auth(), timeout=30)
    if r.status_code != 200:
        raise RuntimeError(_friendly(r.status_code, r.text))
    data = r.json()
    def _base(v):
        s = str(v or "").rstrip("/")
        return s.split("/")[-1] if s else ""
    folders = [{"id": str(f.get("id")), "name": _base(f.get("name") or f.get("path")) or "Folder",
                "size": f.get("size")} for f in (data.get("folders") or [])]
    files = []
    for f in (data.get("files") or []):
        name = _base(f.get("name") or f.get("path")) or "Seedr file"
        mt = media_type_for(name)
        if not mt:
            continue
        files.append({"file_id": str(f.get("folder_file_id") or f.get("id")),
                      "name": name, "size": f.get("size"), "media_type": mt})
    return {"folder_id": str(folder_id) if folder_id else None,
            "name": _base(data.get("name") or data.get("path")) or "Seedr",
            "parent": data.get("parent"), "folders": folders, "files": files}


def collect_folder_media(folder_id, _depth: int = 0) -> list:
    """Recursively gather every photo/video inside a folder (and its subfolders)."""
    if _depth > 8:
        return []
    node = list_folder(folder_id)
    out = list(node["files"])
    for sub in node["folders"]:
        try:
            out += collect_folder_media(sub["id"], _depth + 1)
        except Exception as e:
            logger.warning(f"Seedr subfolder {sub.get('id')} skipped: {e}")
    return out


def download_file(item: dict, dest_dir: str, progress=None) -> dict:
    """Stream a Seedr file to disk via its temporary direct URL (follows redirects)."""
    file_id = item["file_id"]
    name = item.get("name") or "Seedr file"
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else "bin"
    path = os.path.join(dest_dir, f"{file_id}.{ext}")
    with requests.get(f"{BASE}/file/{file_id}", auth=_auth(), stream=True,
                      allow_redirects=True, timeout=1800) as r:
        if r.status_code != 200:
            raise RuntimeError(_friendly(r.status_code, r.text[:200]))
        total = int(r.headers.get("Content-Length") or 0) or int(item.get("size") or 0)
        done = 0
        last = 0.0
        with open(path, "wb") as fp:
            for chunk in r.iter_content(1024 * 1024):
                if chunk:
                    fp.write(chunk)
                    done += len(chunk)
                    if progress:
                        now = time.time()
                        if now - last > 0.7:
                            last = now
                            try:
                                progress(done, total)
                            except Exception:
                                pass
    if os.path.getsize(path) == 0:
        raise RuntimeError("Downloaded 0 bytes")
    title = name.rsplit(".", 1)[0] if "." in name else name
    return {"path": path, "ext": ext, "media_type": item.get("media_type", "image"), "title": title[:200]}
