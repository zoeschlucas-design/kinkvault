import ast
import json
import logging
import pathlib
import re
import threading
import unittest
from datetime import datetime, timezone

from cloudflare import category_sort as cs
from cloudflare.category_runtime import RESORT_RUNTIME, patch_admin, patch_engine

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUILT = ROOT / ".cloud-native"


class FakeResult:
    def __init__(self, n):
        self.modified_count = n


class FakeMedia:
    def __init__(self, docs):
        self.docs = docs

    @staticmethod
    def _match(doc, query):
        for k, v in query.items():
            if doc.get(k) != v:
                return False
        return True

    def update_one(self, query, update):
        for doc in self.docs:
            if self._match(doc, query):
                before = dict(doc)
                doc.update(update.get("$set", {}))
                return FakeResult(0 if before == doc else 1)
        return FakeResult(0)


class FakeJobs:
    def __init__(self):
        self.job = {"cancel": False}

    def find_one(self, q, proj=None):
        return self.job

    def update_one(self, q, update):
        for k, v in update.get("$inc", {}).items():
            self.job[k] = self.job.get(k, 0) + v
        self.job.update(update.get("$set", {}))
        return FakeResult(1)


class FakeDB:
    def __init__(self, docs):
        self.media = FakeMedia(docs)
        self.backfill_jobs = FakeJobs()


def load_runtime(docs, model_reply):
    db = FakeDB(docs)
    calls = []

    class WorkersAI:
        TEXT_MODEL = "@cf/meta/llama-3.1-8b-instruct-fp8"

        @staticmethod
        def generate_text(system, prompt, json_mode=False, feature=""):
            calls.append(prompt)
            return model_reply(prompt)

    ns = {
        "json": json, "threading": threading, "datetime": datetime, "timezone": timezone,
        "logger": logging.getLogger("t"), "workers_ai": WorkersAI, "sync_db": lambda: db,
        "_job_cancelled": lambda sync, job_id: bool(sync.backfill_jobs.job.get("cancel")),
        "_is_generic_title": lambda t: not t or t.lower().startswith(("img_", "untitled")),
        "api_router": type("R", (), {"post": staticmethod(lambda *a, **k: (lambda f: f)),
                                     "get": staticmethod(lambda *a, **k: (lambda f: f))})(),
        "Depends": lambda x: None, "require_admin": object(), "HTTPException": Exception,
        "_create_backfill_job": lambda *a: "job",
    }
    import sys
    sys.path.insert(0, str(BUILT / "backend"))
    exec(RESORT_RUNTIME, ns)
    ns["_category_resort_text"] = lambda prompt: (calls.append(prompt), model_reply(prompt))[1]
    ns["CATEGORY_RESORT_BATCH"] = 2
    return ns, db, calls


class CategoryListTests(unittest.TestCase):
    def test_48_unique_categories_keep_the_original_24(self):
        self.assertEqual(len(cs.CATEGORIES), 48)
        self.assertEqual(len(set(cs.CATEGORIES)), 48)
        self.assertEqual(cs.CATEGORIES[:24], cs.ORIGINAL_CATEGORIES)
        for name in ("Work Gear & Hi-Vis", "Oral & Deepthroat", "Selfies & Mirror Shots"):
            self.assertIn(name, cs.CATEGORIES)
        self.assertIn("Uniforms & Roleplay", cs.CATEGORIES)

    def test_mapping_prefers_specific_and_never_guesses_on_empty(self):
        cases = {
            "Uniforms": "Uniforms & Roleplay",
            "uniform": "Uniforms & Roleplay",
            "Work Gear": "Work Gear & Hi-Vis",
            "hi-vis vest": "Work Gear & Hi-Vis",
            "Uniforms & Work Gear": "Work Gear & Hi-Vis",
            "Work uniform": "Work Gear & Hi-Vis",
            "military uniform": "Military & Tactical",
            "cop uniform": "Police & Security",
            "leather hood": "Hoods & Masks",
            "jockstrap": "Underwear & Jockstraps",
            "twink": "Twinks & Otters",
            "sports": None,
            "bondage and rope": None,
            "gear": None,
            None: None, "": None, "null": None,
        }
        for answer, expected in cases.items():
            self.assertEqual(cs.match_category(answer), expected, answer)

    def test_production_engine_uses_the_48_list_and_specific_prompt(self):
        engine = (BUILT / "backend" / "ai_engine.py").read_text()
        self.assertIn("from category_sort import CATEGORIES, match_category", engine)
        self.assertIn("category = match_category(parsed.get(\"category\"))", engine)
        self.assertIn("single most specific category", engine)
        self.assertIn("Use Uniforms & Roleplay only when", engine)


class ResortTests(unittest.TestCase):
    def docs(self):
        return [
            {"_id": 1, "title": "Hi-vis worker", "ai_caption": "construction worker in hi-vis", "tags": ["workwear"], "category": "Uniforms & Roleplay"},
            {"_id": 2, "title": "Leather night", "ai_caption": "leather harness", "tags": [], "category": "Leather & Gear", "likes": 4},
            {"_id": 3, "title": "Speedo selfie", "ai_caption": "mirror selfie in speedos", "tags": ["speedo"], "category": None},
        ]

    def test_resort_changes_only_category_and_keeps_previous(self):
        docs = self.docs()
        reply = json.dumps({"categories": [{"n": 1, "category": "Work Gear & Hi-Vis"}, {"n": 2, "category": "Leather & Gear"}]})
        ns, db, calls = load_runtime(docs, lambda p: reply if "Hi-vis" in p else json.dumps({"categories": [{"n": 1, "category": "Swimwear & Speedos"}]}))
        batches = [docs[0:2], docs[2:3]]
        ns["_run_category_resort"]("job", batches)
        self.assertEqual(docs[0]["category"], "Work Gear & Hi-Vis")
        self.assertEqual(docs[0]["category_previous"], "Uniforms & Roleplay")
        self.assertEqual(docs[1], {"_id": 2, "title": "Leather night", "ai_caption": "leather harness", "tags": [], "category": "Leather & Gear", "likes": 4})
        self.assertEqual(docs[2]["category"], "Swimwear & Speedos")
        self.assertIsNone(docs[2]["category_previous"])
        self.assertEqual(db.backfill_jobs.job["changed"], 2)
        self.assertEqual(db.backfill_jobs.job["status"], "done")
        self.assertEqual(len(calls), 2)

    def test_stop_halts_between_batches(self):
        docs = self.docs()
        ns, db, calls = load_runtime(docs, lambda p: json.dumps({"categories": [{"n": 1, "category": "Work Gear & Hi-Vis"}] * 2}))
        db.backfill_jobs.job["cancel"] = True
        ns["_run_category_resort"]("job", [docs[0:2]])
        self.assertEqual(calls, [])
        self.assertEqual(db.backfill_jobs.job["status"], "stopped")
        self.assertEqual(docs[0]["category"], "Uniforms & Roleplay")

    def test_cost_estimate_under_one_dollar_for_12500_posts(self):
        ns, _, _ = load_runtime([], lambda p: "{}")
        ns["CATEGORY_RESORT_BATCH"] = 20
        cost = ns["_category_resort_estimate"](12500, 12500 * 350)
        self.assertLess(cost, 1.0)

    def test_endpoints_are_admin_only(self):
        for route in ('@api_router.post("/admin/category-resort")', '@api_router.post("/admin/category-resort/revert")',
                      '@api_router.get("/admin/category-resort/breakdown")'):
            i = RESORT_RUNTIME.index(route)
            self.assertIn("Depends(require_admin)", RESORT_RUNTIME[i:i + 250])
        self.assertNotIn("require_staff", RESORT_RUNTIME)

    def test_admin_panel_gets_the_button(self):
        admin = (BUILT / "frontend" / "src" / "pages" / "Admin.jsx").read_text()
        self.assertIn("<CategoryResort />", admin)
        component = (ROOT / "frontend" / "src" / "components" / "CategoryResort.jsx").read_text()
        self.assertIn("Re-sort categories", component)
        self.assertIn("estimated_cost_usd", component)
        self.assertIn("if (!isAdmin) return null", component)
        self.assertIn('Loader2 size={30} color="#0066FF"', component)


if __name__ == "__main__":
    unittest.main()


class ParseTests(unittest.TestCase):
    def test_numbered_answers_and_misaligned_lists(self):
        ns, _, _ = load_runtime([], lambda p: "")
        parse = ns["_category_resort_parse"]
        numbered = json.dumps({"categories": [{"n": 3, "category": "Speedo"}, {"n": 1, "category": "Military uniform"}]})
        self.assertEqual(parse(numbered, 3), ["Military & Tactical", None, "Swimwear & Speedos"])
        # An unnumbered list with a missing entry is not trusted.
        self.assertEqual(parse(json.dumps({"categories": ["Military", "Speedo"]}), 3), [None, None, None])
        self.assertEqual(parse("not json", 2), [None, None])

    def test_bridge_gets_the_cheap_text_kind(self):
        self.assertIn("text_fast:'@cf/meta/llama-3.1-8b-instruct-fp8-fast'", (BUILT / "bridge.mjs").read_text())
