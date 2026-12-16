"""Public media caching: only fully public objects are cacheable; everything else stays no-store."""
import asyncio
import pathlib
import unittest

from cloudflare import member_privacy as mp
from cloudflare import media_cache_policy as policy
from cloudflare import media_cache

BUILT = pathlib.Path(__file__).resolve().parent.parent / ".cloud-native"


def _values(doc, dotted):
    parts = dotted.split(".")
    found = [doc]
    for part in parts:
        nxt = []
        for item in found:
            if isinstance(item, list):
                nxt.extend(x.get(part) for x in item if isinstance(x, dict))
            elif isinstance(item, dict):
                nxt.append(item.get(part))
        found = nxt
    return found


def _match(doc, query):
    for key, cond in query.items():
        if key == "$or":
            if not any(_match(doc, q) for q in cond):
                return False
            continue
        values = _values(doc, key)
        if isinstance(cond, dict):
            for op, arg in cond.items():
                if op == "$ne" and arg in values:
                    return False
                if op == "$in" and not any(v in arg for v in values):
                    return False
        elif cond not in values:
            return False
    return True


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    async def to_list(self, length):
        return list(self.rows)


class _Collection:
    def __init__(self, rows):
        self.rows = rows
        self.calls = 0

    def find(self, query=None, projection=None):
        return _Cursor([r for r in self.rows if _match(r, query or {})])

    async def find_one(self, query, projection=None):
        self.calls += 1
        return next((r for r in self.rows if _match(r, query)), None)


class _DB:
    def __init__(self, media, users, avatars=()):
        self.media = _Collection(media)
        self.users = _Collection(users)
        self.avatars = _Collection(list(avatars))


def run(coro):
    return asyncio.run(coro)


def post(**fields):
    doc = {"_id": "m1", "author_id": "a1", "storage_path": "kinkvault/uploads/a1/pic.jpg",
           "thumb_path": "kinkvault/thumbs/a1/pic.webp"}
    doc.update(fields)
    return doc


def decide(media, user=None, avatars=(), path="kinkvault/thumbs/a1/pic.webp"):
    mp.invalidate()
    policy.clear()
    user = {"_id": "a1"} if user is None else user
    db = _DB([media] if media else [], [user], avatars)
    return run(policy.decide(db, mp, path))


class PublicPostTests(unittest.TestCase):
    def test_public_thumbnail_is_cacheable_for_a_day_with_stale_window(self):
        self.assertEqual(decide(post()), "public, max-age=86400, stale-while-revalidate=3600")

    def test_public_original_gets_a_shorter_lifetime(self):
        self.assertEqual(decide(post(), path="kinkvault/uploads/a1/pic.jpg"), "public, max-age=3600")

    def test_set_assets_and_their_thumbnails(self):
        media = post(assets=[{"storage_path": "kinkvault/uploads/a1/two.jpg", "thumb_path": "kinkvault/thumbs/a1/two.webp"}])
        self.assertIn("86400", decide(media, path="kinkvault/thumbs/a1/two.webp"))
        self.assertEqual(decide(media, path="kinkvault/uploads/a1/two.jpg"), "public, max-age=3600")

    def test_unknown_path_is_not_cacheable(self):
        self.assertIsNone(decide(post(), path="kinkvault/thumbs/a1/other.webp"))


class NotPublicTests(unittest.TestCase):
    def test_private_post(self):
        self.assertIsNone(decide(post(is_private=True)))
        self.assertIsNone(decide(post(is_private=True), path="kinkvault/uploads/a1/pic.jpg"))

    def test_hidden_post(self):
        self.assertIsNone(decide(post(hidden=True)))

    def test_deleted_post(self):
        self.assertIsNone(decide(post(is_deleted=True)))

    def test_scheduled_draft(self):
        self.assertIsNone(decide(post(publish_at="2026-12-31T00:00:00+00:00")))

    def test_followers_only_profile(self):
        self.assertIsNone(decide(post(), user={"_id": "a1", "privacy": {"profile_visibility": "followers"}}))

    def test_members_only_profile(self):
        self.assertIsNone(decide(post(), user={"_id": "a1", "privacy": {"profile_visibility": "members"}}))

    def test_undiscoverable_author(self):
        self.assertIsNone(decide(post(), user={"_id": "a1", "privacy": {"discoverable": False}}))

    def test_banned_author(self):
        self.assertIsNone(decide(post(), user={"_id": "a1", "banned": True}))

    def test_missing_author(self):
        self.assertIsNone(decide(post(author_id="nobody")))

    def test_explicitly_public_profile_still_cacheable(self):
        user = {"_id": "a1", "privacy": {"profile_visibility": "public", "discoverable": True}}
        self.assertIn("max-age=86400", decide(post(), user=user))


class AvatarAndMemoryTests(unittest.TestCase):
    def test_avatar(self):
        avatars = [{"storage_path": "kinkvault/avatars/a1/me.jpeg"}]
        self.assertEqual(decide(None, avatars=avatars, path="kinkvault/avatars/a1/me.jpeg"), "public, max-age=3600")

    def test_deleted_avatar(self):
        avatars = [{"storage_path": "kinkvault/avatars/a1/me.jpeg", "is_deleted": True}]
        self.assertIsNone(decide(None, avatars=avatars, path="kinkvault/avatars/a1/me.jpeg"))

    def test_decision_is_remembered_for_30_seconds_only(self):
        mp.invalidate()
        policy.clear()
        db = _DB([post()], [{"_id": "a1"}])
        clock = [100.0]
        path = "kinkvault/thumbs/a1/pic.webp"
        first = run(policy.cache_control_for(db, mp, path, now=lambda: clock[0]))
        db.media.rows[0]["is_private"] = True  # the member makes it private
        clock[0] = 110.0
        self.assertEqual(run(policy.cache_control_for(db, mp, path, now=lambda: clock[0])), first)
        clock[0] = 131.0
        self.assertIsNone(run(policy.cache_control_for(db, mp, path, now=lambda: clock[0])))


class BuildWiringTests(unittest.TestCase):
    def test_patch_fails_loudly_if_upstream_changes(self):
        with self.assertRaises(RuntimeError):
            media_cache.patch_server("nothing matches")
        with self.assertRaises(RuntimeError):
            media_cache.patch_worker("nothing matches")

    @unittest.skipUnless((BUILT / "backend" / "server.py").is_file(), "needs a local build")
    def test_built_server_only_marks_proven_public_files(self):
        source = (BUILT / "backend" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"Cache-Control": cache_control or "private, no-store"', source)
        self.assertNotIn('"Cache-Control": "public, max-age=86400"', source)
        # chat files never pass a cache_control
        chat = source[source.index("async def download_chat_file"):]
        chat = chat[:chat.index("@api_router.get(\"/\")")]
        self.assertNotIn("cache_control", chat)
        self.assertIn("if public:", source[source.index("media_cache_policy.cache_control_for") - 200:])



class CloudPreviewStreamingTests(unittest.TestCase):
    """The cloud preview streams files through preview_media; it must honor the public decision."""

    @unittest.skipUnless((BUILT / "backend" / "preview_media.py").is_file(), "needs a local build")
    def test_preview_stream_passes_public_decision_through(self):
        import importlib.util
        import os
        import sys
        import types

        calls = []

        class FakeResponse:
            status_code = 200
            headers = {"Content-Type": "image/webp", "Content-Length": "3", "Cache-Control": "private, no-store"}

            def iter_content(self, _size):
                yield b"abc"

            def close(self):
                pass

        fake_requests = types.ModuleType("requests")

        def fake_get(url, **kwargs):
            calls.append(url)
            return FakeResponse()

        fake_requests.get = fake_get
        # Stub third-party imports so this runs without the backend's dependencies installed.
        stubs = {"requests": fake_requests}
        if importlib.util.find_spec("fastapi") is None:
            fastapi = types.ModuleType("fastapi")
            fastapi.HTTPException = type("HTTPException", (Exception,), {})
            stubs["fastapi"] = fastapi
        if importlib.util.find_spec("starlette") is None:
            starlette = types.ModuleType("starlette")
            responses = types.ModuleType("starlette.responses")

            class StreamingResponse:
                def __init__(self, content, status_code=200, media_type=None, headers=None):
                    self.body_iterator, self.status_code, self.media_type = content, status_code, media_type
                    self.headers = headers or {}

            responses.StreamingResponse = StreamingResponse
            starlette.responses = responses
            stubs["starlette"] = starlette
            stubs["starlette.responses"] = responses
        saved = {k: sys.modules.get(k) for k in stubs}
        sys.modules.update(stubs)
        env = {k: os.environ.get(k) for k in ("KV_BRIDGE_TOKEN", "KV_BRIDGE_URL")}
        os.environ["KV_BRIDGE_TOKEN"] = "t"
        os.environ["KV_BRIDGE_URL"] = "https://bridge.internal"
        try:
            spec = importlib.util.spec_from_file_location("preview_media_under_test", BUILT / "backend" / "preview_media.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)

            def headers(resp):
                return {k.lower(): v for k, v in resp.headers.items()}

            public = headers(mod.stream_media("kinkvault/thumbs/a/b.webp", None,
                                              "public, max-age=86400, stale-while-revalidate=3600"))
            self.assertEqual(public["cache-control"], "public, max-age=86400, stale-while-revalidate=3600")
            self.assertEqual(public.get("x-kv-public-media"), "1")

            for private in (headers(mod.stream_media("kinkvault/chat/x.jpg", None)),
                            headers(mod.stream_media("kinkvault/chat/x.jpg", None, None))):
                self.assertEqual(private["cache-control"], "private, no-store")
                self.assertNotIn("x-kv-public-media", private)
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
            for k, v in env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    @unittest.skipUnless((BUILT / "backend" / "server.py").is_file(), "needs a local build")
    def test_preview_branch_forwards_cache_control(self):
        source = (BUILT / "backend" / "server.py").read_text(encoding="utf-8")
        self.assertIn('stream_media, path, request.headers.get("range"), cache_control)', source)


class ViteAssetCacheTests(unittest.TestCase):
    @unittest.skipUnless((BUILT / "worker.mjs").is_file(), "needs a local build")
    def test_worker_caches_vite_hashed_assets(self):
        import re
        worker = (BUILT / "worker.mjs").read_text(encoding="utf-8")
        pattern = re.search(r"const hashed=/(.*?)/\.test\(path\)", worker).group(1).replace("\\/", "/")
        rx = re.compile(pattern)
        for good in ("/static/js/index.CNRqrf47.js", "/static/js/Admin.BZ8JQd04.chunk.js",
                     "/static/css/index.DNECBWxV.css", "/static/js/main.1a2b3c4d.js"):
            self.assertTrue(rx.match(good), good)
        for bad in ("/static/js/index.js", "/index.html", "/api/files/x.js"):
            self.assertFalse(rx.match(bad), bad)

if __name__ == "__main__":
    unittest.main()
