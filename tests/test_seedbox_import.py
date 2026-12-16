"""RapidSeedbox import: cancel jobs, SHA-256 duplicate skipping and file/folder job visibility.

Runs against the generated production backend (.cloud-native/backend/server.py) produced by
python3 cloudflare_build.py, extracting the RapidSeedbox functions with ast and executing them
against mongomock so the exact shipped code is exercised.
"""
import ast
import asyncio
import hashlib
import logging
import os
import pathlib
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from bson import ObjectId

try:
    import mongomock
except ImportError:  # pragma: no cover
    mongomock = None

ROOT = pathlib.Path(__file__).resolve().parents[1]
BUILT = ROOT / ".cloud-native" / "backend" / "server.py"
BUILT_JSX = ROOT / ".cloud-native" / "frontend" / "src" / "pages" / "RemoteImport.jsx"
NAMES = {"_RemoteImportCancelled", "_remote_target_name", "_remote_job_summary", "_REMOTE_ACTIVE",
         "rapidseedbox_cancel", "_rapidseedbox_import_job", "require_admin", "_serialize_job",
         "_remote_cancel_is_stale", "_remote_settle_cancellation"}


class HTTPException(Exception):
    def __init__(self, status_code, detail=None):
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


def _source():
    return BUILT.read_text()


def _extract():
    tree = ast.parse(_source())
    nodes = []
    for node in tree.body:
        name = getattr(node, "name", None)
        if name is None and isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
        if name in NAMES:
            if hasattr(node, "decorator_list"):
                node.decorator_list = []
            nodes.append(node)
    found = {getattr(n, "name", None) or n.targets[0].id for n in nodes}
    missing = NAMES - found
    if missing:
        raise AssertionError("missing in build: %s" % sorted(missing))
    return ast.Module(body=nodes, type_ignores=[])


class AsyncColl:
    def __init__(self, coll):
        self.coll = coll

    async def find_one(self, *a, **k):
        return self.coll.find_one(*a, **k)

    async def update_one(self, *a, **k):
        return self.coll.update_one(*a, **k)


class SerialPool:
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def map(self, fn, iterable):
        return map(fn, iterable)


@unittest.skipIf(mongomock is None, "mongomock not installed")
class SeedboxImportTests(unittest.TestCase):
    def setUp(self):
        self.client = mongomock.MongoClient()
        self.sync = self.client.kv
        self.put = mock.Mock(side_effect=lambda path, f, ct, size: {"path": path})
        self.downloads = []
        self.on_download = None
        self.tmpdirs = []

        async def get_current_user(request):
            if request is None:
                raise HTTPException(401, "Not authenticated")
            return request

        self.ns = {
            "sync_db": lambda: self.sync, "db": SimpleNamespace(import_jobs=AsyncColl(self.sync.import_jobs)),
            "ObjectId": ObjectId, "datetime": datetime, "timezone": timezone, "tempfile": tempfile, "os": os,
            "uuid": uuid, "MIME": {"jpg": "image/jpeg"}, "APP_NAME": "kv", "put_object_stream": self.put,
            "logger": logging.getLogger("seedbox-test"), "HTTPException": HTTPException, "Depends": lambda f: f,
            "get_current_user": get_current_user, "Request": object,
            "rapidseedbox_mod": SimpleNamespace(download_file=self._download),
        }
        exec(compile(_extract(), str(BUILT), "exec"), self.ns)

    def _download(self, item, tmpdir, progress=None):
        self.tmpdirs.append(tmpdir)
        index = len(self.downloads)
        self.downloads.append(item["file_id"])
        data = item["content"].encode()
        path = os.path.join(tmpdir, "f.jpg")
        with open(path, "wb") as fh:
            fh.write(data)
        if progress:
            progress(len(data), len(data))
        if self.on_download:
            self.on_download(index)
        return {"path": path, "ext": "jpg", "media_type": "image", "title": item["name"],
                "file_hash": hashlib.sha256(data).hexdigest()}

    def _job(self, items, **extra):
        doc = {"source": "rapidseedbox_import", "user_id": "admin1", "total": len(items), "done": 0, "failed": 0,
               "status": "running", "skipped_duplicates": 0, "cancel_requested": False,
               "items": [{"title": it["name"], "status": "queued", "media_id": None, "error": None, "pct": 0} for it in items],
               "created_at": datetime.now(timezone.utc).isoformat(), "updated_at": datetime.now(timezone.utc).isoformat()}
        doc.update(extra)
        return str(self.sync.import_jobs.insert_one(doc).inserted_id)

    def _run(self, items, job_id):
        with mock.patch("concurrent.futures.ThreadPoolExecutor", SerialPool):
            self.ns["_rapidseedbox_import_job"](items, "tag", "admin1", "admin", False, job_id)
        return self.sync.import_jobs.find_one({"_id": ObjectId(job_id)})

    @staticmethod
    def _items(*contents):
        return [{"file_id": "Shows/Set A/clip%d.jpg" % i, "name": "clip%d.jpg" % i, "content": c} for i, c in enumerate(contents)]

    # ---- cancel ---------------------------------------------------------
    def test_running_job_cancelled_mid_batch_stops_before_remaining_uploads(self):
        items = self._items("a", "b", "c")
        job_id = self._job(items)
        self.on_download = lambda i: i == 1 and self.sync.import_jobs.update_one(
            {"_id": ObjectId(job_id)}, {"$set": {"cancel_requested": True, "status": "cancelling"}})
        job = self._run(items, job_id)
        self.assertEqual(self.put.call_count, 1)
        self.assertEqual(self.downloads, ["Shows/Set A/clip0.jpg", "Shows/Set A/clip1.jpg"])
        self.assertEqual([it["status"] for it in job["items"]], ["done", "cancelled", "queued"])
        self.assertEqual((job["status"], job["done"], job["failed"]), ("cancelled", 1, 0))
        self.assertIsNone(job["current_file"])
        self.assertEqual(self.sync.media.count_documents({}), 1)
        self.assertTrue(all(not os.path.exists(d) for d in self.tmpdirs))
        self.assertEqual(self.sync.remote_hash_claims.count_documents({}), 0)

    def test_job_cancelled_before_start_uploads_nothing(self):
        items = self._items("a", "b")
        job_id = self._job(items, cancel_requested=True, status="cancelling")
        job = self._run(items, job_id)
        self.assertEqual(self.downloads, [])
        self.put.assert_not_called()
        self.assertEqual(job["status"], "cancelled")

    def _cancel(self, job_id, user=None):
        user = user or {"_id": "admin1", "role": "admin"}
        return asyncio.run(self.ns["rapidseedbox_cancel"](job_id, user))

    def test_cancel_endpoint_states(self):
        fresh = self._job(self._items("a"))
        self.assertEqual(self._cancel(fresh)["status"], "cancelling")
        row = self.sync.import_jobs.find_one({"_id": ObjectId(fresh)})
        self.assertTrue(row["cancel_requested"])
        old = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        stale = self._job(self._items("a"), updated_at=old)
        self.assertEqual(self._cancel(stale)["status"], "cancelled")
        for status in ("queued", "interrupted"):
            self.assertEqual(self._cancel(self._job(self._items("a"), status=status))["status"], "cancelled")
        for status in ("completed", "failed", "cancelled"):
            jid = self._job(self._items("a"), status=status)
            self.assertEqual(self._cancel(jid)["status"], status)
            self.assertFalse(self.sync.import_jobs.find_one({"_id": ObjectId(jid)})["cancel_requested"])

    def test_cancel_endpoint_unknown_jobs_404(self):
        other = str(self.sync.import_jobs.insert_one({"source": "url_import", "status": "running"}).inserted_id)
        for jid in ("not-an-id", str(ObjectId()), other):
            with self.assertRaises(HTTPException) as ctx:
                self._cancel(jid)
            self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(self.sync.import_jobs.find_one({"_id": ObjectId(other)})["status"], "running")

    def test_cancel_route_requires_admin(self):
        tree = ast.parse(_source())
        route = next(n for n in tree.body if getattr(n, "name", None) == "rapidseedbox_cancel")
        deco = ast.unparse(route.decorator_list[0])
        self.assertIn('api_router.post', deco)
        self.assertIn('/rapidseedbox/jobs/{job_id}/cancel', deco)
        self.assertEqual(ast.unparse(route.args.defaults[-1]), "Depends(require_admin)")
        require_admin = self.ns["require_admin"]
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(require_admin(None))
        self.assertEqual(ctx.exception.status_code, 401)
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(require_admin({"_id": "m1", "role": "member"}))
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(asyncio.run(require_admin({"_id": "a", "role": "admin"}))["role"], "admin")

    # ---- duplicates -----------------------------------------------------
    def test_matching_hash_skips_upload_and_counts_duplicate(self):
        digest = hashlib.sha256(b"dup").hexdigest()
        existing = self.sync.media.insert_one({"file_hash": digest, "author_id": "someone-else", "is_deleted": False}).inserted_id
        items = self._items("dup", "new")
        job = self._run(items, self._job(items))
        self.assertEqual(self.put.call_count, 1)
        self.assertEqual(job["skipped_duplicates"], 1)
        self.assertEqual((job["done"], job["status"]), (2, "completed"))
        self.assertTrue(job["items"][0]["duplicate"])
        self.assertEqual(job["items"][0]["media_id"], str(existing))
        self.assertNotIn("duplicate", job["items"][1])
        new = self.sync.media.find_one({"source": "rapidseedbox_import"})
        self.assertEqual(new["file_hash"], hashlib.sha256(b"new").hexdigest())
        self.assertEqual(self.sync.media.count_documents({}), 2)

    def test_deleted_media_does_not_block_reimport(self):
        digest = hashlib.sha256(b"gone").hexdigest()
        self.sync.media.insert_one({"file_hash": digest, "author_id": "admin1", "is_deleted": True})
        items = self._items("gone")
        job = self._run(items, self._job(items))
        self.assertEqual(self.put.call_count, 1)
        self.assertEqual(job["skipped_duplicates"], 0)
        self.assertEqual(self.sync.media.count_documents({"file_hash": digest, "is_deleted": False}), 1)

    def test_rerun_of_same_file_is_detected_by_saved_hash(self):
        items = self._items("same")
        self._run(items, self._job(items))
        job = self._run(items, self._job(items))
        self.assertEqual(self.put.call_count, 1)
        self.assertEqual(job["skipped_duplicates"], 1)

    # ---- file/folder visibility ----------------------------------------
    def test_target_name_and_summary(self):
        target = self.ns["_remote_target_name"]
        self.assertEqual(target([{"type": "folder", "folder_id": "Shows/Set A", "name": "Set A"}], []), "Set A")
        files = self._items("a", "b")
        self.assertEqual(target(files, files), "2 items in Shows/Set A")
        summary = self.ns["_remote_job_summary"]
        row = {"_id": ObjectId(), "status": "running", "total": 3, "done": 1, "failed": 0, "skipped_duplicates": 1,
               "target_name": "Set A", "source_paths": ["Shows/Set A"], "current_file": "Shows/Set A/clip1.jpg"}
        out = summary(row)
        self.assertEqual((out["target_name"], out["current_file"], out["skipped_duplicates"]),
                         ("Set A", "Shows/Set A/clip1.jpg", 1))
        done = summary({**row, "status": "completed"})
        self.assertIsNone(done["current_file"])

    def test_summary_backward_compatible_with_old_jobs(self):
        summary = self.ns["_remote_job_summary"]
        legacy = {"_id": ObjectId(), "status": "completed", "total": 2, "done": 2, "failed": 0,
                  "remote_items": [{"file_id": "Old/Folder/x.mp4"}], "items": [{"title": "x.mp4"}]}
        out = summary(legacy)
        self.assertEqual(out["target_name"], "Old/Folder")
        self.assertEqual((out["skipped_duplicates"], out["source_paths"], out["current_file"]), (0, [], None))
        self.assertEqual(summary({"_id": ObjectId(), "status": "failed", "items": [{"title": "one.jpg"}]})["target_name"], "one.jpg")
        self.assertEqual(summary({"_id": ObjectId(), "status": "failed"})["target_name"], "RapidSeedbox import")

    def test_running_job_records_current_file(self):
        items = self._items("a", "b")
        job_id = self._job(items)
        seen = []
        self.on_download = lambda i: seen.append(self.sync.import_jobs.find_one({"_id": ObjectId(job_id)})["current_file"])
        job = self._run(items, job_id)
        self.assertEqual(seen, ["Shows/Set A/clip0.jpg", "Shows/Set A/clip1.jpg"])
        self.assertIsNone(job["current_file"])
        polled = self.ns["_serialize_job"]({**job, "target_name": "Set A"})
        self.assertEqual((polled["target_name"], polled["skipped_duplicates"]), ("Set A", 0))
        self.assertIn("current_file", polled)

    def test_built_route_and_ui_ship(self):
        src = _source()
        self.assertIn('"target_name": _remote_target_name(raw_items, items)', src)
        self.assertIn('"remote_items":{"$slice":1}', src)
        self.assertIn('create_index("file_hash"', src)
        jsx = BUILT_JSX.read_text()
        for needle in ("/rapidseedbox/jobs/", "}/cancel", "rapidseedbox-cancel", "rapidseedbox-current-file",
                       "rapidseedbox-duplicates", "h.target_name", "min-h-[44px]"):
            self.assertIn(needle, jsx)


if __name__ == "__main__":
    unittest.main()
