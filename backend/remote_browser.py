"""Interactive remote browser sessions.

Runs a real headless Chromium on the server, one page per session, and exposes
simple primitives (navigate / click / type / key / scroll / screenshot / scan)
so the frontend can stream the page as JPEG frames and forward the user's input.
The user signs in inside this server-side browser (its cookies live here), then
"Grab media" scans the authenticated page for images/videos to import.
"""
import asyncio
import base64
import time
import uuid
import logging
import os
import sys
import subprocess
import tempfile


def _resolve_browsers_path():
    """Pick a browsers dir. Preview provisions /pw-browsers; production has no such
    mount and the deploy build never runs `playwright install`, so fall back to a
    writable dir where we can install Chromium at runtime."""
    p = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if p:
        return p
    if os.path.isdir("/pw-browsers"):
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = "/pw-browsers"
        return "/pw-browsers"
    for cand in ("/app/backend/.playwright", os.path.join(tempfile.gettempdir(), "pw-browsers")):
        try:
            os.makedirs(cand, exist_ok=True)
            testf = os.path.join(cand, ".w")
            with open(testf, "w") as f:
                f.write("1")
            os.remove(testf)
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = cand
            return cand
        except Exception:
            continue
    return None


_BROWSERS_PATH = _resolve_browsers_path()

from playwright.async_api import async_playwright

logger = logging.getLogger(__name__)

VIEWPORT = {"width": 1280, "height": 800}
IDLE_TIMEOUT = 8 * 60           # close sessions idle > 8 min (lighter on prod)
MAX_SESSIONS = 3                # cap concurrent live browsers (memory-friendly)
_LAUNCH_ARGS = [
    "--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu",
    "--disable-blink-features=AutomationControlled", "--disable-extensions",
    "--disable-background-networking", "--mute-audio", "--no-first-run",
]
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

_pw = None
_browser = None
_sessions = {}                  # session_id -> dict(context, page, lock, owner, last)
_launch_lock = asyncio.Lock()
_install_done = False


def _install_browser():
    """Download a browser binary at runtime (production self-heal). Prefer the
    lightweight headless shell; fall back to full chromium. Best-effort."""
    for target in ("chromium-headless-shell", "chromium"):
        try:
            logger.info(f"Installing Playwright browser '{target}' into {_BROWSERS_PATH} …")
            subprocess.run([sys.executable, "-m", "playwright", "install", target],
                           check=True, timeout=900,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            logger.info(f"Playwright '{target}' installed")
            return True
        except Exception as e:
            logger.error(f"playwright install {target} failed: {e}")
    return False


def prewarm():
    """Called at app startup (in a background thread) so the first user doesn't
    wait for the download. Installs the browser only if it can't launch already."""
    global _install_done
    if _install_done:
        return
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True, args=_LAUNCH_ARGS)
            b.close()
        _install_done = True
        logger.info("Remote browser prewarm OK (Chromium already available)")
    except Exception as e:
        logger.warning(f"Chromium not launchable ({e}); attempting runtime install…")
        if _install_browser():
            _install_done = True


async def _ensure_browser():
    global _pw, _browser
    async with _launch_lock:
        if _browser is not None and _browser.is_connected():
            return _browser
        if _pw is None:
            _pw = await async_playwright().start()
        try:
            _browser = await _pw.chromium.launch(headless=True, args=_LAUNCH_ARGS)
        except Exception as e:
            msg = str(e)
            if "Executable doesn't exist" in msg or "playwright install" in msg.lower():
                logger.warning("Chromium binary missing; installing at runtime…")
                await asyncio.get_event_loop().run_in_executor(None, _install_browser)
                _browser = await _pw.chromium.launch(headless=True, args=_LAUNCH_ARGS)
            else:
                raise
        logger.info("Remote browser Chromium launched")
        return _browser


def _sess(session_id):
    s = _sessions.get(session_id)
    if not s:
        raise KeyError("session_not_found")
    s["last"] = time.time()
    return s


async def _reap_idle():
    now = time.time()
    for sid in list(_sessions.keys()):
        s = _sessions.get(sid)
        if s and now - s["last"] > IDLE_TIMEOUT:
            await stop_session(sid)


async def start_session(owner_id, start_url="https://www.google.com"):
    await _reap_idle()
    from ssrf_guard import is_public_url
    if not is_public_url(start_url):
        start_url = "https://www.google.com"
    if len(_sessions) >= MAX_SESSIONS:
        # evict the oldest
        oldest = min(_sessions, key=lambda k: _sessions[k]["last"])
        await stop_session(oldest)
    browser = await _ensure_browser()
    context = await browser.new_context(
        viewport=VIEWPORT, user_agent=_UA, locale="en-US",
        ignore_https_errors=True,
    )
    page = await context.new_page()
    sid = uuid.uuid4().hex
    _sessions[sid] = {"context": context, "page": page, "lock": asyncio.Lock(),
                      "owner": str(owner_id), "last": time.time()}
    try:
        await page.goto(start_url, wait_until="domcontentloaded", timeout=25000)
    except Exception:
        pass
    return sid


async def stop_session(session_id):
    s = _sessions.pop(session_id, None)
    if not s:
        return
    try:
        await s["context"].close()
    except Exception:
        pass


async def screenshot(session_id):
    s = _sess(session_id)
    page = s["page"]
    async with s["lock"]:
        try:
            img = await page.screenshot(type="jpeg", quality=55, timeout=15000)
        except Exception as ex:
            logger.warning(f"screenshot failed: {ex}")
            img = b""
        url = page.url
        try:
            title = await page.title()
        except Exception:
            title = ""
    return {"image": base64.b64encode(img).decode() if img else "",
            "url": url, "title": title,
            "width": VIEWPORT["width"], "height": VIEWPORT["height"]}


async def navigate(session_id, url):
    s = _sess(session_id)
    if not url.startswith("http"):
        url = "https://" + url
    from ssrf_guard import assert_public_url
    assert_public_url(url)
    async with s["lock"]:
        try:
            await s["page"].goto(url, wait_until="domcontentloaded", timeout=30000)
        except Exception as ex:
            logger.info(f"navigate soft-fail {url}: {ex}")
    return await screenshot(session_id)


async def go_back(session_id):
    s = _sess(session_id)
    async with s["lock"]:
        try:
            await s["page"].go_back(wait_until="domcontentloaded", timeout=20000)
        except Exception:
            pass
    return await screenshot(session_id)


async def go_forward(session_id):
    s = _sess(session_id)
    async with s["lock"]:
        try:
            await s["page"].go_forward(wait_until="domcontentloaded", timeout=20000)
        except Exception:
            pass
    return await screenshot(session_id)


async def reload(session_id):
    s = _sess(session_id)
    async with s["lock"]:
        try:
            await s["page"].reload(wait_until="domcontentloaded", timeout=25000)
        except Exception:
            pass
    return await screenshot(session_id)


async def click(session_id, x, y):
    s = _sess(session_id)
    async with s["lock"]:
        try:
            await s["page"].mouse.click(float(x), float(y))
            await s["page"].wait_for_timeout(120)
        except Exception as ex:
            logger.info(f"click fail: {ex}")


async def scroll(session_id, dy):
    s = _sess(session_id)
    async with s["lock"]:
        try:
            await s["page"].mouse.wheel(0, float(dy))
            await s["page"].wait_for_timeout(80)
        except Exception:
            pass


async def type_text(session_id, text):
    s = _sess(session_id)
    async with s["lock"]:
        try:
            await s["page"].keyboard.type(text, delay=10)
        except Exception:
            pass


async def press_key(session_id, key):
    s = _sess(session_id)
    async with s["lock"]:
        try:
            await s["page"].keyboard.press(key)
            await s["page"].wait_for_timeout(80)
        except Exception:
            pass


async def scan_media(session_id, limit=200):
    """Extract every image/video on the CURRENT authenticated page."""
    import scraper
    s = _sess(session_id)
    async with s["lock"]:
        try:
            html = await s["page"].content()
        except Exception as ex:
            return {"status": "error", "reason": f"Couldn't read the page ({ex}).", "items": []}
        base = s["page"].url
    return scraper.parse_media_from_html(html, base, limit)


async def cookie_header(session_id, target_url=None):
    """Return the session's cookies as a 'k=v; k=v' string for authenticated downloads."""
    s = _sess(session_id)
    try:
        cookies = await s["context"].cookies()
    except Exception:
        return ""
    return "; ".join(f"{c['name']}={c['value']}" for c in cookies if c.get("name"))


async def shutdown():
    for sid in list(_sessions.keys()):
        await stop_session(sid)
    global _browser, _pw
    try:
        if _browser:
            await _browser.close()
    except Exception:
        pass
    try:
        if _pw:
            await _pw.stop()
    except Exception:
        pass
    _browser = None
    _pw = None
