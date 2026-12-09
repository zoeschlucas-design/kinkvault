import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "cloudflare"))
import ksi_nl  # noqa: E402
import ksi_rank  # noqa: E402

NOW = "2026-12-09T12:00:00+00:00"


class ParseTests(unittest.TestCase):
    def test_last_month_and_text(self):
        out = ksi_nl.parse("red leather outfits from last month", NOW)
        self.assertEqual(out["query"], "red leather outfits")
        self.assertEqual(out["filters"], {"since": "2026-11-01T00:00:00+00:00", "until": "2026-12-01T00:00:00+00:00"})
        self.assertEqual(out["chips"], ["last month"])

    def test_media_type_and_relative_days(self):
        out = ksi_nl.parse("videos from the last 30 days", NOW)
        self.assertEqual(out["query"], "")
        self.assertEqual(out["filters"]["media_type"], "video")
        self.assertEqual(out["filters"]["since"], "2026-11-09T12:00:00+00:00")

    def test_plain_query_untouched(self):
        self.assertEqual(ksi_nl.parse("Tank top and leather", NOW), {"query": "Tank top and leather", "filters": {}, "chips": []})

    def test_month_year_sort(self):
        self.assertEqual(ksi_nl.parse("gear in March", NOW)["filters"]["since"], "2026-03-01T00:00:00+00:00")
        self.assertEqual(ksi_nl.parse("harness 2025", NOW)["filters"]["until"], "2026-01-01T00:00:00+00:00")
        out = ksi_nl.parse("show me the newest pup hood pics", NOW)
        self.assertEqual(out["query"], "pup hood")
        self.assertEqual(out["filters"]["sort"], "newest")


class FilterTests(unittest.TestCase):
    def test_matches_filters(self):
        f = {"since": "2026-11-01T00:00:00+00:00", "until": "2026-12-01T00:00:00+00:00", "media_type": "image"}
        self.assertTrue(ksi_rank.matches_filters({"created_at": "2026-11-05T00:00:00.5+00:00", "media_type": "image"}, f))
        self.assertFalse(ksi_rank.matches_filters({"created_at": "2026-12-01T00:00:00+00:00", "media_type": "image"}, f))
        self.assertFalse(ksi_rank.matches_filters({"created_at": "2026-11-05T00:00:00Z", "media_type": "video"}, f))
        self.assertFalse(ksi_rank.matches_filters({"media_type": "image"}, f))
        self.assertTrue(ksi_rank.matches_filters({}, None))

    def test_filters_never_bypass_privacy(self):
        recs = {"p": {"is_private": True, "created_at": "2026-11-05T00:00:00+00:00", "media_type": "image"},
                "ok": {"created_at": "2026-11-05T00:00:00+00:00", "media_type": "image"}}
        kept, _m, _s = ksi_rank.assemble_results([], ["p", "ok"], [], recs, (), (), rerank=False,
                                                 filters={"media_type": "image", "sort": "newest"})
        self.assertEqual(kept, ["ok"])


if __name__ == "__main__":
    unittest.main()
