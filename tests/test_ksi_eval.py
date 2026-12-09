import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "cloudflare"))
import ksi_eval  # noqa: E402
import ksi_rank  # noqa: E402

FIXTURE = json.loads((ROOT / "tests" / "fixtures" / "ksi_eval.json").read_text())


class MetricTests(unittest.TestCase):
    def test_ndcg_perfect_and_empty(self):
        self.assertAlmostEqual(ksi_eval.ndcg_at_k(["a", "b"], {"a": 2, "b": 1}), 1.0)
        self.assertEqual(ksi_eval.ndcg_at_k(["x"], {"a": 2}), 0.0)
        self.assertLess(ksi_eval.ndcg_at_k(["b", "a"], {"a": 2, "b": 1}), 1.0)

    def test_recall_and_mrr(self):
        self.assertEqual(ksi_eval.recall_at_k(["a", "x"], {"a": 2, "b": 1}), 0.5)
        self.assertEqual(ksi_eval.mrr(["x", "a"], {"a": 2}), 0.5)

    def test_percentile(self):
        self.assertEqual(ksi_eval.percentile([1, 2, 3, 4, 100], 50), 3)
        self.assertEqual(ksi_eval.percentile([], 95), 0.0)


class TuningTests(unittest.TestCase):
    def test_plural_folding(self):
        self.assertEqual(ksi_rank.stem("boots"), "boot")
        self.assertEqual(ksi_rank.stem("harness"), "harness")
        self.assertEqual(ksi_rank.stem("harnesses"), "harness")
        self.assertIn("firefighter", ksi_rank.keyword_tokens("Firefighters"))
        self.assertIn("d-ring", ksi_rank.keyword_tokens("steel d-ring collar"))

    def test_filler_words_do_not_match(self):
        self.assertNotIn("the", ksi_rank.query_tokens("the best leather"))
        self.assertEqual(ksi_rank.query_tokens("the"), {"the"})
        docs = [{"id": "noise", "title": "the best of the year"}, {"id": "hit", "title": "leather outfit"}]
        self.assertEqual(ksi_rank.keyword_rank("the best leather outfits", docs)[0], "hit")

    def test_concepts_match_plurals_and_rank_by_coverage(self):
        self.assertEqual(ksi_rank.match_concepts({"boot": "boots", "rope": "rope"}, "rope and boots"), ["boots", "rope"])
        hits = {"one": [{"key": "rope", "confidence": 0.99}],
                "two": [{"key": "rope", "confidence": 0.7}, {"key": "bondage", "confidence": 0.7}]}
        self.assertEqual(ksi_rank.concept_order(hits), ["two", "one"])


class FixtureGate(unittest.TestCase):
    def test_quality_floor_and_no_leaks(self):
        out = ksi_eval.evaluate(FIXTURE)
        self.assertEqual(out["privacy_leaks"], 0)
        self.assertGreaterEqual(out["core"]["ndcg10"], 0.95)
        self.assertGreaterEqual(out["core"]["recall20"], 0.95)


if __name__ == "__main__":
    unittest.main()
