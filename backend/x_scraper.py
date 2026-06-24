"""X/Twitter media scraper using yt-dlp.

Lists media from an X profile/page URL into a grid, and downloads selected
items to disk so the caller can stream them into object storage. Public
profiles work without auth; private / age-restricted content needs the user's
X session cookies (Netscape cookies.txt format)."""
import os
import re
import tempfile
import logging

import requests
import yt_dlp

logger = logging.getLogger(__name__)

_HANDLE_RE = re.compile(r"^@?[A-Za-z0-9_]{1,15}$")


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if _HANDLE_RE.match(url):
        return f"https://x.com/{url.lstrip('@')}"
    return url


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


def build_cookie_text(auth_token=None, ct0=None):
    """Build a Netscape cookie file body from the two key X session cookies
    (auth_token + ct0). This lets users 'log in' by pasting two short values
    instead of exporting a whole cookies.txt file."""
    auth_token = (auth_token or "").strip().strip('"')
    ct0 = (ct0 or "").strip().strip('"')
    if not auth_token or not ct0:
        return None
    exp = 2000000000  # far-future expiry (~2033)
    lines = ["# Netscape HTTP Cookie File"]
    for domain in (".x.com", ".twitter.com"):
        lines.append(f"{domain}\tTRUE\t/\tTRUE\t{exp}\tauth_token\t{auth_token}")
        lines.append(f"{domain}\tTRUE\t/\tTRUE\t{exp}\tct0\t{ct0}")
    return "\n".join(lines)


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


def preview(url: str, cookies_text=None, limit: int = 30) -> dict:
    """Return {status, count, items[]} where each item is selectable media."""
    url = normalize_url(url)
    if not url.startswith("http"):
        return {"status": "error", "reason": "Enter an X/Twitter URL or @handle.", "items": []}
    cookiefile = _cookiefile(cookies_text)
    opts = {
        "quiet": True, "skip_download": True, "ignoreerrors": True,
        "noprogress": True, "playlistend": limit, "extractor_args": {"twitter": {}},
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
                "index": idx,                 # 1-based playlist position (used for import)
                "source": url,                # the profile/page url
                "source_id": str(e.get("id") or f"{url}#{idx}"),
                "title": (e.get("title") or e.get("description") or "")[:200],
                "thumbnail": _entry_thumb(e),
                "media_type": "video" if _is_video(e) else "image",
                "duration": e.get("duration"),
            })
    except Exception as ex:
        logger.error(f"X preview failed for {url}: {ex}")
        return {"status": "error", "reason": _friendly_error(str(ex)), "items": []}
    finally:
        if cookiefile:
            try:
                os.remove(cookiefile)
            except OSError:
                pass
    if not items:
        return {"status": "no_data", "reason": "No media found (the account may be protected — try adding your X cookies).", "items": []}
    return {"status": "ok", "count": len(items), "source": url, "items": items}


def _friendly_error(msg: str) -> str:
    low = msg.lower()
    if "login" in low or "nsfw" in low or "age" in low or "cookies" in low or "authenticate" in low:
        return "This content requires login. Paste your X cookies (cookies.txt) and try again."
    if "unsupported url" in low:
        return "Unsupported URL. Use an X profile URL, a tweet URL, or an @handle."
    if "rate" in low or "429" in low:
        return "X is rate-limiting requests. Wait a bit and retry."
    return "Could not scrape this URL. It may be protected or unavailable."


_IMG_HOST = ("pbs.twimg.com", "ton.twimg.com")


def _download_image(image_url: str, dest_dir: str):
    """Download a still image at the highest available quality."""
    url = image_url
    if any(h in url for h in _IMG_HOST):
        base = url.split("?")[0]
        fmt = "jpg"
        m = re.search(r"format=(\w+)", url)
        if m:
            fmt = m.group(1)
        url = f"{base}?format={fmt}&name=orig"
    r = requests.get(url, timeout=120, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    ext = "jpg"
    ct = r.headers.get("Content-Type", "")
    if "png" in ct:
        ext = "png"
    elif "webp" in ct:
        ext = "webp"
    path = os.path.join(dest_dir, f"img_{abs(hash(image_url))}.{ext}")
    with open(path, "wb") as f:
        f.write(r.content)
    return path, ext


def download_media(item: dict, cookies_text=None, dest_dir=None) -> dict:
    """Download one selected item to disk by its playlist index.
    Returns {path, ext, media_type, title, thumbnail}."""
    dest_dir = dest_dir or tempfile.mkdtemp(prefix="xdl_")
    media_type = item.get("media_type", "video")
    title = item.get("title") or "Imported from X"
    thumb = item.get("thumbnail")
    source = item.get("source")
    index = item.get("index")

    # Still images: pull the original-quality file directly when we have a CDN url.
    if media_type == "image" and thumb and any(h in thumb for h in _IMG_HOST):
        path, ext = _download_image(thumb, dest_dir)
        return {"path": path, "ext": ext, "media_type": "image", "title": title, "thumbnail": thumb}

    cookiefile = _cookiefile(cookies_text)
    outtmpl = os.path.join(dest_dir, "%(playlist_index)s_%(id)s.%(ext)s")
    opts = {
        "quiet": True, "noprogress": True, "ignoreerrors": True,
        "outtmpl": outtmpl, "format": "best[ext=mp4]/mp4/best",
    }
    try:
        import imageio_ffmpeg
        opts["ffmpeg_location"] = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass
    if index:
        opts["playlist_items"] = str(index)
    if cookiefile:
        opts["cookiefile"] = cookiefile
    try:
        with yt_dlp.YoutubeDL(opts) as y:
            y.extract_info(source, download=True)
        files = [os.path.join(dest_dir, f) for f in os.listdir(dest_dir)]
        files = [f for f in files if os.path.isfile(f) and os.path.getsize(f) > 0]
        if not files:
            # fallback: still image from thumbnail if available
            if thumb and any(h in thumb for h in _IMG_HOST):
                path, ext = _download_image(thumb, dest_dir)
                return {"path": path, "ext": ext, "media_type": "image", "title": title, "thumbnail": thumb}
            raise RuntimeError("No downloadable media found for this item")
        path = max(files, key=os.path.getsize)
        ext = os.path.splitext(path)[1].lstrip(".").lower() or "mp4"
        return {"path": path, "ext": ext, "media_type": "video", "title": title, "thumbnail": thumb}
    finally:
        if cookiefile:
            try:
                os.remove(cookiefile)
            except OSError:
                pass
