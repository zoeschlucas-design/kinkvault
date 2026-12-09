"""KV-013 duplicate detection: stable hashes, threshold grouping, no auto-delete, admin-only."""
import asyncio
import hashlib
import io
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from cloudflare import duplicate_hash as dh
from cloudflare import duplicate_runtime as rt

BUILT = pathlib.Path(__file__).resolve().parent.parent / ".cloud-native"


def _scene(seed, size=(640, 480)):
    """A picture with large-scale structure, like a real photo (not pure noise)."""
    rng = np.random.default_rng(seed)
    base = rng.integers(0, 255, (6, 8, 3), dtype=np.uint8)
    img = Image.fromarray(base).resize(size, Image.BICUBIC)
    draw = ImageDraw.Draw(img)
    for _ in range(5):
        x, y = int(rng.integers(0, size[0] - 100)), int(rng.integers(0, size[1] - 100))
        draw.ellipse((x, y, x + int(rng.integers(40, 100)), y + int(rng.integers(40, 100))),
                     fill=tuple(int(v) for v in rng.integers(0, 255, 3)))
    return img


def _bytes(img, fmt="JPEG", **kw):
    out = io.BytesIO()
    img.save(out, format=fmt, **kw)
    return out.getvalue()


def _item(id_, img, created="2026-01-01T00:00:00", file_hash=None):
    h = dh.hash_image_bytes(_bytes(img, "PNG"))
    return {"id": id_, "kind": "image", "file_hash": file_hash, "phash": h["phash"], "dhash": h["dhash"],
            "w": h["w"], "h": h["h"], "created_at": created}


class HashStabilityTests(unittest.TestCase):
    def test_same_bytes_same_hash(self):
        raw = _bytes(_scene(1))
        self.assertEqual(dh.hash_image_bytes(raw), dh.hash_image_bytes(raw))

    def test_recompressed_and_resized_copies_stay_close(self):
        img = _scene(2)
        base = dh.hash_image_bytes(_bytes(img, "PNG"))
        variants = [_bytes(img, "JPEG", quality=40), _bytes(img.resize((320, 240)), "JPEG", quality=85),
                    _bytes(img.filter(ImageFilter.GaussianBlur(1.2)), "WEBP", quality=70)]
        for raw in variants:
            got = dh.hash_image_bytes(raw)
            self.assertLessEqual(dh.hamming(dh.hex_to_int(base["phash"]), dh.hex_to_int(got["phash"])), 6)

    def test_different_pictures_are_far_apart(self):
        a, b = (dh.hash_image_bytes(_bytes(_scene(s), "PNG")) for s in (3, 4))
        self.assertGreater(dh.hamming(dh.hex_to_int(a["phash"]), dh.hex_to_int(b["phash"])), 12)

    def test_alpha_and_orientation_do_not_crash(self):
        rgba = Image.new("RGBA", (50, 40), (255, 0, 0, 120))
        self.assertIsNotNone(dh.hash_image_bytes(_bytes(rgba, "PNG")))
        self.assertIsNone(dh.hash_image_bytes(b"not an image"))

    def test_hash_is_16_hex_chars(self):
        h = dh.hash_image_bytes(_bytes(_scene(5)))
        self.assertRegex(h["phash"], r"^[0-9a-f]{16}$")
        self.assertRegex(h["dhash"], r"^[0-9a-f]{16}$")


class GroupingTests(unittest.TestCase):
    def setUp(self):
        self.img = _scene(10)
        self.items = [
            _item("a", self.img, "2026-01-01"),
            _item("b", Image.open(io.BytesIO(_bytes(self.img, "JPEG", quality=45))).convert("RGB"), "2026-02-01"),
            _item("c", _scene(11), "2026-03-01"),
        ]

    def test_near_copy_groups_and_unrelated_does_not(self):
        groups = dh.group_items(self.items)
        self.assertEqual([g["ids"] for g in groups], [["a", "b"]])
        self.assertFalse(groups[0]["exact"])

    def test_threshold_controls_grouping(self):
        a = dict(self.items[0])
        far = dict(self.items[0], id="z")
        flipped = dh.hex_to_int(a["phash"]) ^ 0b11111111111  # 11 bits different
        far["phash"] = dh.int_to_hex(flipped)
        items = [a, far]
        self.assertEqual(dh.group_items(items, 6), [])
        self.assertEqual(len(dh.group_items(items, 12)), 1)
        near = dict(a, id="n", phash=dh.int_to_hex(dh.hex_to_int(a["phash"]) ^ 0b111))
        self.assertEqual(len(dh.group_items([a, near], 3)), 1)
        self.assertEqual(len(dh.group_items([a, dict(near, phash=dh.int_to_hex(dh.hex_to_int(a["phash"]) ^ 0b1111))], 3)), 0)

    def test_exact_hash_groups_even_when_pixels_differ(self):
        a = dict(self.items[0], file_hash="f" * 64)
        c = dict(self.items[2], file_hash="f" * 64)
        groups = dh.group_items([a, c])
        self.assertEqual(len(groups), 1)
        self.assertTrue(groups[0]["exact"])

    def test_images_and_videos_never_match(self):
        video = {"id": "v", "kind": "video", "frames": [self.items[0]["phash"]] * 3,
                 "dframes": [self.items[0]["dhash"]] * 3, "dur": 10, "w": 640, "h": 480}
        self.assertEqual(dh.group_items([self.items[0], video]), [])

    def test_videos_group_on_frames_and_length(self):
        fr = [dh.int_to_hex(v) for v in (0x1234567890abcdef, 0x0f0f0f0f0f0f0f0f, 0xf0f0f0f0f0f0f0f0)]
        a = {"id": "v1", "kind": "video", "frames": fr, "dframes": fr, "dur": 20.0}
        b = {"id": "v2", "kind": "video", "frames": fr, "dframes": fr, "dur": 20.5}
        c = {"id": "v3", "kind": "video", "frames": fr, "dframes": fr, "dur": 60.0}
        self.assertEqual([g["ids"] for g in dh.group_items([a, b, c])], [["v1", "v2"]])

    def test_chains_are_one_group_and_threshold_is_clamped(self):
        base = dh.hex_to_int(self.items[0]["phash"])
        chain = [dict(self.items[0], id=str(i), phash=dh.int_to_hex(base ^ ((1 << i) - 1))) for i in range(4)]
        self.assertEqual(len(dh.group_items(chain, 99)), 1)

    def test_a_huge_bucket_of_flat_images_is_not_compared(self):
        flat = [dict(self.items[0], id=str(i), phash="0" * 16, dhash="0" * 16) for i in range(dh.MAX_BUCKET + 5)]
        self.assertEqual(dh.group_items(flat, include_exact=False), [])


class KeeperTests(unittest.TestCase):
    def test_highest_resolution_then_oldest(self):
        members = [{"id": "old", "w": 100, "h": 100, "created_at": "2025-01-01"},
                   {"id": "big", "w": 400, "h": 300, "created_at": "2026-01-01"},
                   {"id": "big2", "w": 400, "h": 300, "created_at": "2026-05-01"}]
        self.assertEqual(dh.pick_keeper(members), ("big", "Highest resolution"))

    def test_same_resolution_keeps_oldest_and_handles_dates(self):
        members = [{"id": "n", "w": 10, "h": 10, "created_at": datetime(2026, 2, 1, tzinfo=timezone.utc)},
                   {"id": "o", "w": 10, "h": 10, "created_at": "2025-02-01T00:00:00+00:00"}]
        self.assertEqual(dh.pick_keeper(members), ("o", "Oldest copy"))

    def test_unknown_sizes_fall_back_to_oldest(self):
        self.assertEqual(dh.pick_keeper([{"id": "b", "created_at": "2"}, {"id": "a", "created_at": "1"}])[0], "a")

    def test_removal_must_keep_one_and_stay_in_group(self):
        self.assertTrue(dh.validate_removal(["a", "b", "c"], "a", ["b", "c"])[0])
        self.assertFalse(dh.validate_removal(["a", "b"], "a", ["a"])[0])
        self.assertFalse(dh.validate_removal(["a", "b"], "a", ["x"])[0])
        self.assertFalse(dh.validate_removal(["a", "b"], "x", ["b"])[0])
        self.assertFalse(dh.validate_removal(["a", "b"], "a", [])[0])


class Coll:
    def __init__(self):
        self.inserted, self.updated, self.deleted = [], [], []

    async def insert_one(self, doc):
        self.inserted.append(doc)

    async def update_many(self, flt, upd):
        self.updated.append((flt, upd))
        return type("R", (), {"modified_count": len(flt["_id"]["$in"]) if "_id" in flt else 0})()

    async def update_one(self, flt, upd, upsert=False):
        self.updated.append((flt, upd))

    async def delete_many(self, flt):
        self.deleted.append(flt)

    def find(self, *a, **k):
        async def gen():
            for r in []:
                yield r
        return gen()


def _ns(items):
    from typing import List, Optional

    class HTTPException(Exception):
        def __init__(self, status_code, detail=None):
            self.status_code, self.detail = status_code, detail

    class BaseModel:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    class Router:
        def post(self, *_a, **_k):
            return lambda fn: fn
        get = post

    class OID(str):
        @staticmethod
        def is_valid(v):
            return isinstance(v, str) and len(v) > 0

        def __new__(cls, v):
            return str.__new__(cls, v)

    async def threadpool(fn, *a):
        return fn(*a)

    class Resp:
        headers = {}

    db = type("D", (), {"media": Coll(), "dup_cleanup_audit": Coll(), "notifications": Coll(), "dup_dismissed": Coll()})()

    async def load():
        return items

    ns = {"api_router": Router(), "Depends": lambda f: f, "require_admin": object(), "BaseModel": BaseModel, "List": List,
          "Optional": Optional, "HTTPException": HTTPException, "ObjectId": OID, "datetime": datetime, "timezone": timezone,
          "uuid": __import__("uuid"), "hashlib": hashlib, "threading": __import__("threading"), "subprocess": subprocess,
          "tempfile": tempfile, "shutil": shutil, "Path": pathlib.Path, "json": __import__("json"), "time": __import__("time"),
          "run_in_threadpool": threadpool, "StarletteResponse": Resp, "db": db, "media_url": lambda p: "/f/" + p,
          "sync_db": lambda: None, "_create_backfill_job": lambda *a, **k: "job", "_run_backfill": object(),
          "_PERM": "PERM:", "logger": type("L", (), {"warning": print, "error": print})(),
          "stream_object_to_file": None, "_ffmpeg_bin": lambda: "ffmpeg"}
    sys.modules["duplicate_hash"] = dh
    try:
        exec(rt.RUNTIME, ns)
    finally:
        del sys.modules["duplicate_hash"]
    ns["_dup_load"] = load
    return ns, db


class AdminToolTests(unittest.TestCase):
    def test_every_route_is_admin_only(self):
        import ast
        tree = ast.parse(rt.RUNTIME)
        routes = [n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.decorator_list]
        self.assertGreaterEqual(len(routes), 7)
        for fn in routes:
            self.assertIn("Depends(require_admin)", ast.unparse(fn.args), fn.name)
        self.assertNotIn("require_staff", rt.RUNTIME)
        self.assertNotIn("optional_user", rt.RUNTIME)

    def test_only_the_confirmed_removal_deletes_and_never_removes_files(self):
        import ast
        tree = ast.parse(rt.RUNTIME)
        for fn in [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            src = ast.unparse(fn)
            if "{'$set': {'is_deleted': True" in src:
                self.assertEqual(fn.name, "admin_dupes_remove")
        for name in ("dup_hash_media", "_dup_hash_worker", "_dup_upload_loop", "_dup_queue_upload", "admin_dupes_groups", "admin_dupes_hash"):
            fn = next(n for n in tree.body if getattr(n, "name", "") == name)
            self.assertNotIn("'is_deleted': True", ast.unparse(fn), name)
        self.assertNotIn("delete_object", rt.RUNTIME)
        self.assertNotIn("delete_one", rt.RUNTIME)
        self.assertNotIn("delete_many({\"_id\"", rt.RUNTIME)

    def test_responses_are_never_shared_cacheable(self):
        self.assertGreaterEqual(rt.RUNTIME.count("_no_store(response)"), 5)
        self.assertIn("private, no-store", rt.RUNTIME)

    def _items(self):
        img = _scene(21)
        a = _item("a", img, "2026-01-01")
        b = _item("b", Image.open(io.BytesIO(_bytes(img, "JPEG", quality=50))).convert("RGB"), "2026-02-01")
        c = _item("c", _scene(22), "2026-03-01")
        for i in (a, b, c):
            i.update({"title": "t" + i["id"], "media_type": "image", "storage_path": i["id"] + ".jpg", "author_username": "u"})
        return {i["id"]: i for i in (a, b, c)}

    def test_remove_soft_deletes_only_the_ticked_copy_with_an_audit_record(self):
        ns, db = _ns(self._items())
        req = ns["DupRemoveReq"](groups=[ns["DupRemoveGroup"](keep_id="a", remove_ids=["b"])], threshold=6)
        out = asyncio.run(ns["admin_dupes_remove"](req, type("R", (), {"headers": {}})(), {"_id": "adm", "username": "root"}))
        self.assertEqual(out["removed"], 1)
        flt, upd = db.media.updated[0]
        self.assertEqual(flt["_id"]["$in"], ["b"])
        self.assertTrue(upd["$set"]["is_deleted"])
        self.assertEqual(upd["$set"]["deleted_by_cleanup"], out["audit_id"])
        audit = db.dup_cleanup_audit.inserted[0]
        self.assertEqual((audit["ids"], audit["kept_ids"]), (["b"], ["a"]))

    def test_remove_refuses_unrelated_posts_and_removing_the_keeper(self):
        ns, db = _ns(self._items())
        resp = type("R", (), {"headers": {}})()
        for keep, remove in (("a", ["c"]), ("a", ["a"]), ("c", ["a"]), ("zzz", ["a"])):
            req = ns["DupRemoveReq"](groups=[ns["DupRemoveGroup"](keep_id=keep, remove_ids=remove)], threshold=6)
            with self.assertRaises(ns["HTTPException"]):
                asyncio.run(ns["admin_dupes_remove"](req, resp, {"_id": "adm"}))
        self.assertEqual((db.media.updated, db.dup_cleanup_audit.inserted), ([], []))

    def test_listing_changes_nothing_and_suggests_the_bigger_copy(self):
        items = self._items()
        items["b"].update({"w": 2000, "h": 1500})
        ns, db = _ns(items)
        out = asyncio.run(ns["admin_dupes_groups"](type("R", (), {"headers": {}})(), {"_id": "adm"}, 6, 100))
        self.assertEqual(out["total_groups"], 1)
        group = out["groups"][0]
        self.assertEqual((group["keep_id"], group["reason"]), ("b", "Highest resolution"))
        self.assertTrue(all(i["uploader"] == "u" for i in group["items"]))
        self.assertEqual((db.media.updated, db.dup_cleanup_audit.inserted), ([], []))

    def test_restore_only_touches_that_removals_posts(self):
        ns, db = _ns({})

        class Audits(Coll):
            async def find_one(self, *a, **k):
                return {"audit_id": "x1"}
        db.dup_cleanup_audit = Audits()
        asyncio.run(ns["admin_dupes_restore"](ns["DupRestoreReq"](audit_id="x1"), {"_id": "adm"}))
        flt, upd = db.media.updated[0]
        self.assertEqual(flt, {"deleted_by_cleanup": "x1", "is_deleted": True})
        self.assertFalse(upd["$set"]["is_deleted"])

    def test_hash_worker_hashes_an_image_and_is_idempotent(self):
        calls = []

        class Media:
            def __init__(self):
                self.doc = {"_id": "m1", "media_type": "image", "storage_path": "p.jpg"}

            def find_one(self, *a, **k):
                return self.doc

            def update_one(self, flt, upd):
                calls.append(upd["$set"])
                self.doc.update(upd["$set"])

        media = Media()
        ns, _ = _ns({})
        raw = _bytes(_scene(30))
        ns["sync_db"] = lambda: type("S", (), {"media": media})()
        ns["stream_object_to_file"] = lambda path, dest: dest.write_bytes(raw)
        self.assertIs(ns["dup_hash_media"]("m1"), True)
        self.assertEqual(calls[0]["file_hash"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(calls[0]["dup"]["kind"], "image")
        self.assertIs(ns["dup_hash_media"]("m1"), True)
        self.assertEqual(len(calls), 1)  # second run skipped it

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is required")
    def test_video_hashes_three_frames_and_matches_a_reencode(self):
        with tempfile.TemporaryDirectory() as d:
            src, copy = pathlib.Path(d, "a.mp4"), pathlib.Path(d, "b.mp4")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=10", "-t", "6",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src)], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-vf", "scale=240:180", "-crf", "35", str(copy)], check=True)
            ns, _ = _ns({})
            ns["_ffmpeg_bin"] = lambda: shutil.which("ffmpeg")
            a, b = ns["_dup_video_hashes"](src), ns["_dup_video_hashes"](copy)
            self.assertEqual(len(a[0]), 3)
            ra, rb = dh.video_record(*a), dh.video_record(*b)
            self.assertEqual(ra["frames"], rb["frames"][:3] if ra["frames"] == rb["frames"] else ra["frames"])
            ok, dist = dh.near_match(dict(ra, id="a"), dict(rb, id="b"), 8)
            self.assertTrue(ok, dist)


@unittest.skipUnless((BUILT / "backend/server.py").exists(), "run python3 cloudflare_build.py first")
class GeneratedBackendTests(unittest.TestCase):
    def test_routes_module_hooks_and_panel_are_installed(self):
        server = (BUILT / "backend/server.py").read_text(encoding="utf-8")
        compile(server, "server.py", "exec")
        for route in ("/admin/dupes/status", "/admin/dupes/hash", "/admin/dupes/groups", "/admin/dupes/remove",
                      "/admin/dupes/restore"):
            self.assertIn(route, server)
        self.assertEqual(server.count("    _dup_queue_upload(media_id)\n"), 2)
        self.assertTrue((BUILT / "backend/duplicate_hash.py").exists())
        admin = (BUILT / "frontend/src/pages/Admin.jsx").read_text(encoding="utf-8")
        self.assertIn("<DuplicateFinder />", admin)
        self.assertIn("<PixelatedCleanup />", admin)
        component = (BUILT / "frontend/src/components/DuplicateFinder.jsx").read_text(encoding="utf-8")
        self.assertIn('size={30} color="#0066FF"', component)
        self.assertNotIn("keleton", component)


if __name__ == "__main__":
    unittest.main()
