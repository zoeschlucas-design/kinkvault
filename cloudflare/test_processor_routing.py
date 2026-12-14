import unittest
from datetime import datetime, timedelta, timezone
from cloudflare import job_reliability as rules


class ProcessorRoutingTests(unittest.TestCase):
    def test_ai_routes(self):
        for kind in ("data-config", "ai", "ai-retag", "titles", "untitled", "scenes", "media-analysis", "studio-detection"):
            with self.subTest(kind=kind):
                self.assertEqual(rules.processor_role(kind), "ai")

    def test_media_routes(self):
        for kind in ("thumb", "thumbs", "thumbnails", "dupehash", "pixelscan", "upload-media", "video-conversion"):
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


class ResourceAdmissionTests(unittest.TestCase):
    def test_pressure_hysteresis_does_not_spread_between_signals(self):
        import ast
        from pathlib import Path

        tree = ast.parse(Path(".cloud-native/backend/server.py").read_text())
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name == "_kri_local_signals")
        namespace = {}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "<generated pressure>", "exec"), namespace)
        signals = namespace["_kri_local_signals"]
        self.assertEqual(signals([], 5, 8, 375), [])
        self.assertEqual(signals(["cpu"], 5, 8, 375), [])
        self.assertEqual(signals([], 20, 45, 520), ["database"])
        self.assertEqual(signals(["database"], 20, 45, 375), ["database"])
        self.assertEqual(signals(["database"], 20, 45, 249), [])
        self.assertEqual(signals([], 90, 83, 100), ["cpu", "memory"])
        self.assertEqual(signals(["cpu", "memory"], 69, 73, 100), ["memory"])


    def test_slow_first_ping_is_confirmed_on_warm_connection(self):
        import ast
        from contextlib import nullcontext
        import sys
        import threading
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        tree = ast.parse(Path(".cloud-native/backend/server.py").read_text())
        selected = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                    and node.name in {"_kri_pressure", "_kri_local_signals"}]
        ns = {"_KRI_LOCK": threading.Lock(), "_KRI_STATE": {"expires": 0, "signals": []}}
        exec(compile(ast.Module(body=selected, type_ignores=[]), "<generated pressure>", "exec"), ns)
        db = Mock()
        db.kri_policy.find_one.return_value = None
        clock = Mock(side_effect=[1.0, 1.1, 1.8, 1.9, 2.0, 2.1])
        modules = {
            "psutil": SimpleNamespace(cpu_percent=lambda **_: 5, virtual_memory=lambda: SimpleNamespace(percent=8)),
            "pymongo": SimpleNamespace(timeout=lambda _: nullcontext(), errors=SimpleNamespace(PyMongoError=RuntimeError)),
        }
        with patch.dict(sys.modules, modules), patch.dict("os.environ", {"KV_PROCESSOR_ROLE": "ai"}), patch("time.monotonic", clock):
            outcome = ns["_kri_pressure"](db)
        self.assertFalse(outcome["limited"])
        self.assertAlmostEqual(outcome["db_ms"], 100)
        self.assertEqual(db.command.call_count, 2)


class BackfillReviewTests(unittest.TestCase):
    def test_ai_seeks_use_requested_times_and_stay_inside_short_clips(self):
        import ast
        from pathlib import Path
        from unittest.mock import Mock, call

        tree = ast.parse(Path(".cloud-native/backend/server.py").read_text())
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name == "_video_frames")
        frame = object()
        sampler = Mock(side_effect=[frame, frame, frame, frame, None, frame])
        duration = Mock(side_effect=[90, 55, 0.6])
        ns = {"_video_frame_source": lambda _: "local.mp4", "_video_duration": duration,
              "_frame_at": sampler}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "<generated frames>", "exec"), ns)
        self.assertEqual(ns["_video_frames"]("example.mp4", "mp4", n=None), [frame, frame, frame])
        self.assertEqual(ns["_video_frames"]("medium.mp4", "mp4", n=None), [frame])
        self.assertEqual(ns["_video_frames"]("short.mp4", "mp4", n=None), [frame])
        self.assertEqual(sampler.call_args_list, [call("local.mp4", ts) for ts in (30, 45, 60, 30, 45, 0.3)])

        sampler.reset_mock()
        sampler.side_effect = [None, None, None, frame]
        ns["_video_frame_source"] = lambda _: "https://r2.example.test/clip.mp4"
        self.assertEqual(ns["_video_frames"]("remote.mp4", "mp4", n=None), [frame])
        self.assertEqual(sampler.call_args_list,
                         [call("https://r2.example.test/clip.mp4", ts) for ts in (30, 45, 60, 0.0)])
        self.assertEqual(duration.call_count, 3)

    def test_video_larger_than_cache_uses_trusted_signed_range_source(self):
        import ast
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import Mock

        tree = ast.parse(Path(".cloud-native/backend/server.py").read_text())
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name == "_video_frame_source")
        client = Mock()
        client.head_object.return_value = {"ContentLength": 1_572_323_629}
        client.generate_presigned_url.return_value = "https://r2.example.test/archive/video.mp4?test"
        cache = Mock(return_value="local-video.mp4")
        ns = {"os": SimpleNamespace(environ={"R2_BUCKET_NAME": "archive",
                                              "R2_ENDPOINT_URL": "https://r2.example.test"}),
              "init_storage": lambda: client, "_norm_key": str, "ensure_cached": cache,
              "_cache_budget": lambda: 500 * 1024**2}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "<generated source>", "exec"), ns)
        self.assertEqual(ns["_video_frame_source"]("video.mp4"), client.generate_presigned_url.return_value)
        cache.assert_not_called()
        client.generate_presigned_url.assert_called_once_with(
            "get_object", Params={"Bucket": "archive", "Key": "video.mp4"}, ExpiresIn=300)
        client.generate_presigned_url.return_value = "https://untrusted.example.test/video.mp4"
        with self.assertRaises(ValueError):
            ns["_video_frame_source"]("video.mp4")
        client.head_object.return_value = {"ContentLength": 1024}
        self.assertEqual(ns["_video_frame_source"]("video.mp4"), "local-video.mp4")
        cache.assert_called_once_with("video.mp4")

    def test_frame_decoder_pipes_output_and_limits_threads(self):
        import ast
        import io
        import logging
        import subprocess
        from pathlib import Path
        from types import SimpleNamespace
        from typing import Optional
        from unittest.mock import MagicMock, Mock

        tree = ast.parse(Path(".cloud-native/backend/server.py").read_text())
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name == "_frame_at")
        result = Mock(return_value=SimpleNamespace(returncode=0, stdout=b"frame"))
        image = MagicMock()
        ns = {"_run_ffmpeg": result, "_ffmpeg_bin": lambda: "bundled",
              "THUMB_MAX": 640, "Image": image, "Optional": Optional,
              "subprocess": subprocess, "io": io, "logger": logging.getLogger()}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "<generated decoder>", "exec"), ns)
        self.assertIsNotNone(ns["_frame_at"]("shared-cache.mp4", 20, binary="ffmpeg"))
        command = result.call_args.args[0]
        self.assertEqual(command[0], "ffmpeg")
        self.assertEqual(command[-1], "pipe:1")
        self.assertEqual(command[command.index("-threads") + 1], "1")
        self.assertEqual(command[command.index("-ss") + 1], "20.00")
        self.assertEqual(result.call_args.kwargs["timeout"], 25)

    def test_empty_ai_result_does_not_imply_invalid_media(self):
        import ast
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import Mock

        tree = ast.parse(Path(".cloud-native/backend/server.py").read_text())
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name == "_ai_backfill_review")
        media = Mock()
        media.find_one.side_effect = [{"ai_metadata_status": "no_metadata"},
                                      {"ai_metadata_status": "unreadable"}, None]
        ns = {"sync_db": lambda: SimpleNamespace(media=media), "ObjectId": str, "_PERM": "PERM:"}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "<generated review>", "exec"), ns)
        item = {"id": "test", "storage_path": "test.jpg"}
        self.assertIn("media was decoded", ns["_ai_backfill_review"](item))
        self.assertIn("Review the original", ns["_ai_backfill_review"](item))
        self.assertIn("Media changed", ns["_ai_backfill_review"](item))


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
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                     and node.name in ("_run_backfill", "_processor_ready_filter")]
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
                        if key == "$or":
                            if not any(all(
                                row.get(field) is not None and row[field] <= value["$lte"]
                                if isinstance(value, dict) else row.get(field) == value
                                for field, value in branch.items()) for branch in expected):
                                return SimpleNamespace(modified_count=0)
                        elif isinstance(expected, dict):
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

        def execute(*args, **kwargs):
            calls.append(args[0])
            entered.set()
            if not release.wait(5):
                raise RuntimeError("Test timed out")

        namespace = {"sync_db": lambda: SimpleNamespace(backfill_jobs=Collection()),
                     "job_reliability": rules, "datetime": datetime, "timezone": timezone, "uuid": uuid,
                     "_run_backfill_claimed": execute}
        exec(compile(ast.Module(body=functions, type_ignores=[]), "<generated claim>", "exec"), namespace)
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
            def fail(*args, **kwargs):
                raise RuntimeError("simulated executor failure")
            namespace["_run_backfill_claimed"] = fail
            with self.assertRaisesRegex(RuntimeError, "simulated executor failure"):
                run("test", [], worker, executor="ai")
            self.assertEqual(row["status"], "stopped")
            self.assertTrue(row["interrupted"])
            self.assertNotIn("execution_claim", row)

            from datetime import timedelta
            due = datetime.now(timezone.utc) + timedelta(minutes=5)
            retry = {"status": "retrying", "retry_round": 2, "retry_due_at": due}
            namespace["_run_backfill_claimed"] = lambda *args, **kwargs: retry
            row.update(status="running", dispatch_state="ready")
            run("test", [], worker, executor="ai")
            self.assertEqual(row["dispatch_state"], "ready")
            self.assertEqual(row["status"], "retrying")
            self.assertNotIn("execution_claim", row)
            rounds = []
            namespace["_run_backfill_claimed"] = lambda *args, **kwargs: rounds.append(kwargs["ready_round"])
            run("test", [], worker, executor="ai")
            self.assertEqual(rounds, [])
            row["retry_due_at"] = due - timedelta(minutes=10)
            run("test", [], worker, executor="ai")
            self.assertEqual(rounds, [2])
            self.assertNotIn("execution_claim", row)
            self.assertNotIn("retry_due_at", row)



class ProcessorCapacityTests(unittest.TestCase):
    def test_ai_accepts_three_jobs_and_media_accepts_one(self):
        import ast
        import threading
        import logging
        import time
        from pathlib import Path
        from types import SimpleNamespace

        tree = ast.parse(Path(".cloud-native/backend/server.py").read_text())
        names = {"_processor_capacity", "_processor_accept", "_processor_claim_slot", "_processor_ready_filter"}
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
        for role, capacity in (("ai", 3), ("media", 1)):
            with self.subTest(role=role):
                release = threading.Event()
                slots = {}
                threads = []
                lock = threading.Lock()

                def take(executor, accepted):
                    namespace["_processor_claim_slot"](accepted, kind=executor)
                    accepted.set()
                    release.wait(5)
                    return {"stage": "idle"}

                def startable_thread(*args, **kwargs):
                    thread = threading.Thread(*args, **kwargs)
                    threads.append(thread)
                    return thread

                namespace = {"threading": SimpleNamespace(Event=threading.Event, Thread=startable_thread),
                             "logger": logging.getLogger(__name__), "datetime": datetime, "timezone": timezone,
                             "_processor_slots": slots, "_PROCESSOR_LOCK": lock, "_processor_take": take,
                             "sync_db": lambda: SimpleNamespace(backfill_jobs=SimpleNamespace(find_one=lambda *args: None))}
                exec(compile(ast.Module(body=functions, type_ignores=[]), "<generated slots>", "exec"), namespace)
                accept = namespace["_processor_accept"]
                try:
                    for available in reversed(range(capacity)):
                        self.assertEqual(accept(role)["free_slots"], available)
                    self.assertEqual(accept(role)["stage"], "busy")
                    with lock:
                        self.assertEqual([slot["kind"] for slot in slots.values()], [role] * capacity)
                finally:
                    release.set()
                    for thread in threads:
                        thread.join(5)
                        self.assertFalse(thread.is_alive())
                deadline = time.monotonic() + 2
                while slots and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertFalse(slots)


class SharedVideoFrameTests(unittest.TestCase):
    def test_overlapping_calls_share_decode_and_errors_allow_retry(self):
        import ast
        import threading
        from concurrent.futures import Future
        from pathlib import Path
        from unittest.mock import patch

        tree = ast.parse(Path(".cloud-native/backend/server.py").read_text())
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                        and node.name == "_shared_ai_video_frames")
        started = threading.Event()
        joined = threading.Event()
        finish = threading.Event()
        seen = []
        results = []

        class ObservedFuture(Future):
            def result(self, timeout=None):
                if not self.done():
                    joined.set()
                return super().result(timeout)

        def extract(path, ext, n):
            seen.append((path, ext, n))
            started.set()
            if not finish.wait(5):
                raise RuntimeError("Test timed out")
            return [[30], [45], [60]]

        namespace = {"_AI_FRAME_LOCK": threading.Lock(), "_ai_frame_inflight": {},
                     "_video_frames": extract}
        exec(compile(ast.Module(body=[function], type_ignores=[]), "<generated frames>", "exec"), namespace)
        frames = namespace["_shared_ai_video_frames"]
        def capture():
            results.append(frames("object.mp4", "mp4"))
        leader = threading.Thread(target=capture)
        follower = threading.Thread(target=capture)
        with patch("concurrent.futures.Future", ObservedFuture):
            leader.start()
            try:
                self.assertTrue(started.wait(3))
                follower.start()
                self.assertTrue(joined.wait(3))
            finally:
                finish.set()
                leader.join(5)
                if follower.ident is not None:
                    follower.join(5)
        self.assertEqual(seen, [("object.mp4", "mp4", None)])
        self.assertEqual(results, [[[30], [45], [60]]] * 2)
        results[0][0].append(999)
        self.assertEqual(results[1][0], [30])
        self.assertFalse(namespace["_ai_frame_inflight"])

        def fail(*args, **kwargs):
            raise OSError("decoder failed")
        namespace["_video_frames"] = fail
        with self.assertRaisesRegex(OSError, "decoder failed"):
            frames("object.mp4", "mp4")
        self.assertFalse(namespace["_ai_frame_inflight"])
        namespace["_video_frames"] = extract
        self.assertEqual(frames("object.mp4", "mp4"), [[30], [45], [60]])
        self.assertEqual(len(seen), 2)


if __name__ == "__main__":
    unittest.main()
