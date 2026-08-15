"""Universal media scraper using yt-dlp.

Given any URL supported by yt-dlp (~1800 sites incl. most tube/adult sites),
lists its media into a selectable grid and downloads chosen items to disk so
the caller can stream them into object storage. A single video URL yields one
item; a channel / model / playlist / tag page yields many. Age-restricted or
login-gated content can be accessed by passing the user's cookies.txt."""
import os
import uuid
import re
import tempfile
import logging

import requests
import yt_dlp

from ssrf_guard import assert_public_url, is_public_url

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


_XH_HOSTS = ("xhamster", "xhday", "xhvid", "xhms")
_XH_VIDEO_RE = re.compile(r"xhamster[^/\"'\s]*/(?:videos|movies)/", re.I)


def _is_xhamster(url: str) -> bool:
    from urllib.parse import urlparse
    host = urlparse(url).netloc.lower()
    return any(h in host for h in _XH_HOSTS)


def _yt_supports_xh(url: str) -> bool:
    """True if yt-dlp already has a dedicated extractor (video / user / creator)."""
    try:
        from yt_dlp.extractor.xhamster import XHamsterIE, XHamsterUserIE
        return bool(XHamsterIE.suitable(url) or XHamsterUserIE.suitable(url))
    except Exception:
        return False


def scrape_listing(url: str, cookies_text=None, limit: int = 60) -> dict:
    """Scrape a tube LISTING page (xHamster channel / category / tag / gay section)
    for individual video links, which yt-dlp CAN then download one-by-one.
    Handles simple pagination and returns items in the same shape as preview()."""
    import requests
    import time as _t
    from bs4 import BeautifulSoup
    from urllib.parse import urljoin, urlparse

    headers = {
        "User-Agent": _UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": f"https://{urlparse(url).netloc}/",
    }
    cookies = _scan_cookies(cookies_text)

    def _fetch(u):
        for attempt in range(3):
            try:
                r = requests.get(u, headers=headers, cookies=cookies, timeout=25, allow_redirects=True)
                if r.status_code == 429:
                    _t.sleep(2 + attempt * 2)
                    continue
                r.raise_for_status()
                return r.text, None
            except Exception as ex:
                if "429" in str(ex):
                    _t.sleep(2 + attempt * 2)
                    continue
                return None, ex
        return None, "429"

    seen, order, page_title = {}, [], ""
    pages = min(10, max(1, (limit // 30) + 1))
    base = url.rstrip("/")
    page_urls = [url] + ([f"{url}&page={n}" for n in range(2, pages + 1)] if "?" in url
                         else [f"{base}/{n}" for n in range(2, pages + 1)])

    for pi, purl in enumerate(page_urls):
        if len(order) >= limit:
            break
        html, err = _fetch(purl)
        if html is None:
            if not order:
                reason = ("xHamster blocks automated/server-side access with a Cloudflare "
                          "\u201cJust a moment\u2026\u201d challenge (HTTP 429) that can't be solved from "
                          "a server. It works from your own computer \u2014 download there with yt-dlp "
                          "(--cookies-from-browser) and upload the files here."
                          if str(err) == "429" else f"Couldn't load the page ({err}).")
                return {"status": "error", "reason": reason, "items": []}
            break
        soup = BeautifulSoup(html, "html.parser")
        if pi == 0 and soup.title and soup.title.string:
            page_title = soup.title.string.strip()
        for a in soup.find_all("a", href=True):
            absu = urljoin(purl, a["href"])
            if not _XH_VIDEO_RE.search(absu):
                continue
            absu = absu.split("?")[0].split("#")[0]
            if absu in seen:
                continue
            img = a.find("img")
            thumb = title = None
            if img:
                thumb = img.get("src") or img.get("data-src") or img.get("data-thumb") or img.get("data-poster")
                title = (img.get("alt") or "").strip()
            if not title:
                title = (a.get("title") or a.get_text(" ", strip=True) or "").strip()
            if not title:
                slug = absu.rstrip("/").rsplit("/", 1)[-1]
                title = re.sub(r"[-_]+", " ", re.sub(r"-?[\dA-Za-z]{5,}$", "", slug)).strip()
            seen[absu] = True
            order.append({"url": absu, "title": (title or "video")[:200], "thumb": thumb})
            if len(order) >= limit:
                break
        # if a paginated page yielded nothing new, stop early
        if pi > 0 and all(v["url"] in seen for v in []):
            pass

    if not order:
        return {"status": "no_data",
                "reason": "No videos found on this page. If it's members-only, cookies may be required.",
                "items": []}
    items = []
    for i, v in enumerate(order[:limit], 1):
        items.append({
            "index": i, "source": url, "source_id": v["url"], "webpage_url": v["url"],
            "title": v["title"], "description": "", "uploader": "",
            "thumbnail": v["thumb"], "media_type": "video", "duration": None,
        })
    clean_title = re.sub(r"\s*[-|].*$", "", page_title).strip()[:120] if page_title else ""
    return {"status": "ok", "count": len(items), "source": url,
            "source_title": clean_title, "is_playlist": len(items) > 1, "items": items}


def preview(url: str, cookies_text=None, limit: int = 30, username=None, password=None) -> dict:
    """Return {status, count, source, items[]} where each item is selectable media."""
    url = normalize_url(url)
    if not url.startswith("http"):
        return {"status": "error", "reason": "Enter a full URL starting with http(s)://", "items": []}
    if not is_public_url(url):
        return {"status": "error", "reason": "That URL isn't allowed (it points to a private/internal address).", "items": []}
    # xHamster listing pages (channels / categories / tags / gay sections) aren't handled by
    # yt-dlp's extractors — scrape the individual video links ourselves, then yt-dlp downloads each.
    if _is_xhamster(url) and not _yt_supports_xh(url):
        return scrape_listing(url, cookies_text, limit)
    cookiefile = _cookiefile(cookies_text)
    opts = {
        "quiet": True, "skip_download": True, "ignoreerrors": True,
        "noprogress": True, "playlistend": limit, "http_headers": {"User-Agent": _UA},
        "extract_flat": "in_playlist",
        "socket_timeout": 30, "retries": 2, "extractor_retries": 1,
    }
    if cookiefile:
        opts["cookiefile"] = cookiefile
    if username:
        opts["username"] = username
    if password:
        opts["password"] = password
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
    return {"status": "ok", "count": len(items), "source": url,
            "source_title": (info.get("title") or "").strip()[:120] if isinstance(info, dict) else "",
            "is_playlist": len(items) > 1,
            "items": items}


def _friendly_error(msg: str) -> str:
    low = msg.lower()
    if "unsupported url" in low:
        return "This site isn't supported by the scraper. Try the direct video page URL."
    if "login" in low or "age" in low or "cookies" in low or "authenticate" in low or "private" in low:
        return "This content requires login. Enter the site's username & password (or paste cookies) and try again."
    if "password is incorrect" in low or "invalid" in low and "login" in low or "wrong password" in low or "unable to log" in low:
        return "The site login failed — double-check the username & password. (Note: yt-dlp can only log into a subset of sites.)"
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


def download_media(item: dict, cookies_text=None, dest_dir=None, username=None, password=None) -> dict:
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
        "socket_timeout": 30, "retries": 2, "fragment_retries": 2, "extractor_retries": 1,
    }
    ff = _ffmpeg_location()
    if ff:
        opts["ffmpeg_location"] = ff
    if username:
        opts["username"] = username
    if password:
        opts["password"] = password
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


# --- Generic HTML page scanner: list all images/videos on a page, and direct download ---
import re as _re_scan
from urllib.parse import urljoin as _urljoin, urlparse as _urlparse

_SCAN_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
_IMG_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif")
_VID_EXT = (".mp4", ".webm", ".mov", ".m4v", ".mkv", ".avi", ".wmv", ".flv", ".ts")
_CT_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp",
           "image/avif": "avif", "video/mp4": "mp4", "video/webm": "webm", "video/quicktime": "mov",
           "video/x-msvideo": "avi", "video/x-ms-wmv": "wmv", "image/bmp": "bmp"}


def _scan_cookies(cookies_text):
    d = {}
    if not cookies_text or not cookies_text.strip():
        return d
    t = cookies_text.strip()
    if "\t" in t or t.lower().startswith("# netscape"):
        for line in t.splitlines():
            if line.startswith("#") or not line.strip():
                continue
            p = line.split("\t")
            if len(p) >= 7:
                d[p[5]] = p[6]
    else:
        for pair in t.split(";"):
            if "=" in pair:
                k, v = pair.split("=", 1)
                d[k.strip()] = v.strip()
    return d


def scan_page(url, cookies_text=None, limit=100):
    """Fetch an HTML page and return every image/video URL found on it."""
    import requests
    try:
        assert_public_url(url)
    except Exception as ex:
        return {"status": "error", "reason": str(ex), "items": []}
    headers = {"User-Agent": _SCAN_UA, "Accept": "text/html,application/xhtml+xml,*/*", "Referer": url}
    try:
        r = requests.get(url, headers=headers, cookies=_scan_cookies(cookies_text), timeout=25, allow_redirects=True)
        r.raise_for_status()
    except Exception as ex:
        return {"status": "error", "reason": f"Couldn't load the page ({ex}). If it needs a login, add your cookies.", "items": []}
    return parse_media_from_html(r.text, url, limit)


def parse_media_from_html(html, base_url, limit=200):
    """Extract every image/video URL from a block of HTML (used by the page
    scanner AND the live remote browser). base_url resolves relative links."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html or "", "html.parser")
    found = {}

    def add(u, typ):
        if not u:
            return
        u = u.strip()
        if not u or u.startswith("data:"):
            return
        absu = _urljoin(base_url, u)
        if not absu.startswith("http"):
            return
        low = absu.lower().split("?")[0]
        if low.endswith(".svg"):
            return
        if any(x in absu.lower() for x in ("sprite", "favicon", "/emoji", "spacer", "1x1", "pixel.gif")):
            return
        found.setdefault(absu, typ)

    for img in soup.find_all("img"):
        add(img.get("src") or img.get("data-src") or img.get("data-original") or img.get("data-lazy-src"), "image")
        if img.get("srcset"):
            cands = [s.strip().split(" ")[0] for s in img["srcset"].split(",") if s.strip()]
            if cands:
                add(cands[-1], "image")
    for v in soup.find_all("video"):
        add(v.get("src"), "video")
        add(v.get("poster"), "image")
        for src in v.find_all("source"):
            add(src.get("src"), "video")
    for s in soup.find_all("source"):
        ss = s.get("src") or s.get("srcset")
        if ss:
            cand = ss.split(",")[-1].strip().split(" ")[0]
            t = "video" if (s.get("type", "").startswith("video") or cand.lower().split("?")[0].endswith(_VID_EXT)) else "image"
            add(cand, t)
    for a in soup.find_all("a", href=True):
        low = a["href"].lower().split("?")[0]
        if low.endswith(_IMG_EXT):
            add(a["href"], "image")
        elif low.endswith(_VID_EXT):
            add(a["href"], "video")
    for m in soup.find_all("meta"):
        prop = (m.get("property") or m.get("name") or "").lower()
        if prop in ("og:image", "twitter:image", "og:image:secure_url"):
            add(m.get("content"), "image")
        if prop in ("og:video", "og:video:url", "og:video:secure_url", "twitter:player:stream"):
            add(m.get("content"), "video")

    items = []
    for u, typ in found.items():
        low = u.lower().split("?")[0]
        if low.endswith(_VID_EXT):
            typ = "video"
        elif low.endswith(_IMG_EXT):
            typ = "image"
        name = _urlparse(u).path.rsplit("/", 1)[-1] or u
        items.append({"url": u, "type": typ, "thumb": u if typ == "image" else None, "name": name[:80]})
        if len(items) >= limit:
            break
    title = (soup.title.string.strip() if soup.title and soup.title.string else _urlparse(base_url).netloc)
    return {"status": "ok" if items else "no_data",
            "reason": "" if items else "No images or videos found on this page.",
            "count": len(items), "page_title": title, "items": items}


# --- Parse a saved .html webpage file for downloadable video links ---
# Matches typical video-page URL patterns across tube/adult/video sites.
_VIDEO_PAGE_RE = _re_scan.compile(
    r"(?:/(?:videos?|watch|view_video|view|movies?|embed|player|clip|clips|scene|scenes|media|v|e|video)(?:/|\.php|\?)"
    r"|[?&]v=|/-?\d{4,}/?$)", _re_scan.I)
_SKIP_EXT = (".css", ".js", ".json", ".xml", ".woff", ".woff2", ".ttf", ".eot", ".ico",
             ".svg", ".map", ".txt", ".rss", ".pdf")


def parse_video_links_from_html(html, limit=300):
    """Extract likely VIDEO links from a saved .html webpage.
    Returns direct media files (.mp4 etc.), known video-page URLs and player
    embeds so the yt-dlp pipeline can download each. Ignores nav/junk links."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html or "", "html.parser")
    found = {}  # absolute url -> {title}

    def add(u, title=None):
        if not u or len(found) >= limit:
            return
        u = u.strip()
        low = u.lower()
        if not low.startswith("http") or low.startswith("javascript:") or low.startswith("mailto:"):
            return
        clean = u.split("#")[0]
        base = clean.split("?")[0].lower()
        if base.endswith(_SKIP_EXT) or base.endswith(_IMG_EXT):
            return
        is_direct = base.endswith(_VID_EXT)
        if not (is_direct or _VIDEO_PAGE_RE.search(clean)):
            return
        if clean not in found:
            found[clean] = {"title": (title or "").strip()[:200]}

    # direct <video>/<source> media
    for v in soup.find_all("video"):
        add(v.get("src"))
        for src in v.find_all("source"):
            add(src.get("src"))
    for s in soup.find_all("source"):
        add(s.get("src"))
    # player embeds
    for f in soup.find_all("iframe"):
        add(f.get("src"))
    # og:video meta
    for m in soup.find_all("meta"):
        prop = (m.get("property") or m.get("name") or "").lower()
        if prop in ("og:video", "og:video:url", "og:video:secure_url", "twitter:player:stream", "twitter:player"):
            add(m.get("content"))
    # anchor links to video pages / direct files
    for a in soup.find_all("a", href=True):
        img = a.find("img")
        title = (a.get("title") or (img.get("alt") if img else "") or a.get_text(" ", strip=True) or "").strip()
        add(a["href"], title)

    items = []
    for i, (u, meta) in enumerate(found.items(), 1):
        title = meta["title"]
        if not title:
            slug = _urlparse(u).path.rstrip("/").rsplit("/", 1)[-1] or _urlparse(u).netloc
            title = _re_scan.sub(r"[-_]+", " ", slug).strip()
        items.append({
            "index": i, "source": u, "source_id": u, "webpage_url": u,
            "title": (title or "video")[:200], "description": "", "uploader": "",
            "thumbnail": None, "media_type": "video", "duration": None,
        })
    return {"status": "ok" if items else "no_data",
            "reason": "" if items else "No video links found in this HTML file.",
            "count": len(items), "items": items}


def download_url(url, cookies_text, tmpdir):
    """Download a single direct media URL into tmpdir. Returns {path, ext, media_type}."""
    import requests
    assert_public_url(url)
    headers = {"User-Agent": _SCAN_UA, "Referer": url}
    with requests.get(url, headers=headers, cookies=_scan_cookies(cookies_text), timeout=90, stream=True, allow_redirects=True) as r:
        r.raise_for_status()
        name = _urlparse(url).path.rsplit("/", 1)[-1]
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if not ext or len(ext) > 5 or not ext.isalnum():
            ct = r.headers.get("content-type", "").split(";")[0].strip().lower()
            ext = _CT_EXT.get(ct, "jpg")
        mtype = "video" if ext in [e.lstrip(".") for e in _VID_EXT] else "image"
        out = os.path.join(tmpdir, f"{uuid.uuid4().hex}.{ext}")
        with open(out, "wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 256):
                if chunk:
                    f.write(chunk)
    return {"path": out, "ext": ext, "media_type": mtype}
