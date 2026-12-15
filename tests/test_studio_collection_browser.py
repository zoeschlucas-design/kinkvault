"""Responsive collection flow against a production frontend bundle and synthetic API data."""
import json
import os
import shutil
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / ".cloud-native/frontend/build"


@unittest.skipUnless(os.getenv("KV_STUDIO_BROWSER_TEST") == "1", "opt in to local browser smoke")
class StudioCollectionBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright

        class Handler(SimpleHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith("/studios"):
                    self.path = "/index.html"
                super().do_GET()

            def log_message(self, *args):
                pass

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=BUILD))
        cls.addClassCleanup(cls.server.server_close)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.shutdown)
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        cls.browser = cls.playwright.chromium.launch(executable_path=shutil.which("chromium"),
                                                     args=["--no-sandbox"])
        cls.addClassCleanup(cls.browser.close)
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

    def open_studio(self, width, admin):
        page = self.browser.new_page(viewport={"width": width, "height": 900})
        self.addCleanup(page.close)
        page.add_init_script("localStorage.setItem('kv_age_ok', '1')")
        state = {"collection": {"id": "camp", "name": "Camp Tour", "description": "Session notes",
                               "photos": 1, "videos": 1, "total": 2, "cover_url": "/cover.webp"}}
        events = []

        def fixture(route):
            request = route.request
            url = urlsplit(request.url)
            query = parse_qs(url.query)
            group = state["collection"]
            if url.path == "/api/health":
                body = {"ok": True}
            elif url.path == "/api/auth/me":
                body = {"user": {"id": "admin", "username": "test", "role": "admin"} if admin else None}
            elif request.method == "POST" and url.path == "/api/admin/studios/studio/collections":
                events.append(request.post_data_json)
                payload = events[-1]
                if payload["action"] == "edit":
                    group.update(name=payload["name"], description=payload["description"])
                body = {"id": group["id"], "revision": 1}
            elif url.path.startswith("/api/studios/studio"):
                collection = group if url.path.endswith("/collections/camp") else None
                photo = query.get("media_type") == ["photo"]
                item = {"id": "photo" if photo else "video", "title": "Photo title" if photo else "Video display title",
                        "media_type": "image" if photo else "video", "thumb_url": "/cover.webp"}
                body = {"studio": {"name": "Example Studio", "slug": "studio", "count": 2},
                        "collection": collection, "collections": [group], "items": [item],
                        "filtered_total": 1, "media_counts": {"image": 1, "video": 1}}
                if admin:
                    body["revision"] = 0
            else:
                body = {}
            route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

        page.route("**/api/**", fixture)
        page.goto(self.origin + "/studios/studio")
        try:
            page.get_by_role("heading", name="Collections", exact=True).wait_for(timeout=8000)
        except Exception as error:
            raise AssertionError(page.locator("body").inner_text()[:1800]) from error
        return page, events

    def test_mobile_public_navigation(self):
        page, _ = self.open_studio(390, False)
        self.assertFalse(page.get_by_role("button", name="Create collection").is_visible())
        page.get_by_role("link", name="Camp Tour", exact=False).click()
        page.get_by_role("heading", name="Camp Tour", exact=True).wait_for()
        self.assertIn("/collections/camp", page.url)
        page.get_by_role("button", name="Photos (1)").click()
        page.get_by_role("link", name="Photo title").wait_for()
        width = page.locator("html").evaluate("(html) => html.scrollWidth")
        self.assertLessEqual(width, 390)

    def test_desktop_admin_can_edit_and_select(self):
        page, events = self.open_studio(1366, True)
        page.get_by_role("button", name="Manage Camp Tour").click()
        page.get_by_role("textbox", name="Name", exact=True).fill("Camp Sessions")
        page.get_by_role("textbox", name="Description", exact=True).fill("Updated notes")
        page.get_by_role("button", name="Save", exact=True).click()
        page.get_by_role("link", name="Camp Sessions", exact=False).wait_for()
        self.assertEqual(events[-1]["action"], "edit")
        self.assertEqual(events[-1]["revision"], 0)
        page.get_by_role("button", name="Select media", exact=True).click()
        page.get_by_role("button", name="Select page").click()
        page.get_by_text("1 selected", exact=True).wait_for()
        self.assertTrue(page.get_by_role("button", name="Create from selection").is_enabled())
