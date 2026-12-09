"""KV-018 background job reliability: retries, dead letter, stale jobs, resume, cost cap, concurrency, admin-only."""
import ast
import asyncio
import pathlib
import re
import sys
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from cloudflare import job_reliability as jr
from cloudflare import job_runtime as rt

try:
    import mongomock
except ImportError:  # pragma: no cover
    mongomock = None

BUILT = pathlib.Path(__file__).resolve().parent.parent / ".cloud-native"
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


class RulesTests(unittest.TestCase):
    def test_backoff_doubles_and_is_capped_and_honours_hints(self):
        self.assertEqual([jr.backoff_seconds(i) for i in (1, 2, 3, 4, 5, 6, 9)], [30, 60, 120, 240, 480, 600, 600])
        self.assertEqual(jr.backoff_seconds(1, hint=900), 900)

    def test_settings_are_clamped(self):
        got = jr.clean_settings({"max_attempts": 999, "max_concurrent_items": 0, "cost_cap_usd": -5, "junk": 1})
        self.assertEqual(got, {"max_attempts": 20, "max_concurrent_items": 1, "cost_cap_usd": 0.0})
        self.assertEqual(jr.clean_settings({"max_attempts": "x"})["max_attempts"], jr.DEFAULTS["max_attempts"])

    def test_attempt_limit_and_cost(self):
        self.assertEqual(jr.attempt_limit(8, True), 8)
        self.assertEqual(jr.attempt_limit(8, False), 3)
        self.assertEqual(jr.item_cost("dupehash"), 0.0)
        self.assertAlmostEqual(jr.item_cost("ai", "video"), 0.0012)
        self.assertTrue(jr.cap_reached(1.0, 1.0))
        self.assertFalse(jr.cap_reached(5.0, 0))

    def test_stale_detection(self):
        job = {"status": "running", "kind": "ai", "updated_at": NOW - timedelta(seconds=200)}
        self.assertTrue(jr.is_stale(job, NOW))
        self.assertFalse(jr.is_stale(job, NOW, live=True))
        self.assertFalse(jr.is_stale({**job, "updated_at": NOW - timedelta(seconds=30)}, NOW))
        self.assertTrue(jr.is_stale({**job, "cancel": True, "updated_at": NOW - timedelta(seconds=60)}, NOW))
        self.assertFalse(jr.is_stale({**job, "kind": "categoryresort"}, NOW))
        self.assertFalse(jr.is_stale({**job, "status": "done"}, NOW))
        self.assertTrue(jr.is_stale({"status": "running"}, NOW))

    def test_labels(self):
        self.assertEqual(jr.label({"status": "stopped", "interrupted": True}), "interrupted")
        self.assertEqual(jr.label({"status": "stopped", "paused_reason": "cost_cap"}), "paused")
        self.assertEqual(jr.label({"status": "running", "cancel": True}), "stopping")
        self.assertEqual(jr.label({"status": "paused", "kind": "enhance"}), "restarting")


class AsyncColl:
    """Async face over a mongomock collection, enough for the endpoints."""

    def __init__(self, coll):
        self.c = coll

    async def find_one(self, *a, **k):
        return self.c.find_one(*a, **k)

    async def update_one(self, *a, **k):
        return self.c.update_one(*a, **k)

    async def count_documents(self, *a, **k):
        return self.c.count_documents(*a, **k)

    def find(self, *a, **k):
        cur = self.c.find(*a, **k)

        class W:
            def sort(s, *x):
                nonlocal cur
                cur = cur.sort(*x)
                return s

            def limit(s, n):
                nonlocal cur
                cur = cur.limit(n)
                return s

            async def to_list(s, n):
                return list(cur)

            def __aiter__(s):
                it = iter(cur)

                async def gen():
                    for r in it:
                        yield r
                return gen()
        return W()


class AsyncDB:
    def __init__(self, database):
        self.d = database

    def __getattr__(self, name):
        return AsyncColl(self.d[name])


def _namespace(database, workers=()):
    from typing import Optional

    class HTTPException(Exception):
        def __init__(self, status_code, detail=None):
            self.status_code, self.detail = status_code, detail

    class BaseModel:
        def __init__(self, **kw):
            self.__dict__.update(kw)

        def dict(self):
            return dict(self.__dict__)

    class Router:
        def post(self, *_a, **_k):
            return lambda fn: fn
        get = post

    class App:
        """Only what the real app offers: Starlette 1.x has no add_event_handler (it crashed boot once)."""
        def on_event(self, name):
            return lambda fn: fn

    async def threadpool(fn, *a):
        return fn(*a)

    def cancelled(sync, job_id):
        j = sync.backfill_jobs.find_one({"job_id": job_id}, {"cancel": 1})
        return bool(j and j.get("cancel"))

    def create(kind, total, mode="fast"):
        import uuid
        job_id = uuid.uuid4().hex
        database.backfill_jobs.insert_one({"job_id": job_id, "kind": kind, "total": total, "processed": 0, "failed": 0, "skipped": [],
                                           "status": "running", "created_at": datetime.now(timezone.utc), "updated_at": datetime.now(timezone.utc)})
        return job_id

    ns = {"sync_db": lambda: database, "db": AsyncDB(database), "logger": type("L", (), {"warning": print, "error": lambda *a: None, "info": print})(),
          "datetime": datetime, "timezone": timezone, "timedelta": timedelta, "re": re, "threading": threading, "time": time,
          "_job_cancelled": cancelled, "_ai_reason": lambda e: str(e)[:200] or "processing failed", "_PERM": "PERM:",
          "_create_backfill_job": create, "api_router": Router(), "app": App(), "Depends": lambda f: f, "require_admin": object(),
          "require_staff": object(), "HTTPException": HTTPException, "BaseModel": BaseModel, "Optional": Optional,
          "StarletteResponse": type("R", (), {}), "run_in_threadpool": threadpool}
    ns.update({w.__name__: w for w in workers})
    sys.modules["job_reliability"] = jr
    try:
        exec(rt.RUNNER, ns)
        exec(rt.ENDPOINTS, ns)
    finally:
        del sys.modules["job_reliability"]
    return ns


@unittest.skipUnless(mongomock, "pip install mongomock")
class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.database = mongomock.MongoClient(tz_aware=True).db
        self.patches = [mock.patch("time.sleep", lambda s: None),
                        mock.patch.object(jr, "BACKOFF_BASE", 0), mock.patch.object(jr, "BACKOFF_CAP", 0)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def job(self, ns, kind, items, worker, workers=1, auto=True, settings=None):
        if settings:
            self.database.job_settings.update_one({"_id": "jobs"}, {"$set": settings}, upsert=True)
        ns["_JOB_CONF"]["value"] = None
        job_id = ns["_create_backfill_job"](kind, len(items), "sequential")
        ns["_run_backfill"](job_id, items, worker, workers, 0.0, auto)
        return job_id, self.database.backfill_jobs.find_one({"job_id": job_id})

    def items(self, n, **extra):
        return [{"id": "i%d" % i, "title": "t%d" % i, "media_type": "image", **extra} for i in range(n)]

    def test_success_marks_items_done_and_adds_estimated_cost(self):
        def good_worker(m):
            return True
        ns = _namespace(self.database, [good_worker])
        job_id, j = self.job(ns, "ai", self.items(5), good_worker)
        self.assertEqual((j["status"], j["processed"], j["failed"]), ("done", 5, 0))
        self.assertAlmostEqual(j["est_cost_usd"], 0.002)
        self.assertEqual(self.database.backfill_job_items.count_documents({"job_id": job_id, "status": "done"}), 5)
        self.assertEqual(ns["_JOB_LIVE"], set())
        self.assertTrue(j["resumable"])

    def test_transient_failure_retries_then_succeeds(self):
        calls = {}

        def flaky_worker(m):
            calls[m["id"]] = calls.get(m["id"], 0) + 1
            return True if calls[m["id"]] >= 3 else "Gemini rate limit / quota reached"
        ns = _namespace(self.database, [flaky_worker])
        job_id, j = self.job(ns, "dupehash", self.items(1), flaky_worker)
        self.assertEqual((j["status"], j["failed"], j.get("recovered")), ("done", 0, 1))
        self.assertEqual(calls["i0"], 3)
        self.assertEqual(self.database.backfill_job_items.find_one({"job_id": job_id})["attempts"], 3)

    def test_gives_up_at_max_attempts_and_keeps_the_item_in_the_dead_letter_list(self):
        calls = []

        def bad_worker(m):
            calls.append(1)
            return "temporarily unavailable"
        ns = _namespace(self.database, [bad_worker])
        job_id, j = self.job(ns, "dupehash", self.items(1), bad_worker, settings={"max_attempts": 4})
        self.assertEqual(len(calls), 4)
        self.assertEqual((j["status"], j["failed"]), ("done", 1))
        item = self.database.backfill_job_items.find_one({"job_id": job_id})
        self.assertEqual((item["status"], item["attempts"], item["dead"]), ("failed", 4, True))
        self.assertTrue(j["skipped"][0]["dead"])

    def test_permanent_failures_are_not_retried(self):
        calls = []

        def broken_worker(m):
            calls.append(1)
            return "PERM:original file missing in storage"
        ns = _namespace(self.database, [broken_worker])
        _, j = self.job(ns, "dupehash", self.items(1), broken_worker)
        self.assertEqual(len(calls), 1)
        self.assertTrue(j["skipped"][0]["permanent"])

    def test_jobs_without_auto_retry_stop_at_three_attempts(self):
        calls = []

        def bad_worker(m):
            calls.append(1)
            return "oops"
        ns = _namespace(self.database, [bad_worker])
        self.job(ns, "pixelscan", self.items(1), bad_worker, auto=False, settings={"max_attempts": 9})
        self.assertEqual(len(calls), 3)

    def test_cost_cap_pauses_and_resume_needs_more_allowance(self):
        seen = []

        def ai_worker(m):
            seen.append(m["id"])
            return True
        ns = _namespace(self.database, [ai_worker])
        job_id, j = self.job(ns, "ai", self.items(30), ai_worker, settings={"cost_cap_usd": 0.01})
        self.assertEqual((j["status"], j["paused_reason"]), ("stopped", "cost_cap"))
        paused_at = len(seen)
        self.assertIn(paused_at, (25, 26))  # about 25 x 0.0004 reaches the 0.01 cap
        self.assertEqual(jr.label(j), "paused")
        code, detail = ns["_job_resume"](job_id)
        self.assertEqual(code, 409)
        self.assertIn("Cost cap", detail)
        code, left = ns["_job_resume"](job_id, extra_cost=1.0)
        self.assertEqual((code, left), (200, 30 - paused_at))
        for _ in range(100):
            if self.database.backfill_jobs.find_one({"job_id": job_id})["status"] == "done":
                break
            time.sleep(0.05) if False else threading.Event().wait(0.05)
        j = self.database.backfill_jobs.find_one({"job_id": job_id})
        self.assertEqual(j["status"], "done")
        self.assertEqual(sorted(seen), sorted("i%d" % i for i in range(30)))  # nothing done twice

    def test_concurrency_limit_holds_across_workers(self):
        state = {"now": 0, "peak": 0}
        lock = threading.Lock()

        def slow_worker(m):
            with lock:
                state["now"] += 1
                state["peak"] = max(state["peak"], state["now"])
            threading.Event().wait(0.02)
            with lock:
                state["now"] -= 1
            return True
        ns = _namespace(self.database, [slow_worker])
        self.job(ns, "dupehash", self.items(12), slow_worker, workers=8, settings={"max_concurrent_items": 2})
        self.assertLessEqual(state["peak"], 2)

    def test_stale_jobs_are_marked_interrupted_and_live_ones_left_alone(self):
        old, fresh = NOW - timedelta(minutes=10), datetime.now(timezone.utc)
        j = self.database.backfill_jobs
        j.insert_many([
            {"job_id": "dead", "kind": "ai", "status": "running", "updated_at": datetime.now(timezone.utc) - timedelta(minutes=5)},
            {"job_id": "fresh", "kind": "ai", "status": "running", "updated_at": fresh},
            {"job_id": "alive", "kind": "ai", "status": "retrying", "updated_at": datetime.now(timezone.utc) - timedelta(minutes=5)},
            {"job_id": "stopping", "kind": "ai", "status": "running", "cancel": True, "updated_at": datetime.now(timezone.utc) - timedelta(seconds=60)},
            {"job_id": "slow", "kind": "categoryresort", "status": "running", "updated_at": datetime.now(timezone.utc) - timedelta(minutes=5)},
            {"job_id": "sr", "kind": "enhance", "status": "running", "updated_at": datetime.now(timezone.utc) - timedelta(minutes=30)},
            {"job_id": "done", "kind": "ai", "status": "done", "updated_at": datetime.now(timezone.utc) - timedelta(hours=5)},
        ])
        ns = _namespace(self.database)
        ns["_JOB_LIVE"].add("alive")
        self.assertEqual(ns["_jobs_mark_stale"](self.database), 2)
        get = lambda i: j.find_one({"job_id": i})
        self.assertEqual((get("dead")["status"], get("dead")["interrupted"]), ("stopped", True))
        self.assertEqual(jr.label(get("dead")), "interrupted")
        self.assertEqual(get("stopping")["status"], "stopped")
        self.assertNotIn("interrupted", get("stopping"))
        for name, status in (("fresh", "running"), ("alive", "retrying"), ("slow", "running"), ("sr", "running"), ("done", "done")):
            self.assertEqual(get(name)["status"], status, name)

    def test_stop_finishes_a_job_whose_worker_died(self):
        self.database.backfill_jobs.insert_one({"job_id": "x", "kind": "ai", "status": "running",
                                                "updated_at": datetime.now(timezone.utc) - timedelta(minutes=4)})
        ns = _namespace(self.database)
        out = asyncio.run(ns["admin_backfill_stop"]("x", {"_id": "s"}))
        self.assertEqual(out["status"], "stopped")
        status = asyncio.run(ns["admin_backfill_status"]("x", {"_id": "s"}))
        self.assertEqual(status["status"], "stopped")
        self.assertEqual(asyncio.run(ns["admin_backfill_active"]({"_id": "s"})), [])

    def test_resume_after_restart_runs_only_unfinished_items(self):
        seen = []

        def ai_worker(m):
            seen.append(m["id"])
            return True
        ns = _namespace(self.database, [ai_worker])
        # A job that died after finishing i0 and i1.
        self.database.backfill_jobs.insert_one({"job_id": "r", "kind": "dupehash", "status": "stopped", "interrupted": True, "resumable": True,
                                                "worker": "ai_worker", "params": {"workers": 1, "pace": 0, "auto_retry": True},
                                                "total": 4, "processed": 2, "failed": 0, "skipped": [], "updated_at": NOW})
        for i, status in enumerate(("done", "done", "pending", "pending")):
            self.database.backfill_job_items.insert_one({"job_id": "r", "id": "i%d" % i, "status": status, "attempts": 1,
                                                         "item": {"id": "i%d" % i, "media_type": "image"}})
        code, left = ns["_job_resume"]("r")
        self.assertEqual((code, left), (200, 2))
        for _ in range(100):
            if self.database.backfill_jobs.find_one({"job_id": "r"})["status"] == "done":
                break
            threading.Event().wait(0.05)
        j = self.database.backfill_jobs.find_one({"job_id": "r"})
        self.assertEqual((j["status"], j["processed"]), ("done", 4))
        self.assertNotIn("interrupted", j)
        self.assertEqual(sorted(seen), ["i2", "i3"])
        self.assertEqual(ns["_job_resume"]("r")[0], 409)  # nothing left to do

    def test_retry_failed_runs_only_failed_items_as_a_new_job(self):
        seen = []

        def ai_worker(m):
            seen.append(m["id"])
            return True
        ns = _namespace(self.database, [ai_worker])
        self.database.backfill_jobs.insert_one({"job_id": "f", "kind": "dupehash", "status": "done", "resumable": True, "worker": "ai_worker",
                                                "params": {"workers": 1, "pace": 0, "auto_retry": True}, "failed": 2, "updated_at": NOW})
        rows = [("a", "done", False), ("b", "failed", False), ("c", "failed", True)]
        for i, status, permanent in rows:
            self.database.backfill_job_items.insert_one({"job_id": "f", "id": i, "status": status, "permanent": permanent, "dead": True,
                                                         "attempts": 8, "item": {"id": i, "media_type": "image"}})
        out = asyncio.run(ns["admin_job_retry_failed"]("f", ns["JobRetryReq"](include_permanent=False), {"_id": "adm"}))
        self.assertEqual(out["queued"], 1)
        for _ in range(100):
            if self.database.backfill_jobs.find_one({"job_id": out["job_id"]})["status"] == "done":
                break
            threading.Event().wait(0.05)
        self.assertEqual(seen, ["b"])
        self.assertEqual(self.database.backfill_jobs.find_one({"job_id": out["job_id"]})["retry_of"], "f")
        listing = asyncio.run(ns["admin_job_failures"]("f", type("R", (), {"headers": {}})(), {"_id": "adm"}))
        self.assertEqual(sorted(i["id"] for i in listing["items"]), ["b", "c"])


class StructureTests(unittest.TestCase):
    def test_new_routes_are_admin_only_and_never_cached(self):
        tree = ast.parse(rt.ENDPOINTS)
        for fn in [n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.decorator_list]:
            dec = ast.unparse(fn.decorator_list[0])
            args = ast.unparse(fn.args)
            if "/admin/jobs" in dec:
                self.assertIn("Depends(require_admin)", args, fn.name)
            else:
                self.assertIn("Depends(require_staff)", args, fn.name)  # the three existing job routes keep their access level
        self.assertIn("private, no-store", rt.ENDPOINTS)

    def test_runner_keeps_its_signature_and_the_loader_is_whitelisted(self):
        self.assertIn("def _run_backfill(job_id: str, payload: list, worker, max_workers: int = 3, pace_seconds: float = 0.0,", rt.RUNNER)
        self.assertIn('endswith("_worker")', rt.ENDPOINTS)

    def test_startup_hook_uses_only_apis_the_app_already_uses(self):
        self.assertNotIn("app.add_event_handler(", rt.ENDPOINTS)
        self.assertIn('app.on_event("startup")', rt.ENDPOINTS)

    def test_patch_targets_match_exactly_once(self):
        server = "x\n" + rt.START_RUN + "old\n" + rt.END_RUN + "y\n" + rt.START_EP + "old\n" + rt.END_EP
        out = rt.patch_server(server)
        self.assertIn("_jobs_mark_stale", out)
        self.assertNotIn("old\n", out)
        with self.assertRaises(RuntimeError):
            rt.patch_server(server.replace(rt.END_RUN, "def _other():\n"))


@unittest.skipUnless((BUILT / "backend/server.py").exists(), "run python3 cloudflare_build.py first")
class GeneratedBackendTests(unittest.TestCase):
    def test_runner_routes_and_panel_are_installed(self):
        server = (BUILT / "backend/server.py").read_text(encoding="utf-8")
        compile(server, "server.py", "exec")
        for route in ("/admin/jobs", "/admin/jobs/settings", "/admin/jobs/{job_id}/failures", "/admin/jobs/{job_id}/retry-failed",
                      "/admin/jobs/{job_id}/resume"):
            self.assertIn(route, server)
        self.assertEqual(server.count("def _run_backfill("), 1)
        self.assertNotIn("app.add_event_handler(", server)
        self.assertEqual(server.count('"/admin/backfill-stop/{job_id}"'), 1)
        self.assertTrue((BUILT / "backend/job_reliability.py").exists())
        admin = (BUILT / "frontend/src/pages/Admin.jsx").read_text(encoding="utf-8")
        self.assertIn("<JobsPanel />", admin)
        component = (BUILT / "frontend/src/components/JobsPanel.jsx").read_text(encoding="utf-8")
        self.assertIn('size={30} color="#0066FF"', component)


if __name__ == "__main__":
    unittest.main()
