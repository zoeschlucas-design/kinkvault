"""Media pipeline performance patches: thumbnail-first uploads, cheaper posters, retry caps, AI skip."""
import pathlib
import subprocess
import threading
import time
import types
import unittest

from cloudflare import media_perf

BUILT = pathlib.Path(__file__).resolve().parent.parent / ".cloud-native" / "backend" / "server.py"


class FakeMedia:
    def __init__(self, docs):
        self.docs = {d["_id"]: dict(d) for d in docs}

    def _hit(self, q):
        doc = self.docs.get(q.get("_id"))
        if doc is None:
            return None
        for k, v in q.items():
            if k == "_id":
                continue
            if isinstance(v, dict) and "$in" in v:
                if doc.get(k) not in v["$in"]:
                    return None
            elif isinstance(v, dict) and "$ne" in v:
                if doc.get(k) == v["$ne"]:
                    return None
            elif doc.get(k) != v:
                return None
        return doc

    def find_one(self, q, proj=None):
        doc = self._hit(q)
        return dict(doc) if doc else None

    def update_one(self, q, update):
        doc = self._hit(q)
        if doc is not None:
            doc.update(update.get("$set", {}))
            for k in update.get("$unset", {}):
                doc.pop(k, None)
        return types.SimpleNamespace(matched_count=int(doc is not None))

    def find_one_and_update(self, q, update, projection=None, return_document=None):
        doc = self._hit(q)
        if doc is None:
            return None
        for k, v in update.get("$inc", {}).items():
            doc[k] = doc.get(k, 0) + v
        return dict(doc)


def runtime(docs=(), **overrides):
    media = FakeMedia(docs)
    calls = []
    ns = {
        "os": __import__("os"), "time": time, "subprocess": subprocess, "json": __import__("json"), "tempfile": __import__("tempfile"), "io": None, "Image": None,
        "Optional": __import__("typing").Optional, "datetime": __import__("datetime").datetime,
        "timezone": __import__("datetime").timezone, "logger": types.SimpleNamespace(
            info=lambda *a, **k: None, error=lambda *a, **k: None, warning=lambda *a, **k: None),
        "ObjectId": lambda x: x, "PyMongoError": Exception, "_PERM": "PERM:",
        "sync_db": lambda: types.SimpleNamespace(media=media),
        "_run_ffmpeg": lambda *a, **k: calls.append(("ffmpeg", k.get("timeout"))),
        "_video_duration": lambda path: 120.0, "_video_frames": lambda *a, **k: [],
        "_video_frame_source": lambda path: path, "_ffmpeg_bin": lambda: "ffmpeg",
        "_frame_score": lambda frame: frame,
        "analyze_media_ai": lambda *a, **k: calls.append(("ai", k)) or "ran",
        "_ai_retag_worker": lambda m, refresh_metadata=False: ns["analyze_media_ai"](m["id"], m["storage_path"], "video", "mp4"),
        "_ai_worker": lambda m: ns["analyze_media_ai"](m["id"], m["storage_path"], "video", "mp4"),
        "_is_generic_title": lambda t: not t or t.startswith("IMG_"),
        "is_raw_filename_title": lambda t: False,
        "_distributed_media_enabled": lambda: False, "_queue_uploaded_media": lambda mid: None,
        "COMPRESS_ENABLED": True, "NEEDS_TRANSCODE_EXTS": {"wmv"},
        "_dup_queue_upload": lambda mid: None, "_sr_queue_upload": lambda mid: None,
        "object_exists": lambda path: True,
        "_queue_single_data_config": lambda mid: None,
        "compress_video": lambda mid, uid, path, ext: (path, ext),
    }
    ns.update(overrides)
    exec(compile(media_perf.RUNTIME, "media_perf_runtime", "exec"), ns)
    return ns, media, calls


class PosterSelectionTests(unittest.TestCase):
    def test_stops_at_first_acceptable_frame(self):
        ns, _, _ = runtime()
        seeks = []
        ns["_kv_probe_duration"] = lambda src, remote: 100.0
        ns["_kv_poster_frame"] = lambda src, ts, remote, timeout=20: (seeks.append(ts) or 80.0, False)
        frame, launches = ns["_kv_choose_poster"]("a.mp4", False)
        self.assertEqual(frame, 80.0)
        self.assertEqual(seeks, [25.0])
        self.assertEqual(launches, 2)

    def test_at_most_three_seeks_and_keeps_best(self):
        ns, _, _ = runtime()
        scores = iter([10.0, 20.0, 15.0])
        ns["_kv_probe_duration"] = lambda src, remote: 100.0
        ns["_kv_poster_frame"] = lambda src, ts, remote, timeout=20: (next(scores), False)
        frame, launches = ns["_kv_choose_poster"]("a.mp4", False)
        self.assertEqual(frame, 20.0)
        self.assertEqual(launches, 4)

    def test_remote_timeout_fails_fast(self):
        ns, _, _ = runtime()
        seeks = []
        ns["_kv_probe_duration"] = lambda src, remote: 600.0
        ns["_kv_poster_frame"] = lambda src, ts, remote, timeout=20: (seeks.append(ts), (None, True))[1]
        frame, _ = ns["_kv_choose_poster"]("https://r2/x", True)
        self.assertIsNone(frame)
        self.assertEqual(len(seeks), 1)

    def test_remote_probe_failure_tries_once(self):
        ns, _, _ = runtime()
        seeks = []
        ns["_kv_probe_duration"] = lambda src, remote: None
        ns["_kv_poster_frame"] = lambda src, ts, remote, timeout=20: (seeks.append(ts), (None, False))[1]
        ns["_kv_choose_poster"]("https://r2/x", True)
        self.assertEqual(seeks, [5.0])

    def test_portrait_scale_fits_640_box(self):
        self.assertIn("min(640,ih)", media_perf.RUNTIME)
        ns, _, _ = runtime()
        self.assertEqual(ns["_kv_poster_stamps"](2.0), [1.0])


class DeadlineTests(unittest.TestCase):
    def test_job_deadline_clamps_ffmpeg_timeout(self):
        ns, _, calls = runtime()
        ns["_kv_mp_local"].deadline = time.monotonic() + 30
        ns["_run_ffmpeg"](["ffmpeg"], timeout=10800)
        self.assertLessEqual(calls[-1][1], 30)
        ns["_kv_mp_local"].deadline = time.monotonic() - 1
        with self.assertRaises(subprocess.TimeoutExpired):
            ns["_run_ffmpeg"](["ffmpeg"], timeout=10)
        ns["_kv_mp_local"].deadline = None
        ns["_run_ffmpeg"](["ffmpeg"], timeout=10)
        self.assertEqual(calls[-1][1], 10)


class ThumbnailFirstTests(unittest.TestCase):
    def test_poster_before_compression_and_kept(self):
        order = []
        docs = [{"_id": "m1", "storage_path": "v.wmv"}]
        def thumb(mid, uid, kind, path, ext):
            order.append(("thumb", path))
            media.docs["m1"]["thumb_path"] = "t.webp"
            return "t.webp"
        def compress(mid, uid, path, ext):
            order.append(("compress", path))
            return path, "mp4"
        ns, media, calls = runtime(docs, generate_and_store_thumb=thumb, compress_video=compress)
        ns["process_video_media"]("m1", "u", "v.wmv", "wmv")
        self.assertEqual(order, [("thumb", "v.wmv"), ("compress", "v.wmv")])
        self.assertEqual(media.docs["m1"]["thumb_path"], "t.webp")
        self.assertIsNone(ns["_kv_mp_local"].deadline)

    def test_retry_after_compression_then_mark_failed(self):
        attempts = []
        ns, media, _ = runtime([{"_id": "m1", "storage_path": "v.mp4"}],
                               generate_and_store_thumb=lambda *a: attempts.append(a[3]) and None,
                               compress_video=lambda mid, uid, path, ext: (path, ext))
        ns["process_video_media"]("m1", "u", "v.mp4", "mp4")
        self.assertEqual(len(attempts), 2)
        self.assertEqual(media.docs["m1"]["thumb_status"], "failed")

    def test_image_thumbnail_first(self):
        order = []
        def thumb(*a):
            order.append("thumb")
            media.docs["m1"]["thumb_path"] = "t"
            return "t"
        ns, media, _ = runtime([{"_id": "m1", "storage_path": "i.jpg"}], generate_and_store_thumb=thumb,
                               compress_image=lambda *a: order.append("compress") or "i.jpg")
        ns["process_image_media"]("m1", "u", "i.jpg", "jpg")
        self.assertEqual(order, ["thumb", "compress"])


class RetryCapTests(unittest.TestCase):
    def test_second_failure_is_permanent(self):
        ns, media, _ = runtime([{"_id": "m1", "storage_path": "v.mp4"}],
                               generate_and_store_thumb=lambda *a: None)
        item = {"id": "m1", "author_id": "u", "storage_path": "v.mp4", "media_type": "video"}
        first = ns["_thumb_worker"](item)
        self.assertFalse(first.startswith("PERM:"))
        second = ns["_thumb_worker"](item)
        self.assertTrue(second.startswith("PERM:"))
        self.assertEqual(media.docs["m1"]["thumb_status"], "failed")
        third = ns["_thumb_worker"](item)
        self.assertTrue(third.startswith("PERM:"))
        self.assertEqual(media.docs["m1"]["thumb_attempts"], 2)

    def test_success_clears_state(self):
        def thumb(*a):
            media.docs["m1"]["thumb_path"] = "t"
            return "t"
        ns, media, _ = runtime([{"_id": "m1", "storage_path": "v.mp4", "thumb_attempts": 1}],
                               generate_and_store_thumb=thumb)
        self.assertIs(ns["_thumb_worker"]({"id": "m1", "author_id": "u", "storage_path": "v.mp4"}), True)
        self.assertNotIn("thumb_attempts", media.docs["m1"])


class AiSkipTests(unittest.TestCase):
    complete = {"_id": "m1", "storage_path": "v.mp4", "title": "Rope scene", "ai_analyzed": True,
                "ai_metadata_status": "complete", "ai_tags": ["rope"]}

    def test_complete_metadata_skips_call(self):
        ns, _, calls = runtime([self.complete])
        self.assertIs(ns["analyze_media_ai"]("m1", "v.mp4", "video", "mp4"), True)
        self.assertFalse([c for c in calls if c[0] == "ai"])

    def test_generic_title_or_unanalyzed_still_runs(self):
        ns, _, calls = runtime([{**self.complete, "title": "IMG_1234"}])
        self.assertEqual(ns["analyze_media_ai"]("m1", "v.mp4", "video", "mp4"), "ran")
        ns, _, calls = runtime([{**self.complete, "ai_analyzed": False}])
        self.assertEqual(ns["analyze_media_ai"]("m1", "v.mp4", "video", "mp4"), "ran")

    def test_locked_and_tagged_skips(self):
        doc = {**self.complete, "title": "IMG_1", "title_locked": True, "studio_locked": True}
        ns, _, calls = runtime([doc])
        self.assertIs(ns["analyze_media_ai"]("m1", "v.mp4", "video", "mp4"), True)

    def test_forced_paths_run(self):
        ns, _, calls = runtime([self.complete])
        self.assertEqual(ns["analyze_media_ai"]("m1", "v.mp4", "video", "mp4", refresh_metadata=True), "ran")
        self.assertEqual(ns["analyze_media_ai"]("m1", "v.mp4", "video", "mp4", archive=True), "ran")
        item = {"id": "m1", "storage_path": "v.mp4"}
        self.assertEqual(ns["_ai_retag_worker"](item), "ran")
        self.assertEqual(ns["_ai_force_worker"](item), "ran")
        self.assertIs(ns["_ai_worker"](item), True)


class InstallTests(unittest.TestCase):
    source = ('            analyze_media_ai(media_id, sp, mt, ext)\n'
              '    q = {"is_deleted": {"$ne": True}, "thumb_path": {"$exists": False}}\n'
              'target=_fetch_and_backfill, args=(job_id, q, _ai_worker, limit,\n'
              '        "processing": bool(m.get("media_type") == "video" and not m.get("thumb_path")),\n')

    def test_patch_applies_once(self):
        patched = media_perf.patch_server(self.source)
        self.assertIn('"thumb_status": {"$ne": "failed"}', patched)
        self.assertIn("_ai_force_worker if force", patched)
        self.assertIn('"thumb_status": m.get("thumb_status")', patched)
        with self.assertRaises(RuntimeError):
            media_perf.patch_server(patched)

    @unittest.skipUnless(BUILT.exists(), "build output not present")
    def test_built_server_overrides_last(self):
        text = BUILT.read_text(encoding="utf-8")
        marker = text.index("# --- Media pipeline performance (media_perf.install) ---")
        for name in ("def pick_video_poster_bytes(", "def _thumb_worker(", "def analyze_media_ai(",
                     "def process_video_media(", "def process_image_media("):
            self.assertGreater(text.rindex(name), marker, name)


@unittest.skipUnless(pathlib.Path("/usr/bin/ffmpeg").exists() and pathlib.Path("/tmp").exists(), "ffmpeg required")
class BrowserPlayableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import shutil
        if not shutil.which("ffmpeg"):
            raise unittest.SkipTest("ffmpeg not installed")
        cls.dir = pathlib.Path(__import__("tempfile").mkdtemp(prefix="kvmp-test-"))
        base = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=15"]
        def make(name, extra):
            subprocess.run(base + ["-t", "2"] + extra + [str(cls.dir / name)], check=True, capture_output=True)
        make("nofast.mp4", ["-f", "lavfi", "-i", "sine", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest"])
        make("fast.mp4", ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart"])
        make("hevc.mp4", ["-c:v", "libx265", "-pix_fmt", "yuv420p", "-tag:v", "hvc1", "-movflags", "+faststart"])
        make("clip.wmv", ["-c:v", "wmv2"])
        make("hi444.mp4", ["-c:v", "libx264", "-pix_fmt", "yuv444p", "-movflags", "+faststart"])

    def helpers(self):
        ns, _, _ = runtime()
        return ns

    def test_playable_faststart_and_remux(self):
        ns = self.helpers()
        self.assertEqual(ns["_kv_browser_playable"](self.dir / "fast.mp4"), "ok")
        self.assertEqual(ns["_kv_browser_playable"](self.dir / "nofast.mp4"), "remux")

    def test_non_playable_files_are_not_skipped(self):
        ns = self.helpers()
        for name in ("hevc.mp4", "clip.wmv", "hi444.mp4"):
            self.assertIsNone(ns["_kv_browser_playable"](self.dir / name), name)

    def test_compress_video_skips_playable_and_remuxes(self):
        stored = []
        def fake_orig(media_id, *a):
            stored.append(("encode", media_id))
            return a[1], a[2]
        files = {"fast": self.dir / "fast.mp4", "nofast": self.dir / "nofast.mp4", "wmv": self.dir / "clip.wmv"}
        puts = []
        ns, media, _ = runtime([{"_id": k, "storage_path": str(v)} for k, v in files.items()],
                               compress_video=fake_orig,
                               ensure_cached=lambda path: pathlib.Path(path),
                               put_object_stream=lambda path, fh, ct, size: puts.append(path),
                               _invalidate_cache=lambda path: None,
                               _ffmpeg_bin=lambda: "ffmpeg")
        ns["_run_ffmpeg"] = subprocess.run
        self.assertEqual(ns["compress_video"]("fast", "u", str(files["fast"]), "mp4"), (str(files["fast"]), "mp4"))
        self.assertEqual(media.docs["fast"]["compressed"], "skipped")
        ns["compress_video"]("nofast", "u", str(files["nofast"]), "mp4")
        self.assertEqual(media.docs["nofast"]["compressed"], "remuxed")
        self.assertTrue(ns["_kv_faststart"](files["nofast"]) is False)  # original untouched locally
        self.assertEqual(puts, [str(files["nofast"])])
        ns["compress_video"]("wmv", "u", str(files["wmv"]), "wmv")
        self.assertEqual(stored, [("encode", "wmv")])


class ThreadBudgetTests(unittest.TestCase):
    def test_threads_added_only_to_encodes(self):
        ns, _, _ = runtime()
        ns["os"].cpu_count = lambda: 4
        enc = ns["_kv_add_threads"](["ffmpeg", "-i", "a", "-c:v", "libx264", "out.mp4"])
        self.assertEqual(enc[-3:], ["-threads", "2", "out.mp4"])
        probe = ["ffmpeg", "-i", "a", "out.jpg"]
        self.assertEqual(ns["_kv_add_threads"](probe), probe)
        fixed = ["ffmpeg", "-threads", "1", "-c:v", "libx264", "out.mp4"]
        self.assertEqual(ns["_kv_add_threads"](fixed), fixed)
        ns["os"].cpu_count = lambda: 1
        self.assertEqual(ns["_kv_thread_budget"](), 1)


class DataConfigForceTests(unittest.TestCase):
    def test_single_item_button_forces_ai(self):
        queued = []
        ns, _, _ = runtime(_queue_media_selection=lambda *a, **k: queued.append(a[1].__name__))
        ns["_queue_single_data_config"]("m1")
        self.assertEqual(queued, ["_thumb_worker", "_ai_data_config_worker"])
        source = InstallTests.source
        patched = media_perf.patch_server(source)
        self.assertIn("analyze_media_ai(media_id, sp, mt, ext, force=True)", patched)


if __name__ == "__main__":
    unittest.main()
