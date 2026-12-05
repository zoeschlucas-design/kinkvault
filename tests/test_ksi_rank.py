"""Unit tests for KSI fusion, privacy filtering, and reranker fallback."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "cloudflare"))
import ksi_rank


def _doc(media_id, **flags):
    record = {"_id": media_id, "id": media_id, "title": media_id, "tags": [], "author_id": "author-" + media_id}
    record.update(flags)
    return record


class FusionTests(unittest.TestCase):
    def test_shared_hit_outranks_a_single_list(self):
        fused, scores = ksi_rank.reciprocal_rank_fusion([
            ["vector-only", "both"],
            ["keyword-only", "both"],
        ])
        self.assertEqual(fused[0], "both")
        self.assertGreater(scores["both"], scores["vector-only"])
        self.assertGreater(scores["both"], scores["keyword-only"])

    def test_duplicate_in_one_list_counts_once(self):
        fused, scores = ksi_rank.reciprocal_rank_fusion([["a", "a", "b"]])
        self.assertEqual(fused, ["a", "b"])
        self.assertAlmostEqual(scores["a"], 1.0 / 61)

    def test_ties_break_on_id(self):
        fused, _scores = ksi_rank.reciprocal_rank_fusion([["b"], ["a"]])
        self.assertEqual(fused, ["a", "b"])

    def test_keyword_exact_gear_beats_loose_overlap(self):
        docs = [
            {"id": "loose", "title": "black outfit", "tags": ["black"], "category": "", "caption": ""},
            {"id": "exact", "title": "hardware", "tags": ["d-ring"], "category": "gear", "caption": ""},
        ]
        self.assertEqual(ksi_rank.keyword_rank("d-ring", docs), ["exact"])

    def test_assemble_fuses_then_filters_before_rerank(self):
        records = {
            "private": _doc("private", is_private=True, title="secret d-ring"),
            "public": _doc("public", title="public d-ring", tags=["d-ring"]),
        }
        kept, mode, _scores = ksi_rank.assemble_results(
            ["private", "public"], ["public"], [], records, (), (),
            limit=10, rerank_rows=[{"id": 0, "score": 0.1}], rerank=True)
        self.assertEqual(kept, ["public"])
        self.assertEqual(mode, "rerank")
        self.assertNotIn("private", kept)


class PrivacyTests(unittest.TestCase):
    def test_private_hidden_deleted_blocked_and_banned_stay_out(self):
        blocked = {"author-blocked"}
        banned = {"author-banned"}
        cases = [
            _doc("private", is_private=True),
            _doc("hidden", hidden=True),
            _doc("deleted", is_deleted=True),
            _doc("blocked", author_id="author-blocked"),
            _doc("banned", author_id="author-banned"),
            _doc("deleted-flag", is_deleted=1),
        ]
        self.assertFalse(ksi_rank.content_visible(None, blocked, banned))
        for record in cases:
            self.assertFalse(ksi_rank.content_visible(record, blocked, banned), record["id"])

    def test_public_row_is_visible_and_staff_still_cannot_see_deleted(self):
        public = _doc("ok", author_id="author-ok")
        self.assertTrue(ksi_rank.content_visible(public, (), ()))
        deleted = _doc("gone", is_deleted=True)
        self.assertFalse(ksi_rank.content_visible(deleted, (), (), staff=True))
        private = _doc("draft", is_private=True)
        self.assertTrue(ksi_rank.content_visible(private, (), (), staff=True))

    def test_metadata_filter_is_off_until_enabled(self):
        self.assertIsNone(ksi_rank.metadata_filter(["author-a"], metadata_enabled=False))
        enabled = ksi_rank.metadata_filter(["author-a", "author-a"], metadata_enabled=True)
        self.assertEqual(enabled["vis"], "public")
        self.assertEqual(enabled["deleted"], 0)
        self.assertEqual(enabled["author"], {"$nin": ["author-a"]})

    def test_metadata_has_no_title_or_name(self):
        meta = ksi_rank.vector_metadata({"is_private": True, "author_id": "abc", "title": "secret", "username": "member"})
        self.assertEqual(set(meta), {"vis", "deleted", "author"})
        self.assertEqual(meta["vis"], "private")
        self.assertNotIn("secret", meta.values())


class RerankFallbackTests(unittest.TestCase):
    def test_timeout_keeps_the_filtered_order(self):
        ordered = ["a", "b", "c"]
        kept, mode = ksi_rank.apply_rerank(ordered, [{"id": 2, "score": 0.99}], timed_out=True)
        self.assertEqual(kept, ordered)
        self.assertEqual(mode, "fallback")

    def test_failure_and_empty_payload_fall_back(self):
        ordered = ["a", "b"]
        self.assertEqual(ksi_rank.apply_rerank(ordered, None, failed=True)[1], "fallback")
        self.assertEqual(ksi_rank.apply_rerank(ordered, [], failed=False)[0], ordered)
        self.assertEqual(ksi_rank.apply_rerank(ordered, [{"id": "nope", "score": 1}], failed=False)[1], "fallback")

    def test_rerank_reorders_and_cannot_insert(self):
        kept, mode = ksi_rank.apply_rerank(
            ["a", "b", "c"],
            [{"id": 2, "score": 0.9}, {"id": 0, "score": 0.2}, {"id": 9, "score": 1}],
        )
        self.assertEqual(mode, "rerank")
        self.assertEqual(kept, ["c", "a", "b"])

    def test_assemble_timeout_does_not_promote_a_hidden_row(self):
        records = {"hidden": _doc("hidden", hidden=True), "public": _doc("public")}
        kept, mode, _scores = ksi_rank.assemble_results(
            ["hidden", "public"], [], [], records, (), (),
            rerank_rows=[{"id": 0, "score": 1}], timed_out=True)
        self.assertEqual(kept, ["public"])
        self.assertEqual(mode, "fallback")


class PassageAndBackfillTests(unittest.TestCase):
    def test_lead_passage_keeps_gear_ahead_of_a_long_caption(self):
        media = {
            "title": "Collar",
            "tags": ["d-ring", "leather"],
            "category": "gear",
            "ai_caption": "word " * 2000,
            "description": "more " * 500,
        }
        passages = ksi_rank.prepare_passages(media, ["Leather"])
        self.assertIn("tags: d-ring, leather", passages[0])
        self.assertIn("gear: d-ring", passages[0])
        self.assertLessEqual(len(passages[0]), ksi_rank.PASSAGE_CHARS)
        self.assertGreater(len(passages), 1)
        self.assertLessEqual(len(passages), ksi_rank.MAX_PASSAGES)

    def test_chunks_collapse_to_the_best_media_score(self):
        scores = ksi_rank.collapse_chunk_scores([("m1#0", 0.2), ("m1#1", 0.8), ("m2", 0.4)])
        self.assertEqual(scores, {"m1": 0.8, "m2": 0.4})

    def test_backfill_skips_private_and_resumes_after_the_cursor(self):
        docs = [
            _doc("a"),
            _doc("b", is_private=True),
            _doc("c", author_id="banned-user"),
            _doc("d", hidden=1),
            _doc("e"),
        ]
        chosen, cursor = ksi_rank.select_backfill(docs, "a", 8, {"banned-user"})
        self.assertEqual([doc["_id"] for doc in chosen], ["e"])
        self.assertEqual(cursor, "e")
        self.assertEqual(ksi_rank.cap_backfill(100), 8)
        self.assertFalse(ksi_rank.backfill_allowed("2026-12-05T00:00:00+00:00", "2026-12-05T00:00:01+00:00"))
        self.assertTrue(ksi_rank.backfill_allowed("2026-12-05T00:00:00+00:00", "2026-12-05T00:00:03+00:00"))

    def test_image_stub_never_processes(self):
        off = ksi_rank.image_understanding(False, "image")
        on = ksi_rank.image_understanding(True, "image")
        self.assertFalse(off["processed"])
        self.assertFalse(on["processed"])
        self.assertEqual(on["status"], "stub")
        self.assertEqual(on["proposal"], "caption-then-embed")

    def test_timing_record_drops_free_text(self):
        record = ksi_rank.timing_record(embed_ms=12, rerank="fallback", index="v1", query="secret name", returned="3")
        self.assertEqual(record["embed_ms"], 12)
        self.assertEqual(record["returned"], 3)
        self.assertNotIn("query", record)


if __name__ == "__main__":
    unittest.main()
