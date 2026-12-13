import unittest

from cloudflare.ai_metadata import metadata_update


class AiMetadataTests(unittest.TestCase):
    def test_empty_model_output_is_not_success(self):
        self.assertIsNone(metadata_update({"tags": [], "category": "Gear", "caption": " "}, True))

    def test_result_appends_tags_and_preserves_custom_title(self):
        result = {"tags": [" Gear ", "gear", None], "title": "A leather bag", "caption": "A leather bag on a bench."}
        update = metadata_update(result, False)
        self.assertEqual(update["$addToSet"], {"tags": {"$each": ["gear"]}})
        self.assertEqual(update["$set"]["ai_title"], "A leather bag")
        self.assertNotIn("title", update["$set"])
        self.assertEqual(update["$set"]["ai_caption"], "A leather bag on a bench.")
        self.assertEqual(metadata_update(result, True)["$set"]["title"], "A leather bag")


SHIRTLESS = {
    "caption": "A shirtless man with a chest tattoo and leather necklace poses outdoors.",
    "title": "SHIRTLESS LEATHER HARNESS OUTDOOR",
    "category": "Muscle & Worship",
    "tags": ["shirtless", "muscle", "tattooed", "leather necklace", "black jeans", "belt",
             "outdoor", "gloryhole", "bareback", "breeding", "domination", "submission",
             "pig", "cruising", "public", "leather harness"],
}


class GroundingTests(unittest.TestCase):
    def test_reported_post_keeps_only_visible_metadata(self):
        update = metadata_update(SHIRTLESS, True)
        values = update["$set"]
        for invented in ("gloryhole", "bareback", "breeding", "domination", "submission",
                         "pig", "cruising", "public", "leather harness"):
            self.assertNotIn(invented, values["ai_tags"])
        for visible in ("shirtless", "tattooed", "leather necklace", "black jeans", "belt", "outdoor"):
            self.assertIn(visible, values["ai_tags"])
        self.assertNotIn("harness", values["title"].lower())
        self.assertEqual(values["title"].lower(), "shirtless leather outdoor")
        self.assertNotIn("category", values)

    def test_explicit_tags_backed_by_the_caption_are_kept(self):
        result = {"caption": "Two men in a sling at a dungeon, one in a leather harness.",
                  "title": "Dungeon Sling Session", "category": "Leather & Gear",
                  "tags": ["sling", "dungeon", "leather harness", "gloryhole"]}
        values = metadata_update(result, True)["$set"]
        self.assertEqual(values["ai_tags"], ["sling", "dungeon", "leather harness"])
        self.assertEqual(values["category"], "Leather & Gear")

    def test_member_tags_survive_reanalysis(self):
        previous = {"tags": ["public", "gloryhole", "mine"], "ai_added_tags": ["gloryhole"]}
        update = metadata_update(SHIRTLESS, False, previous)
        tags = update["$set"]["tags"]
        self.assertIn("public", tags)  # typed by the member, never removed
        self.assertIn("mine", tags)
        self.assertNotIn("gloryhole", tags)  # earlier AI guess, unsupported now
        self.assertNotIn("title", update["$set"])


class StudioMetadataTests(unittest.TestCase):
    def test_studio_tag_and_clean_title(self):
        values = metadata_update({"watermark": "straightmenintrouble.com", "tags": ["gear"]}, True,
                                 {"title": "training_session_627312_1080p.mp4"})
        self.assertEqual(values["$set"]["studio_key"], "straightmenintrouble")
        self.assertEqual(values["$set"]["studio_watermark"], "Straight Men In Trouble")
        self.assertEqual(values["$set"]["title"], "Straight Men In Trouble: Training Session")
        self.assertIn("straight men in trouble", values["$addToSet"]["tags"]["$each"])

    def test_manual_title_preserved(self):
        values = metadata_update({"watermark": "FratX"}, False, {"title": "My custom title"})
        self.assertNotIn("title", values["$set"])
        self.assertEqual(values["$set"]["studio_key"], "fratx")
