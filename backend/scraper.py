"""Universal media scraper using yt-dlp.

Given any URL supported by yt-dlp (~1800 sites incl. most tube/adult sites),
lists its media into a selectable grid and downloads chosen items to disk so
the caller can stream them into object storage. A single video URL yields one
item; a channel / model / playlist / tag page yields many. Age-restricted or
login-gated content can be accessed by passing the user's cookies.txt."""
import os
import re
import tempfile
import logging

import requests
import yt_dlp

logger = logging.getLogger(__name__)

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def normalize_url(url: str) -> str:
    return (url or "").strip()


def _cookiefile(cookies_text):
    if not cookies_text or not cookies_text.strip():
        return None
    txt = cookies_text.strip()
    f = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
    if not txt.startswith("# Netscape"):
        f.write("# Netscape HTTP Cookie File\n")
    f.write(txt + "\n")
    f.close()
    return f.name


def _ffmpeg_location():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _entry_thumb(e: dict):
    t = e.get("thumbnail")
    if t:
        return t
    thumbs = e.get("thumbnails") or []
    return thumbs[-1].get("url") if thumbs else None


def _is_video(e: dict) -> bool:
    if e.get("duration"):
        return True
    for f in (e.get("formats") or []):
        if f.get("vcodec") and f.get("vcodec") != "none":
            return True
    ext = (e.get("ext") or "").lower()
    return ext in {"mp4", "webm", "mov", "mkv", "m4v"} and bool(e.get("url"))


def _entry_url(e: dict, source: str):
    return e.get("webpage_url") or e.get("original_url") or e.get("url") or source


def preview(url: str, cookies_text=None, limit: int = 30) -> dict:
    """Return {status, count, source, items[]} where each item is selectable media."""
    url = normalize_url(url)
    if not url.startswith("http"):
        return {"status": "error", "reason": "Enter a full URL starting with http(s)://", "items": []}
    cookiefile = _cookiefile(cookies_text)
    opts = {
        "quiet": True, "skip_download": True, "ignoreerrors": True,
        "noprogress": True, "playlistend": limit, "http_headers": {"User-Agent": _UA},
        "extract_flat": "in_playlist",
    }
    if cookiefile:
        opts["cookiefile"] = cookiefile
    items = []
    try:
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(url, download=False)
        if not info:
            return {"status": "no_data", "reason": "No media found (the page may require login).", "items": []}
        entries = info.get("entries") if isinstance(info, dict) else None
        if entries is None:
            entries = [info]
        idx = 0
        for e in entries:
            if not e:
                idx += 1
                continue
            idx += 1
            items.append({
                "index": idx,                 # 1-based playlist position (import fallback)
                "source": url,                # the page/profile url
                "source_id": str(e.get("id") or f"{url}#{idx}"),
                "webpage_url": _entry_url(e, url),
                "title": (e.get("title") or "").strip()[:200],
                "description": (e.get("description") or "").strip()[:2000],
                "uploader": (e.get("uploader") or e.get("channel") or e.get("uploader_id") or "").strip()[:120],
                "thumbnail": _entry_thumb(e),
                "media_type": "video" if _is_video(e) else "video",  # default to video; tube sites
                "duration": e.get("duration"),
            })
    except Exception as ex:
        logger.error(f"scrape preview failed for {url}: {ex}")
        return {"status": "error", "reason": _friendly_error(str(ex)), "items": []}
    finally:
        if cookiefile:
            try:
                os.remove(cookiefile)
            except OSError:
                pass
    if not items:
        return {"status": "no_data", "reason": "No media found (the page may be protected — try adding cookies).", "items": []}
    return {"status": "ok", "count": len(items), "source": url, "items": items}


def _friendly_error(msg: str) -> str:
    low = msg.lower()
    if "unsupported url" in low:
        return "This site isn't supported by the scraper. Try the direct video page URL."
    if "login" in low or "age" in low or "cookies" in low or "authenticate" in low or "private" in low:
        return "This content requires login. Paste your cookies.txt and try again."
    if "rate" in low or "429" in low:
        return "The site is rate-limiting requests. Wait a bit and retry."
    if "geo" in low or "not available in your" in low:
        return "This content is geo-blocked from the server's region."
    return "Could not scrape this URL. It may be protected, removed, or unsupported."


def _download_image(image_url: str, dest_dir: str):
    r = requests.get(image_url, timeout=120, headers={"User-Agent": _UA})
    r.raise_for_status()
    ext = "jpg"
    ct = r.headers.get("Content-Type", "")
    if "png" in ct:
        ext = "png"
    elif "webp" in ct:
        ext = "webp"
    elif "gif" in ct:
        ext = "gif"
    path = os.path.join(dest_dir, f"img_{abs(hash(image_url))}.{ext}")
    with open(path, "wb") as f:
        f.write(r.content)
    return path, ext


def download_media(item: dict, cookies_text=None, dest_dir=None) -> dict:
    """Download one selected item to disk.
    Returns {path, ext, media_type, title, description, uploader, thumbnail}."""
    dest_dir = dest_dir or tempfile.mkdtemp(prefix="dl_")
    title = item.get("title") or "Imported media"
    description = item.get("description") or ""
    uploader = item.get("uploader") or ""
    thumb = item.get("thumbnail")
    dl_url = item.get("webpage_url") or item.get("source")
    source = item.get("source")
    index = item.get("index")

    cookiefile = _cookiefile(cookies_text)
    outtmpl = os.path.join(dest_dir, "%(playlist_index)s_%(id)s.%(ext)s")
    opts = {
        "quiet": True, "noprogress": True, "ignoreerrors": True,
        "outtmpl": outtmpl, "format": "best[ext=mp4]/mp4/bestvideo+bestaudio/best",
        "merge_output_format": "mp4", "http_headers": {"User-Agent": _UA},
    }
    ff = _ffmpeg_location()
    if ff:
        opts["ffmpeg_location"] = ff
    # Prefer the item's direct page URL; fall back to source page + playlist index.
    target = dl_url
    if not target or target == source:
        target = source
        if index:
            opts["playlist_items"] = str(index)
    if cookiefile:
        opts["cookiefile"] = cookiefile
    try:
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(target, download=True)
        # Pull the freshest metadata from the actual download
        vinfo = info
        if isinstance(info, dict) and info.get("entries"):
            ents = [e for e in info["entries"] if e]
            vinfo = ents[0] if ents else info
        if isinstance(vinfo, dict):
            title = (vinfo.get("title") or title).strip()[:200]
            description = (vinfo.get("description") or description).strip()[:2000]
            uploader = (vinfo.get("uploader") or vinfo.get("channel") or uploader).strip()[:120]
            thumb = vinfo.get("thumbnail") or thumb

        files = [os.path.join(dest_dir, f) for f in os.listdir(dest_dir)]
        files = [f for f in files if os.path.isfile(f) and os.path.getsize(f) > 0]
        if not files:
            if thumb:
                path, ext = _download_image(thumb, dest_dir)
                return {"path": path, "ext": ext, "media_type": "image", "title": title,
                        "description": description, "uploader": uploader, "thumbnail": thumb}
            raise RuntimeError("No downloadable media found for this item")
        path = max(files, key=os.path.getsize)
        ext = os.path.splitext(path)[1].lstrip(".").lower() or "mp4"
        media_type = "image" if ext in {"jpg", "jpeg", "png", "webp", "gif"} else "video"
        return {"path": path, "ext": ext, "media_type": media_type, "title": title,
                "description": description, "uploader": uploader, "thumbnail": thumb}
    finally:
        if cookiefile:
            try:
                os.remove(cookiefile)
            except OSError:
                pass
