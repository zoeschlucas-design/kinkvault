import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from backend import rapidseedbox


class RemoteFolderTests(unittest.TestCase):
    def test_nested_https_links(self):
        config = {"host": "https://files.example.seedbox.vip/downloads"}
        pages = {
            "": '<a href="/downloads/Parent/">Parent</a>',
            "Parent/": '<a href="https://files.example.seedbox.vip/downloads/Parent/Child/">Child</a>',
            "Parent/Child/": '<a href="Deep%20Folder/">Deep</a><a href="../">Up</a>',
            "Parent/Child/Deep Folder/": '<a href="clip.wmv">Video</a><a href="https://other.seedbox.vip/evil.mp4">External</a><a href="/downloads/outside.mp4">Outside</a>',
        }
        def response(config, relative, stream):
            from contextlib import nullcontext
            return nullcontext(SimpleNamespace(iter_content=lambda _: [pages[relative].encode()]))
        with patch.object(rapidseedbox, "_https_request", side_effect=response):
            files = rapidseedbox._collect_tree("", lambda folder: rapidseedbox._https_list(config, folder))
        self.assertEqual([f["file_id"] for f in files], ["Parent/Child/Deep Folder/clip.wmv"])

    def test_wmv_recognized(self):
        for name in ('clip.wmv', 'Clip.WMV', 'clip with spaces .wmv'):
            self.assertEqual(rapidseedbox.media_type(name), 'video')
        self.assertIsNone(rapidseedbox.media_type('clip.wmv.exe'))

    def test_recursive_scan_stops_at_limit_without_returning_partial_files(self):
        children = [{"id": "nested"}]
        listing = Mock(side_effect=[
            {"folders": children, "files": [{}] * 6000},
            {"folders": [], "files": [{}] * 4001},
        ])
        with self.assertRaisesRegex(rapidseedbox.ImportSelectionLimit, "10,000 photos and videos"):
            rapidseedbox._collect_tree("", listing)

    def test_limit_is_inclusive_and_duplicate_directories_are_visited_once(self):
        listing = Mock(side_effect=[
            {"folders": [{"id": "nested"}, {"id": "nested"}], "files": []},
            {"folders": [], "files": [{}] * 10000},
        ])
        self.assertEqual(len(rapidseedbox._collect_tree("", listing)), 10000)
        self.assertEqual(listing.call_count, 2)

    def test_collection_above_previous_limit(self):
        listing = Mock(return_value={"folders": [], "files": [{}] * 1730})
        self.assertEqual(len(rapidseedbox._collect_tree("", listing)), 1730)

    def test_generated_route_rejects_oversized_folder_before_job_creation(self):
        tree = ast.parse(Path(".cloud-native/backend/server.py").read_text())
        route = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef)
                     and n.name == "rapidseedbox_import")
        route.decorator_list = []

        class HTTPException(Exception):
            def __init__(self, status_code, detail):
                self.status_code, self.detail = status_code, detail

        tasks = Mock()
        namespace = {
            "RapidSeedboxImportReq": object, "BackgroundTasks": object,
            "Depends": lambda _: None, "require_admin": None, "HTTPException": HTTPException,
            "rapidseedbox_mod": SimpleNamespace(enabled=lambda: True, collect_folder_media=Mock(),
                check_file_limit=rapidseedbox.check_file_limit,
                ImportSelectionLimit=rapidseedbox.ImportSelectionLimit),
            "run_in_threadpool": AsyncMock(return_value=[{}] * 10001),
        }
        exec(compile(ast.Module(body=[route], type_ignores=[]), "<generated remote import>", "exec"), namespace)
        req = SimpleNamespace(items=[SimpleNamespace(model_dump=lambda: {"type": "folder", "folder_id": "nested"})])
        with self.assertRaises(HTTPException) as raised:
            asyncio.run(namespace["rapidseedbox_import"](req, tasks, {}))
        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn("Nothing was queued", raised.exception.detail)
        tasks.add_task.assert_not_called()


class RemoteCancellationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from datetime import datetime, timedelta, timezone
        from cloudflare.remote_import import REMOTE_JOB_HELPERS

        self.jobs = SimpleNamespace(update_one=AsyncMock(return_value=SimpleNamespace(modified_count=1)))
        self.scope = {"datetime": datetime, "timezone": timezone, "api_router": SimpleNamespace(
            post=lambda path: lambda f: f), "Depends": lambda _: None, "require_admin": None,
            "db": SimpleNamespace(import_jobs=self.jobs)}
        exec(REMOTE_JOB_HELPERS, self.scope)
        self.now = datetime.now(timezone.utc)
        self.row = {"_id": "archive-job", "status": "cancelling", "done": 565,
                    "updated_at": (self.now - timedelta(days=3)).isoformat(), "current_file": "pending"}

    async def test_stale_cancellation_preserves_completed_progress(self):
        result = await self.scope["_remote_settle_cancellation"](self.row)
        self.assertEqual((result["status"], result["done"], result["current_file"]), ("cancelled", 565, None))
        match, update = self.jobs.update_one.await_args.args
        self.assertEqual(match, {"_id": "archive-job", "source": "rapidseedbox_import",
                                 "status": "cancelling", "updated_at": self.row["updated_at"]})
        self.assertEqual(set(update["$set"]), {"status", "cancel_requested", "updated_at", "current_file"})

    async def test_recent_progress_and_terminal_states_are_untouched(self):
        reconcile = self.scope["_remote_settle_cancellation"]
        recent = {**self.row, "updated_at": self.now.isoformat()}
        self.assertEqual(await reconcile(recent), recent)
        completed = {**self.row, "status": "completed"}
        self.assertEqual(await reconcile(completed), completed)
        self.jobs.update_one.assert_not_awaited()

    async def test_concurrent_heartbeat_wins(self):
        self.jobs.update_one.return_value = SimpleNamespace(modified_count=0)
        self.assertEqual(await self.scope["_remote_settle_cancellation"](self.row), self.row)
