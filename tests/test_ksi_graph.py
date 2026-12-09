import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "cloudflare"))
import ksi_graph  # noqa: E402


class GraphTests(unittest.TestCase):
    def test_order_and_specificity(self):
        meta = {k: (k.title(), "material") for k in ("gear", "harness", "boots", "leather_jacket", "rare")}
        out = ksi_graph.related_concepts("leather", {"harness": 10, "boots": 12, "rare": 1, "gear": 4},
                                         {"harness": 20, "boots": 900, "rare": 1}, meta,
                                         parents=["gear"], children=["leather_jacket"])
        self.assertEqual([o["key"] for o in out], ["gear", "leather_jacket", "harness", "boots"])
        self.assertEqual(out[0]["relation"], "broader")
        self.assertNotIn("rare", [o["key"] for o in out])

    def test_inactive_and_self_skipped(self):
        out = ksi_graph.related_concepts("a", {"a": 9, "b": 5, "gone": 5}, {}, {"b": ("B", "x")})
        self.assertEqual([o["key"] for o in out], ["b"])


if __name__ == "__main__":
    unittest.main()
