"""Import media from a PUBLIC ('anyone with the link') Google Drive folder.

Uses the Drive API v3 with a server-side API key only (no per-user OAuth) —
which works for publicly-shared folders. Lists media (images/videos),
recurses into subfolders, and streams file bytes to disk for object storage."""
import os
import re
import logging
import time

import requests

logger = logging.getLogger(__name__)

DRIVE_FILES = "https://www.googleapis.com/drive/v3/files"

_EXT_BY_MIME = {
    "image/jpeg": "jpg", "image/jpg": "jpg", "image/png": "png", "image/webp": "webp",
    "image/gif": "gif", "image/heic": "heic", "image/heif": "heif",
    "video/mp4": "mp4", "video/quicktime": "mov", "video/webm": "webm",
    "video/x-matroska": "mkv", "video/x-msvideo": "avi", "video/mpeg": "mpeg",
}


def parse_folder_id(url: str):
    url = (url or "").strip()
    m = re.search(r"/folders/([A-Za-z0-9_-]+)", url)
    if m:
        return m.group(1)
    m = re.search(r"[?&]id=([A-Za-z0-9_-]+)", url)
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{15,}", url):
        return url
    return None


def _ext_for(name: str, mime: str) -> str:
    if name and "." in name:
        ext = name.rsplit(".", 1)[-1].lower()
        if 1 <= len(ext) <= 5 and ext.isalnum():
            return ext
    return _EXT_BY_MIME.get(mime, "bin")


def _friendly(status: int, body: str) -> str:
    low = (body or "").lower()
    if status == 403 or "insufficient" in low or "not have permission" in low:
        return "Can't access this folder. Make sure it's shared as 'Anyone with the link'."
    if status == 404 or "not found" in low:
        return "Folder not found. Double-check the link."
    if status in (400,) and "api key not valid" in low:
        return "Google Drive isn't configured correctly (invalid API key)."
    if status == 429 or "rate" in low or "quota" in low:
        return "Google Drive is rate-limiting requests. Try again shortly."
    return "Couldn't read this Drive folder. Ensure the link is a public folder."


def _list_children(folder_id: str, api_key: str) -> list:
    files, page_token = [], None
    while True:
        params = {
            "q": f"'{folder_id}' in parents and trashed=false",
            "key": api_key,
            "fields": "nextPageToken, files(id,name,mimeType,size,thumbnailLink)",
            "pageSize": 1000,
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }
        if page_token:
            params["pageToken"] = page_token
        r = requests.get(DRIVE_FILES, params=params, timeout=60)
        if r.status_code != 200:
            raise RuntimeError(f"{r.status_code}:{r.text[:300]}")
        data = r.json()
        files.extend(data.get("files", []))
        page_token = data.get("nextPageToken")
        if not page_token:
            break
    return files


def list_media_files(folder_url: str, api_key: str, recursive: bool = True, cap: int = 500) -> dict:
    folder_id = parse_folder_id(folder_url)
    if not folder_id:
        return {"status": "error", "reason": "Couldn't find a folder ID in that link. Paste a Google Drive folder URL.", "items": []}
    items, seen, stack = [], set(), [folder_id]
    try:
        while stack and len(items) < cap:
            fid = stack.pop()
            if fid in seen:
                continue
            seen.add(fid)
            for f in _list_children(fid, api_key):
                mt = f.get("mimeType", "")
                if mt == "application/vnd.google-apps.folder":
                    if recursive:
                        stack.append(f["id"])
                    continue
                if mt.startswith("image/") or mt.startswith("video/"):
                    items.append({
                        "file_id": f["id"],
                        "name": f.get("name", "Untitled"),
                        "mime_type": mt,
                        "media_type": "video" if mt.startswith("video/") else "image",
                        "thumbnail": f.get("thumbnailLink"),
                        "size": int(f["size"]) if f.get("size") else None,
                    })
                    if len(items) >= cap:
                        break
    except Exception as e:
        msg = str(e)
        status = 0
        m = re.match(r"^(\d+):", msg)
        if m:
            status = int(m.group(1))
        logger.error(f"Drive list failed for {folder_id}: {msg}")
        return {"status": "error", "reason": _friendly(status, msg), "items": []}
    if not items:
        return {"status": "no_data", "reason": "No photos or videos found in that folder.", "items": []}
    return {"status": "ok", "count": len(items), "source": folder_id, "items": items}


def download_file(item: dict, api_key: str, dest_dir: str, progress=None) -> dict:
    """Stream a Drive file to disk. Returns {path, ext, media_type, title}.
    `progress(downloaded, total)` is called periodically if provided."""
    file_id = item["file_id"]
    name = item.get("name") or "Drive media"
    mime = item.get("mime_type", "")
    ext = _ext_for(name, mime)
    path = os.path.join(dest_dir, f"{file_id}.{ext}")
    params = {"alt": "media", "key": api_key, "supportsAllDrives": "true", "acknowledgeAbuse": "true"}
    with requests.get(f"{DRIVE_FILES}/{file_id}", params=params, stream=True, timeout=1800) as r:
        if r.status_code != 200:
            raise RuntimeError(f"download {r.status_code}: {r.text[:200]}")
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
