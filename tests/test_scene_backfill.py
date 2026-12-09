"""KV-014 scene backfill: worker, estimate and cost accounting, run against the built backend source."""
import ast
import json
import pathlib
import unittest

from cloudflare import job_reliability as jr

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUILT = ROOT / ".cloud-native" / "backend" / "server.py"
PERM = "PERM:"


def _functions(names):
    src = BUILT.read_text(encoding="utf-8")
    tree = ast.parse(src)
    out = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names:
            out[node.name] = ast.get_source_segment(src, node)
    missing = set(names) - set(out)
    if missing:
        raise AssertionError(f"missing in build: {missing}")
    return out


class OID(str):
    pass


class FakeMedia:
    def __init__(self, docs):
        self.docs = {d["_id"]: d for d in docs}
        self.updates = []

    def find_one(self, q, proj=None):
        return self.docs.get(q["_id"])

    def update_one(self, q, update):
        self.updates.append((q["_id"], update))
        self.docs[q["_id"]].update(update.get("$set", {}))


class FakeDB:
    def __init__(self, docs):
        self.media = FakeMedia(docs)


class FakeAI:
    def __init__(self, reply="", fail=False):
        self.reply, self.fail, self.calls = reply, fail, 0

    def enabled(self):
        return True

    def vision_scope(self, force):
        return {"last": "@cf/mistralai/mistral-small-3.1-24b-instruct"}

    def generate_vision_explicit(self, system, prompt, frames):
        self.calls += 1
        if self.fail:
            raise RuntimeError("Workers AI HTTP 429")
        return self.reply


def _ns(db, ai, exists=True, frames=4):
    import datetime as dt
    used = []
    ns = {
        "_SCENES": {"enabled": False}, "SCENE_FRAMES": 4, "_PERM": PERM, "json": json,
        "_SCENE_SYSTEM": "s", "_SCENE_PROMPT": "p", "ObjectId": OID, "datetime": dt.datetime, "timezone": dt.timezone,
        "sync_db": lambda: db, "workers_ai": ai, "object_exists": lambda p: exists,
        "_video_frames": lambda path, ext, n: ["f"] * frames, "record_ai_usage": used.append,
        "_ai_active_model": lambda: "@cf/mistralai/mistral-small-3.1-24b-instruct",
        "logger": __import__("logging").getLogger("t"),
        "_price_for": lambda m: (0.351, 0.555), "_AI_EST_TOKENS": {"@cf/mistralai/mistral-small-3.1-24b-instruct": (700, 220)},
        "_AI_EST_IN": 1115, "_AI_EST_OUT": 200,
    }
    for code in _functions(["_video_scene_pass", "_scene_backfill_worker", "_scene_estimate", "_scene_backfill_query"]).values():
        exec(code, ns)
    ns["_used"] = used
    return ns


REPLY = json.dumps({"scenes": [{"panel": i + 1, "caption": f"scene {i}"} for i in range(4)]})


class SceneBackfillTests(unittest.TestCase):
    def setUp(self):
        self.doc = {"_id": "a", "storage_path": "u/a.mp4", "media_type": "video"}
        self.item = {"id": "a", "storage_path": "u/a.mp4", "media_type": "video"}

    def test_worker_stores_scenes_even_when_new_video_setting_off(self):
        db, ai = FakeDB([self.doc]), FakeAI(REPLY)
        ns = _ns(db, ai)
        self.assertIs(ns["_scene_backfill_worker"](self.item), True)
        self.assertEqual(ai.calls, 1)
        self.assertEqual(len(db.media.docs["a"]["video_scenes"]), 4)
        self.assertEqual(ns["_used"], [1])

    def test_already_captioned_is_skipped_without_a_call(self):
        self.doc["video_scenes"] = [{"index": 0, "caption": "x"}]
        db, ai = FakeDB([self.doc]), FakeAI(REPLY)
        self.assertIs(_ns(db, ai)["_scene_backfill_worker"](self.item), True)
        self.assertEqual(ai.calls, 0)

    def test_deleted_or_missing_is_permanent_and_free(self):
        self.doc["is_deleted"] = True
        db, ai = FakeDB([self.doc]), FakeAI(REPLY)
        self.assertTrue(_ns(db, ai)["_scene_backfill_worker"](self.item).startswith(PERM))
        self.doc.pop("is_deleted")
        self.assertTrue(_ns(db, ai, exists=False)["_scene_backfill_worker"](self.item).startswith(PERM))
        self.assertTrue(_ns(db, ai, frames=1)["_scene_backfill_worker"](self.item).startswith(PERM))
        self.assertEqual(ai.calls, 0)

    def test_model_errors_raise_so_the_runner_retries(self):
        db, ai = FakeDB([self.doc]), FakeAI(fail=True)
        with self.assertRaises(RuntimeError):
            _ns(db, ai)["_scene_backfill_worker"](self.item)
        self.assertNotIn("video_scenes", db.media.docs["a"])

    def test_new_upload_hook_still_best_effort_and_off_by_default(self):
        db, ai = FakeDB([self.doc]), FakeAI(fail=True)
        ns = _ns(db, ai)
        self.assertFalse(ns["_video_scene_pass"]("a", ["f"] * 4))
        self.assertEqual(ai.calls, 0)
        ns["_SCENES"]["enabled"] = True
        self.assertFalse(ns["_video_scene_pass"]("a", ["f"] * 4))  # swallowed

    def test_estimate_is_videos_times_per_call(self):
        ns = _ns(FakeDB([]), FakeAI())
        per_call = 1050 / 1e6 * 0.351 + 330 / 1e6 * 0.555
        est = ns["_scene_estimate"](1000)
        self.assertEqual(est["calls"], 1000)
        self.assertAlmostEqual(est["est_cost_usd"], round(1000 * per_call, 2))
        self.assertIn("video_scenes.0", ns["_scene_backfill_query"]())

    def test_runner_cost_is_one_call_per_video(self):
        self.assertEqual(jr.item_cost("scenes", "video"), jr.ITEM_COST_USD["scenes"])
        self.assertEqual(jr.item_cost("ai", "video"), jr.ITEM_COST_USD["ai"] * jr.VIDEO_COST_FACTOR)
        self.assertNotIn("scenes", jr.AUTO_RESUME_KINDS)

    def test_route_is_admin_only_and_never_auto_started(self):
        src = BUILT.read_text(encoding="utf-8")
        i = src.index('@api_router.post("/admin/ai/scenes/backfill")')
        self.assertIn("Depends(require_admin)", src[i:i + 200])
        self.assertEqual(src.count("_scene_backfill_worker, 1, SCENE_BACKFILL_PACE"), 1)
        self.assertNotIn("scenes/backfill", src[:i])


if __name__ == "__main__":
    unittest.main()
