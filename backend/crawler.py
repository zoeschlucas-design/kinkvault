"""Deep media crawler: renders pages in headless Chromium, auto-scrolls to force
lazy-loaded images to appear, then follows same-site links (branching) collecting
every image/video it finds. Reuses the shared Playwright browser from remote_browser.
"""
import time
import logging
from urllib.parse import urlparse

import remote_browser
from ssrf_guard import is_public_url
from scraper import parse_media_from_html

logger = logging.getLogger(__name__)

# link targets that are assets/downloads, never crawlable HTML pages
_SKIP_LINK_EXT = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif", ".svg",
    ".mp4", ".webm", ".mov", ".m4v", ".mkv", ".avi", ".wmv", ".flv", ".ts",
    ".zip", ".rar", ".pdf", ".css", ".js", ".json", ".xml", ".ico",
    ".mp3", ".wav", ".woff", ".woff2", ".ttf",
)


def _reg_domain(netloc: str) -> str:
    host = (netloc or "").split(":")[0].lower()
    parts = host.split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def _same_site(a: str, b: str) -> bool:
    return _reg_domain(urlparse(a).netloc) == _reg_domain(urlparse(b).netloc)


async def _autoscroll(page, budget_ms: int):
    """Scroll to the bottom repeatedly until the page stops growing (or time runs
    out), forcing lazy/infinite-scroll images and videos to load."""
    end = time.time() + max(budget_ms, 1000) / 1000.0
    last_h, stable = 0, 0
    while time.time() < end:
        try:
            h = await page.evaluate("document.body ? document.body.scrollHeight : 0")
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        except Exception:
            break
        await page.wait_for_timeout(650)
        if h and h == last_h:
            stable += 1
            if stable >= 3:
                break
        else:
            stable = 0
        last_h = h
    try:
        await page.evaluate("window.scrollTo(0, 0)")
        await page.wait_for_timeout(150)
    except Exception:
        pass


async def crawl(start_url, cookie_header=None, max_media=10000, max_pages=300,
                depth=2, scroll_ms=10000, should_cancel=None, on_progress=None):
    """BFS crawl from start_url over the SAME site only. Returns {status, count,
    page_title, items[], pages_visited}. Each item: {url, type, thumb, name}."""
    if not is_public_url(start_url):
        return {"status": "error", "reason": "That URL isn't reachable or isn't allowed.", "items": [], "count": 0}
    browser = await remote_browser._ensure_browser()
    context = await browser.new_context(
        user_agent=remote_browser._UA, viewport=remote_browser.VIEWPORT, ignore_https_errors=True)
    if cookie_header:
        try:
            await context.set_extra_http_headers({"Cookie": cookie_header})
        except Exception:
            pass
    page = await context.new_page()
    seen_pages, media, queue = set(), {}, [(start_url, 0)]
    title0, pages_done = "", 0
    try:
        while queue and pages_done < max_pages and len(media) < max_media:
            if should_cancel and await should_cancel():
                break
            url, d = queue.pop(0)
            nu = url.split("#")[0]
            if nu in seen_pages or not is_public_url(nu):
                continue
            seen_pages.add(nu)
            try:
                await page.goto(nu, wait_until="domcontentloaded", timeout=30000)
            except Exception as e:
                logger.info(f"crawl skip {nu}: {e}")
                continue
            await _autoscroll(page, scroll_ms)
            try:
                html = await page.content()
                cur = page.url
            except Exception:
                continue
            if not title0:
                try:
                    title0 = await page.title()
                except Exception:
                    pass
            parsed = parse_media_from_html(html, cur, limit=max_media)
            for it in parsed.get("items", []):
                if it["url"] not in media:
                    media[it["url"]] = it
                    if len(media) >= max_media:
                        break
            if d < depth and len(media) < max_media:
                try:
                    hrefs = await page.eval_on_selector_all("a[href]", "els => els.map(e => e.href)")
                except Exception:
                    hrefs = []
                for h in hrefs:
                    hu = (h or "").split("#")[0]
                    if (not hu.startswith("http")) or hu in seen_pages:
                        continue
                    if not _same_site(start_url, hu):
                        continue
                    if hu.lower().split("?")[0].endswith(_SKIP_LINK_EXT):
                        continue
                    queue.append((hu, d + 1))
            pages_done += 1
            if on_progress:
                try:
                    await on_progress(pages_done, len(seen_pages), len(media))
                except Exception:
                    pass
        items = list(media.values())[:max_media]
        return {"status": "ok" if items else "no_data",
                "reason": "" if items else "No images or videos found while crawling.",
                "count": len(items), "page_title": title0 or urlparse(start_url).netloc,
                "items": items, "pages_visited": pages_done}
    finally:
        try:
            await context.close()
        except Exception:
            pass
