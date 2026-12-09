import unittest

from cloudflare.ai_metadata import metadata_update

# Model replies captured from the two reported posts (internal test, no image data kept).
SANTA = {
    "visible": "man in Santa Claus costume, man in white briefs, bare butt, bare legs, bare feet, "
               "black and white striped socks, black shoes, green background, tinsel, man over knee, hand raised",
    "caption": "A man in a Santa Claus costume is spanking another man over his knee.",
    "title": "Santa Spanking Man Over His Knee",
    "tags": ["santa", "spanking", "over the knee", "bare butt", "bare legs", "briefs pulled down",
             "striped socks", "gloves", "belt", "green background", "tinsel",
             "gloryhole", "bareback", "breeding", "cruising"],
    "category": "Bareback & Breeding",
}

SHIRTLESS = {
    "visible": "one man, bare chest, bare arms, tattoo on right pec, black pants, necklace, outdoors",
    "caption": "A shirtless muscular man stands outdoors wearing black pants.",
    "title": "Shirtless Harness Outdoors",
    "tags": ["man", "shirtless", "muscular", "black pants", "outdoors", "tattoo", "necklace",
             "leather harness", "gloryhole", "bareback", "public", "domination"],
    "category": "Muscle & Worship",
}


class ReportedPostTests(unittest.TestCase):
    def test_santa_post_gets_the_explicit_visible_tags(self):
        values = metadata_update(SANTA, True)["$set"]
        tags = values["ai_tags"]
        for expected in ("spanking", "over the knee", "bare butt", "briefs pulled down", "striped socks"):
            self.assertIn(expected, tags)
        for invented in ("gloryhole", "bareback", "breeding", "cruising"):
            self.assertNotIn(invented, tags)
        self.assertEqual(values["title"], "Santa Spanking Man Over His Knee")
        self.assertNotIn("category", values)  # Bareback & Breeding is not visible

    def test_shirtless_outdoor_post_has_no_unseen_gear_or_acts(self):
        values = metadata_update(SHIRTLESS, True)["$set"]
        for invented in ("leather harness", "gloryhole", "bareback", "public", "domination"):
            self.assertNotIn(invented, values["ai_tags"])
        self.assertNotIn("harness", values["title"].lower())
        self.assertIn("shirtless", values["ai_tags"])
        self.assertNotIn("category", values)

    def test_a_shared_prefix_is_not_evidence(self):
        result = {"visible": "bare butt, bare legs", "caption": "A man with a bare butt.",
                  "title": "Bare Butt", "tags": ["bareback", "bare butt"]}
        self.assertEqual(metadata_update(result, True)["$set"]["ai_tags"], ["bare butt"])

    def test_custom_title_and_member_tags_are_kept(self):
        previous = {"title": "Office party", "tags": ["spanking", "mine"], "ai_added_tags": []}
        update = metadata_update(SANTA, False, previous)
        self.assertNotIn("title", update["$set"])
        self.assertEqual(update["$set"]["ai_title"], "Santa Spanking Man Over His Knee")
        self.assertNotIn("tags", update["$set"])  # only $addToSet, member tags untouched
        self.assertIn("spanking", update["$addToSet"]["tags"]["$each"])


if __name__ == "__main__":
    unittest.main()
