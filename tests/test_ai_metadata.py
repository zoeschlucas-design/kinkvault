import unittest

from cloudflare.ai_metadata import metadata_update


class AiMetadataTests(unittest.TestCase):
    def test_empty_model_output_is_not_success(self):
        self.assertIsNone(metadata_update({"tags": [], "category": "Gear", "caption": " "}, True))

    def test_result_appends_tags_and_preserves_custom_title(self):
        result = {"tags": [" Gear ", "gear", None], "title": "A leather bag", "caption": "On a bench."}
        update = metadata_update(result, False)
        self.assertEqual(update["$addToSet"], {"tags": {"$each": ["gear"]}})
        self.assertEqual(update["$set"]["ai_title"], "A leather bag")
        self.assertNotIn("title", update["$set"])
        self.assertEqual(update["$set"]["ai_caption"], "On a bench.")
        self.assertEqual(metadata_update(result, True)["$set"]["title"], "A leather bag")
