"""Pixelated PNG cleanup: generic scoring, and an admin-only, ticked-items-only delete."""
import asyncio
import io
import os
import pathlib
import tempfile
import unittest
from datetime import datetime, timezone

import numpy as np
from PIL import Image

from cloudflare import pixel_scan as ps
from cloudflare.mongo_runtime import PIXEL_CLEANUP

BUILT = pathlib.Path(__file__).resolve().parent.parent / ".cloud-native"
RNG = np.random.default_rng(3)


def _png(im):
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _photo(size=(640, 800)):
    """Detailed, noisy content that cannot be rebuilt from a small grid."""
    base = RNG.integers(0, 256, (size[1], size[0], 3), dtype=np.uint8)
    return Image.fromarray(base)


def _sprite(n=24):
    return Image.fromarray(RNG.integers(0, 256, (n, n, 3), dtype=np.uint8))


class ScoringTests(unittest.TestCase):
    def test_tiny_png_is_high(self):
        r = ps.score_image(_png(_sprite(16)))
        self.assertEqual(r["confidence"], "high")
        self.assertGreaterEqual(r["score"], ps.HIGH)

    def test_blocky_enlargement_is_high_at_any_size(self):
        big = _sprite(24).resize((600, 600), Image.NEAREST)
        r = ps.score_image(_png(big))
        self.assertEqual(r["confidence"], "high", r)
        self.assertTrue(any("hard pixel blocks" in x for x in r["reasons"]))

    def test_smooth_enlargement_is_high(self):
        big = _sprite(24).resize((600, 600), Image.BICUBIC)
        self.assertEqual(ps.score_image(_png(big))["confidence"], "high")

    def test_real_detail_is_not_flagged(self):
        r = ps.score_image(_png(_photo()))
        self.assertEqual(r["confidence"], "none")
        self.assertEqual(r["score"], 0.0)

    def test_flat_graphics_solids_and_gradients_are_not_flagged(self):
        from PIL import ImageDraw
        g = Image.new("RGB", (1200, 800), (20, 20, 20))
        ImageDraw.Draw(g).ellipse((300, 300, 900, 700), fill=(0, 102, 255))
        gradient = Image.fromarray(np.tile(np.linspace(0, 255, 1000, dtype=np.uint8), (800, 1))).convert("RGB")
        for im in (g, gradient, Image.new("RGB", (1000, 800), (0, 0, 0))):
            self.assertEqual(ps.score_image(_png(im))["confidence"], "none")

    def test_small_but_not_tiny_is_not_preselected(self):
        r = ps.score_image(_png(_photo((110, 150))))
        self.assertEqual(r["confidence"], "medium")
        self.assertLess(r["score"], ps.HIGH)

    def test_alpha_and_palette_png_are_read(self):
        rgba = Image.new("RGBA", (16, 16), (255, 220, 0, 128))
        pal = _sprite(16).convert("P")
        for im in (rgba, pal):
            self.assertEqual(ps.score_image(_png(im))["confidence"], "high")

    def test_wrong_extension_is_judged_by_pixels(self):
        buf = io.BytesIO()
        _sprite(16).save(buf, "JPEG")
        r = ps.score_image(buf.getvalue())
        self.assertEqual((r["format"], r["confidence"]), ("JPEG", "high"))

    def test_text_hints_never_change_the_score(self):
        raw = _png(_photo())
        before = ps.score_image(raw)["score"]
        hint = ps.title_hint("Pixelated Yellow Emoji Icon", ["low resolution", "icon"], "A pixelated icon")
        self.assertEqual(hint, ["emoji", "icon", "low resolution", "pixelated"])
        self.assertEqual(ps.score_image(raw)["score"], before)
        self.assertNotIn("hint", ps.score_image(raw))

    def test_png_candidates_by_extension_type_or_magic(self):
        self.assertTrue(ps.is_png_candidate("a/b.PNG", None))
        self.assertTrue(ps.is_png_candidate("a/b.bin", "image/png"))
        self.assertTrue(ps.is_png_candidate("a/b.bin", None, ps.PNG_MAGIC + b"x"))
        self.assertFalse(ps.is_png_candidate("a/b.jpg", "image/jpeg", b"\xff\xd8"))


class FakeCollection:
    def __init__(self, rows=None):
        self.rows = list(rows or [])
        self.updates, self.deleted, self.inserted = [], [], []

    def update_one(self, flt, upd, upsert=False):
        self.updates.append((flt, upd))

    def delete_many(self, flt):
        self.deleted.append(flt)

    async def insert_one(self, doc):
        self.inserted.append(doc)

    def find(self, flt, proj=None):
        rows = [r for r in self.rows if r["job_id"] == flt["job_id"] and r["media_id"] in flt["media_id"]["$in"]]

        class C:
            async def to_list(_, n):
                return rows
        return C()


def _namespace(sync, db, cached=None):
    from typing import List
    started = []

    class HTTPException(Exception):
        def __init__(self, status_code, detail=None):
            self.status_code, self.detail = status_code, detail

    class BaseModel:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    class Router:
        def post(self, *_a, **_k):
            return lambda fn: fn
        get = post

    class Thread:
        def __init__(self, target, args, daemon):
            started.append((target, args))

        def start(self):
            pass

    class OID(str):
        @staticmethod
        def is_valid(v):
            return isinstance(v, str) and len(v) == 24

    ns = {"api_router": Router(), "Depends": lambda f: f, "require_admin": object(), "BaseModel": BaseModel,
          "List": List, "HTTPException": HTTPException, "ObjectId": OID, "datetime": datetime,
          "timezone": timezone, "uuid": __import__("uuid"), "threading": type("T", (), {"Thread": Thread}),
          "sync_db": lambda: sync, "db": db, "ensure_cached": cached,
          "_create_backfill_job": lambda kind, total, mode="fast": f"job-{kind}",
          "_run_backfill": object(), "started": started}
    exec(PIXEL_CLEANUP, ns)
    return ns


class AdminToolTests(unittest.TestCase):
    def test_every_route_is_admin_only_and_scan_is_read_only(self):
        self.assertEqual(PIXEL_CLEANUP.count("Depends(require_admin)"), 3)
        self.assertNotIn("require_staff", PIXEL_CLEANUP)
        scan = PIXEL_CLEANUP.split("async def admin_pixel_scan(")[1].split("@api_router.get")[0]
        self.assertNotIn("is_deleted\": True", scan)
        self.assertIn("dry_run", scan)

    def test_delete_keeps_files_and_records_audit(self):
        self.assertNotIn("delete_object", PIXEL_CLEANUP)
        self.assertIn("pixel_cleanup_audit", PIXEL_CLEANUP)
        sync = type("S", (), {"media": FakeCollection(), "notifications": FakeCollection(),
                              "pixel_cleanup_audit": FakeCollection()})()
        ns = _namespace(sync, None)
        self.assertTrue(ns["_pixel_delete_worker"]({"id": "a" * 24, "audit_id": "au1"}))
        flt, upd = sync.media.updates[0]
        self.assertTrue(upd["$set"]["is_deleted"])
        self.assertEqual(upd["$set"]["deleted_by_cleanup"], "au1")
        self.assertEqual(sync.pixel_cleanup_audit.updates[0][1], {"$addToSet": {"deleted_ids": "a" * 24}})

    def test_delete_only_accepts_posts_from_that_scan(self):
        results = FakeCollection([{"job_id": "scan1", "media_id": "a" * 24, "title": "t", "storage_path": "p.png",
                                   "score": 0.98, "confidence": "high"}])
        audit = FakeCollection()
        db = type("D", (), {"pixel_scan_results": results, "pixel_cleanup_audit": audit})()
        ns = _namespace(None, db)
        req = ns["PixelDeleteReq"](job_id="scan1", ids=["a" * 24, "b" * 24])
        out = asyncio.run(ns["admin_pixel_delete"](req, {"_id": "admin1", "username": "root"}))
        self.assertEqual(out["queued"], 1)
        self.assertEqual(audit.inserted[0]["ids"], ["a" * 24])
        self.assertEqual(ns["started"][0][1][1][0]["id"], "a" * 24)
        other = ns["PixelDeleteReq"](job_id="old-scan", ids=["a" * 24])
        with self.assertRaises(ns["HTTPException"]):
            asyncio.run(ns["admin_pixel_delete"](other, {"_id": "admin1"}))
        self.assertEqual(len(audit.inserted), 1)

    def test_scan_worker_stores_only_matches(self):
        sync = type("S", (), {"pixel_scan_results": FakeCollection()})()
        with tempfile.TemporaryDirectory() as d:
            tiny, photo = pathlib.Path(d, "t.png"), pathlib.Path(d, "p.png")
            tiny.write_bytes(_png(_sprite(16)))
            photo.write_bytes(_png(_photo()))
            ns = _namespace(sync, None, cached=lambda path: path)
            import sys
            sys.modules["pixel_scan"] = ps
            try:
                item = {"id": "a" * 24, "job_id": "j1", "title": "Pixelated Icon", "tags": ["icon"]}
                self.assertTrue(ns["_pixel_worker"]({**item, "storage_path": str(tiny)}))
                self.assertTrue(ns["_pixel_worker"]({**item, "storage_path": str(photo)}))
            finally:
                del sys.modules["pixel_scan"]
        self.assertEqual(len(sync.pixel_scan_results.updates), 1)
        doc = sync.pixel_scan_results.updates[0][1]["$set"]
        self.assertEqual(doc["confidence"], "high")
        self.assertEqual(doc["hint"], ["icon", "pixelated"])


@unittest.skipUnless((BUILT / "backend/server.py").exists(), "run python3 cloudflare_build.py first")
class GeneratedBackendTests(unittest.TestCase):
    def test_routes_module_and_panel_are_installed(self):
        server = (BUILT / "backend/server.py").read_text(encoding="utf-8")
        compile(server, "server.py", "exec")
        for route in ("/admin/pixel-scan", "/admin/pixel-scan/{job_id}", "/admin/pixel-delete"):
            self.assertTrue(route in server, route)
        self.assertTrue((BUILT / "backend/pixel_scan.py").exists())
        admin = (BUILT / "frontend/src/pages/Admin.jsx").read_text(encoding="utf-8")
        self.assertTrue("<PixelatedCleanup />" in admin)
        self.assertTrue((BUILT / "frontend/src/components/PixelatedCleanup.jsx").exists())


if __name__ == "__main__":
    unittest.main()
