import pathlib
import unittest

from cloudflare import smart_collections as sc

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUILT = ROOT / ".cloud-native" / "backend" / "server.py"
META = {"leather": ("Leather", "material"), "rope": ("Rope", "gear"), "boots": ("Boots", "gear"), "latex": ("Latex", "material")}


class SmartCollectionTests(unittest.TestCase):
    def test_new_and_trending_rows_interleave_and_do_not_repeat(self):
        concepts = {}
        new_ids = [f"n{i}" for i in range(10)]
        for i, m in enumerate(new_ids):
            concepts[m] = ["leather"] + (["rope"] if i < 5 else [])
        trending = [f"t{i}" for i in range(8)]
        for m in trending:
            concepts[m] = ["leather", "boots"]
        scores = {m: 5.0 for m in trending}
        rows = sc.build_rows(new_ids, trending, concepts, META, scores)
        self.assertEqual([r["type"] for r in rows][:2], ["new", "trending"])
        self.assertEqual(rows[0]["title"], "New this week in Leather")
        trend_keys = [r["key"] for r in rows if r["type"] == "trending"]
        self.assertNotIn("leather", trend_keys)  # used by a New row already
        self.assertIn("Trending Boots", [r["title"] for r in rows])

    def test_small_or_inactive_concepts_skipped(self):
        concepts = {"a": ["latex"], "b": ["latex"], "c": ["ghost"], "d": ["ghost"], "e": ["ghost"], "f": ["ghost"]}
        self.assertEqual(sc.build_rows(list(concepts), [], concepts, META), [])

    def test_fill_rows_only_uses_visible_docs(self):
        rows = [{"key": "leather", "media_ids": ["a", "b", "c", "d", "e"]}]
        visible = {m: {"_id": m} for m in ("a", "b", "c")}
        self.assertEqual(sc.fill_rows(rows, visible, 12), [])
        visible["d"] = {"_id": "d"}
        (row, docs), = sc.fill_rows(rows, visible, 12)
        self.assertEqual([d["_id"] for d in docs], ["a", "b", "c", "d"])

    def test_trend_score_prefers_engagement_and_freshness(self):
        hot = {"views": 500, "likes_count": 40, "comments_count": 5}
        self.assertGreater(sc.trend_score(hot, 1), sc.trend_score(hot, 20))
        self.assertGreater(sc.trend_score(hot, 2), sc.trend_score({"views": 3}, 2))

    def test_built_route_public_cache_and_private_hydration(self):
        src = BUILT.read_text(encoding="utf-8")
        start = src.index("_SMART_TTL = 600")
        block = src[start:src.index("app.include_router(api_router)", start)]
        self.assertIn('_cache_get("smart_collections"', block)
        public = block[:block.index("@api_router.get")]
        for viewer in ("cu)", "cu[", "optional_user", "_attach_liked", "user_id"):
            self.assertNotIn(viewer, public)  # shared cache holds no viewer data
        for needle in ('"is_private": {"$ne": True}', '"hidden": {"$ne": True}', "_ksi_banned", "await _media_by_ids(ids)",
                       "_blocked_pair_ids", "discovery_excluded", '"private, no-store" if cu'):
            self.assertIn(needle, block)
        self.assertNotIn("/home/smart-collections", (ROOT / "cloudflare" / "public-cache.mjs").read_text())


if __name__ == "__main__":
    unittest.main()


class SmartFallbackTests(unittest.TestCase):
    def test_age_days_handles_strings_and_datetimes(self):
        from datetime import datetime, timezone, timedelta
        now = datetime(2026, 12, 9, tzinfo=timezone.utc)
        self.assertAlmostEqual(sc.age_days("2026-12-02T00:00:00+00:00", now), 7)
        self.assertAlmostEqual(sc.age_days(now - timedelta(days=3), now), 3)
        self.assertAlmostEqual(sc.age_days(datetime(2026, 12, 8), now), 1)
        self.assertGreater(sc.age_days(None, now), 30)

    def test_tag_fallback_maps_tags_to_active_concepts(self):
        meta = {"leather": ("Leather", "material"), "boots": ("Boots", "footwear")}
        by = {"a": ["boots"]}
        sc.add_tag_concepts(by, [{"_id": "a", "tags": ["Boots", "LEATHER", "unknown"]}, {"_id": "b", "tags": ["leather"]}], meta)
        self.assertEqual(sorted(by["a"]), ["boots", "leather"])
        self.assertEqual(by["b"], ["leather"])

    def test_object_and_environment_concepts_skipped(self):
        meta = {"chair": ("chair", "object"), "leather": ("Leather", "material")}
        concepts = {m: ["chair", "leather"] for m in ("a", "b", "c", "d", "e")}
        rows = sc.build_rows(list(concepts), [], concepts, meta)
        self.assertEqual([r["key"] for r in rows], ["leather"])

    def test_month_title_when_widened(self):
        meta = {"leather": ("Leather", "material")}
        concepts = {m: ["leather"] for m in ("a", "b", "c", "d")}
        rows = sc.build_rows(list(concepts), [], concepts, meta, None, 30)
        self.assertEqual(rows[0]["title"], "New this month in Leather")
