import unittest
from datetime import datetime, timedelta, timezone
from cloudflare import job_reliability as rules


class ProcessorRoutingTests(unittest.TestCase):
    def test_ai_routes(self):
        for kind in ("data-config", "ai", "ai-retag", "titles", "untitled", "scenes"):
            with self.subTest(kind=kind):
                self.assertEqual(rules.processor_role(kind), "ai")

    def test_media_routes(self):
        for kind in ("thumb", "thumbs", "thumbnails", "dupehash", "pixelscan"):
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


if __name__ == "__main__":
    unittest.main()
