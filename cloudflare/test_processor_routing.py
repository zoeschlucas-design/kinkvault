import unittest
from datetime import datetime, timedelta, timezone
from cloudflare import job_reliability as rules


class ProcessorRoutingTests(unittest.TestCase):
    def test_ai_routes(self):
        for kind in ("data-config", "ai", "ai-retag", "titles", "untitled", "scenes"):
            with self.subTest(kind=kind):
                self.assertEqual(rules.processor_role(kind), "ai")

    def test_media_routes(self):
        for kind in ("thumb", "thumbs", "thumbnails", "dupehash", "pixelscan"):
            with self.subTest(kind=kind):
                self.assertEqual(rules.processor_role(kind), "media")

    def test_unknown_and_self_managed_stay_local(self):
        for kind in (None, "", "unknown", "enhance", "pixeldelete", "categoryresort"):
            with self.subTest(kind=kind):
                self.assertEqual(rules.processor_role(kind), "web")

    def test_allowlists_disjoint(self):
        self.assertFalse(rules.AI_PROCESSOR_KINDS & rules.MEDIA_PROCESSOR_KINDS)

    def test_retry_bounds(self):
        self.assertEqual(rules.attempt_limit(8, False), 3)
        self.assertEqual(rules.attempt_limit(8, True), 8)
        self.assertEqual(rules.backoff_seconds(1), 30)
        self.assertEqual(rules.backoff_seconds(10), 600)
        self.assertEqual(rules.backoff_seconds(1, 900), 900)

    def test_stale_heartbeat(self):
        now = datetime.now(timezone.utc)
        job = {"status": "running", "updated_at": now - timedelta(minutes=3)}
        self.assertTrue(rules.is_stale(job, now))
        self.assertFalse(rules.is_stale(job, now, live=True))
        self.assertFalse(rules.is_stale(dict(job, status="done"), now))


class ExecutionClaimTests(unittest.TestCase):
    def test_competing_executors(self):
        import ast
        import threading
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        import os
        import uuid

        # Extract the actual generated function, avoiding application startup.
        source = Path(".cloud-native/backend/server.py").read_text()
        tree = ast.parse(source)
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_run_backfill")
        lock = threading.Lock()
        entered = threading.Event()
        release = threading.Event()
        calls = []
        row = {"job_id": "test", "kind": "ai", "status": "running", "dispatch_state": "ready", "target_processor": "ai"}

        class Collection:
            def find_one(self, query, projection=None):
                with lock:
                    return dict(row)

            def update_one(self, query, update):
                with lock:
                    for key, expected in query.items():
                        actual = row.get(key)
                        if isinstance(expected, dict):
                            if "$exists" in expected and (key in row) != expected["$exists"]:
                                return SimpleNamespace(modified_count=0)
                            if "$in" in expected and actual not in expected["$in"]:
                                return SimpleNamespace(modified_count=0)
                            if "$ne" in expected and actual == expected["$ne"]:
                                return SimpleNamespace(modified_count=0)
                        elif actual != expected:
                            return SimpleNamespace(modified_count=0)
                    row.update(update.get("$set", {}))
                    for key in update.get("$unset", {}):
                        row.pop(key, None)
                    return SimpleNamespace(modified_count=1)

        def execute(*args):
            calls.append(args[0])
            entered.set()
            if not release.wait(5):
                raise RuntimeError("Test timed out")

        namespace = {"sync_db": lambda: SimpleNamespace(backfill_jobs=Collection()),
                     "job_reliability": rules, "datetime": datetime, "timezone": timezone, "uuid": uuid,
                     "_run_backfill_claimed": execute}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "<generated claim>", "exec"), namespace)
        run = namespace["_run_backfill"]
        worker = lambda item: True
        with patch.dict(os.environ, {"KV_DISTRIBUTED_JOBS": "0"}):
            run("test", [], worker, executor="web")
            run("test", [], worker, executor="media")
            self.assertEqual(calls, [])
            row["cancel"] = True
            run("test", [], worker, executor="ai")
            self.assertEqual(calls, [])
            row.pop("cancel")
            row["target_processor"] = "media"
            run("test", [], worker, executor="ai")
            self.assertEqual(calls, [])
            row["target_processor"] = "ai"
            first = threading.Thread(target=run, args=("test", [], worker), kwargs={"executor": "ai"})
            first.start()
            try:
                self.assertTrue(entered.wait(3))
                contenders = [threading.Thread(target=run, args=("test", [], worker), kwargs={"executor": "ai"}) for _ in range(32)]
                for contender in contenders:
                    contender.start()
                for contender in contenders:
                    contender.join(3)
                    self.assertFalse(contender.is_alive())
                self.assertEqual(calls, ["test"])
                self.assertIn("execution_claim", row)
            finally:
                release.set()
                first.join(5)
            self.assertFalse(first.is_alive())
            self.assertNotIn("execution_claim", row)
            row.update(status="running", dispatch_state="ready", target_processor="ai")
            def fail(*args):
                raise RuntimeError("simulated executor failure")
            namespace["_run_backfill_claimed"] = fail
            with self.assertRaisesRegex(RuntimeError, "simulated executor failure"):
                run("test", [], worker, executor="ai")
            self.assertEqual(row["status"], "stopped")
            self.assertTrue(row["interrupted"])
            self.assertNotIn("execution_claim", row)



if __name__ == "__main__":
    unittest.main()
