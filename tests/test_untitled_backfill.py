import re
import unittest

from cloudflare.mongo_runtime import UNTITLED_BACKFILL, UNTITLED_PATTERN


class UntitledBackfillTests(unittest.TestCase):
    def test_bare_file_names_are_placeholders(self):
        pattern = re.compile(eval(UNTITLED_PATTERN.strip().rstrip(",")), re.IGNORECASE)
        for title in ("holiday.jpg", "clip_final.MOV", "IMG_8445.HEIC", "a1b2c3.webp"):
            self.assertTrue(pattern.search(title), title)
        for title in ("Shirtless Leather Outdoor", "Gym day", "Leather night in Chicago", "v1.0 release party"):
            self.assertFalse(pattern.search(title), title)

    def test_job_skips_real_titles_and_is_admin_only(self):
        self.assertIn('if _is_generic_title(m.get("title") or "")', UNTITLED_BACKFILL)
        self.assertIn("Depends(require_staff)", UNTITLED_BACKFILL)
        self.assertIn("dry_run", UNTITLED_BACKFILL)
