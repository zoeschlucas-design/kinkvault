import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "cloudflare"))
import ksi_prefs  # noqa: E402


class PrefsTests(unittest.TestCase):
    def test_show_less_hides_and_drops_after_two(self):
        p = ksi_prefs.add_less({}, "m1", ["rope", "bondage"])
        recs = [{"media_id": "m1", "matched": []}, {"media_id": "m2", "matched": ["rope"]}, {"media_id": "m3", "matched": ["boots"]}]
        self.assertEqual([r["media_id"] for r in ksi_prefs.apply(recs, p)], ["m3", "m2"])
        p = ksi_prefs.add_less(p, "m9", ["rope"])
        self.assertEqual([r["media_id"] for r in ksi_prefs.apply(recs, p)], ["m3"])
        self.assertEqual(ksi_prefs.interest(["rope", "boots"], p), ["boots"])

    def test_pause_reset_and_caps(self):
        p = ksi_prefs.update({}, paused=True)
        self.assertTrue(p["paused"])
        for i in range(600):
            p = ksi_prefs.add_less(p, f"m{i}", [f"c{i}"])
        self.assertEqual(len(p["hidden"]), ksi_prefs.MAX_HIDDEN)
        self.assertLessEqual(len(p["less"]), ksi_prefs.MAX_LESS)
        r = ksi_prefs.update(p, reset=True)
        self.assertEqual((r["hidden"], r["less"], r["paused"]), ([], {}, True))
        self.assertNotEqual(ksi_prefs.version(r), "0")

    def test_public_view_has_no_ids(self):
        view = ksi_prefs.public_view(ksi_prefs.add_less({}, "m1", ["rope"]))
        self.assertEqual(view, {"paused": False, "less_concepts": ["rope"], "hidden_count": 1})


if __name__ == "__main__":
    unittest.main()
