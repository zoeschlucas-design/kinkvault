import unittest

from cloudflare.ai_metadata import upload_display_title, archive_title, detect_studio_updates, extract_title_hint_from_filename, is_raw_filename_title, merge_watermarks, metadata_update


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


    def test_full_refresh_replaces_analyzed_title_and_only_owned_tags(self):
        previous = {"title": "Old title", "tags": ["old-ai", "manual", "shirtless"],
                    "ai_added_tags": ["old-ai"], "ai_analyzed": True,
                    "studio_watermark": "Example", "studio_locked": True}
        result = {"caption": "A shirtless man outdoors.", "title": "Shirtless Man Outdoors",
                  "tags": ["shirtless", "outdoors"]}
        values = metadata_update(result, True, previous, refresh_metadata=True)["$set"]
        self.assertEqual(values["title"], "Shirtless Man Outdoors")
        self.assertEqual(values["tags"], ["manual", "shirtless", "outdoors", "example"])
        self.assertEqual(values["ai_added_tags"], ["outdoors", "example"])
        locked = metadata_update(result, True, {**previous, "title_locked": True}, refresh_metadata=True)
        self.assertNotIn("title", locked["$set"])

    def test_full_refresh_keeps_tags_when_model_has_no_replacement(self):
        previous = {"title": "Old title", "tags": ["old-ai", "manual"], "ai_added_tags": ["old-ai"]}
        update = metadata_update({"caption": "A hat.", "title": "A Hat"}, True, previous, refresh_metadata=True)
        self.assertNotIn("tags", update["$set"])
        self.assertEqual(update["$set"]["ai_added_tags"], ["old-ai"])


class StudioMetadataTests(unittest.TestCase):
    def test_watermark_frames_agree_across_text_and_domain_variants(self):
        name = merge_watermarks(["https://www.ExampleStudio.tv/", "Example Studio", "unknown", None])
        self.assertEqual(name, "Example Studio")
        update = metadata_update({"watermark": name, "tags": ["gear"]}, False)
        self.assertEqual(update["$set"]["studio_watermark"], "Example Studio")

    def test_watermark_frames_reject_conflicting_names(self):
        self.assertIsNone(merge_watermarks(["Example Studio", "Different Studio", None]))
        self.assertIsNone(merge_watermarks(["unknown", None]))

    def test_studio_tag_and_clean_title(self):
        values = metadata_update({"watermark": "straightmenintrouble.com", "tags": ["gear"]}, True,
                                 {"title": "training_session_627312_1080p.mp4"})
        self.assertEqual(values["$set"]["studio_key"], "straightmenintrouble")
        self.assertEqual(values["$set"]["studio_watermark"], "Straight Men In Trouble")
        self.assertEqual(values["$set"]["title"], "Training Session")
        self.assertIn("straight men in trouble", values["$addToSet"]["tags"]["$each"])

    def test_studio_title_uses_saved_filename_instead_of_caption_title(self):
        previous = {"title": "Old AI-generated title", "original_filename": "wkv_120_cntryclub_120913_pt1.mp4"}
        result = {"watermark": "Example Studio", "title": "A Shirtless Man", "caption": "A shirtless man."}
        update = metadata_update(result, False, previous)
        self.assertEqual(update["$set"]["title"], "Country Club (Part 1)")
        self.assertIn("example studio", update["$addToSet"]["tags"]["$each"])
        self.assertNotIn("title", metadata_update(result, True, {**previous, "title_locked": True})["$set"])

    def test_legacy_filename_with_spaces_is_preserved_when_replaced(self):
        update = metadata_update({"watermark": "Example Studio"}, False, {"title": "Country Club 1080p.mp4"})
        self.assertEqual(update["$set"]["title"], "Country Club")
        self.assertEqual(update["$set"]["original_filename"], "Country Club 1080p.mp4")

    def test_studio_only_country_club_uses_actual_filename(self):
        doc = {"title": "wkv_120_cntryclub_120913_pt1.mp4"}
        update = detect_studio_updates(doc, "Straight Men In Trouble")
        self.assertEqual(update["$set"]["title"], "Country Club (Part 1)")
        self.assertEqual(update["$set"]["original_filename"], doc["title"])
        self.assertEqual(update["$addToSet"]["tags"], "straight men in trouble")
        self.assertNotIn("ai_caption", update["$set"])
        self.assertNotIn("title", detect_studio_updates(
            {**doc, "title_locked": True}, "Straight Men In Trouble")["$set"])
        self.assertEqual(detect_studio_updates(doc, None)["$set"]["title"], "Country Club (Part 1)")
        self.assertEqual(detect_studio_updates(
            {"title": "AI caption title", "original_filename": doc["title"]},
            "Straight Men In Trouble")["$set"]["title"], "Country Club (Part 1)")
        self.assertNotIn("title", detect_studio_updates(
            {"title": "Caption-derived name"}, "Straight Men In Trouble")["$set"])
        update = detect_studio_updates(
            {"original_filename": "wkv_120_cntryclub_120913.mp4", "title": "Country Club Part 7"},
            "Straight Men In Trouble")
        self.assertEqual(update["$set"]["title"], "Country Club")
        self.assertEqual(detect_studio_updates(
            {"title": "Straight Men In Trouble: Country Club"}, "Straight Men In Trouble")["$set"]["title"],
            "Country Club")


    def test_manual_title_preserved(self):
        values = metadata_update({"watermark": "FratX"}, False, {"title": "My custom title"})
        self.assertNotIn("title", values["$set"])
        self.assertEqual(values["$set"]["studio_key"], "fratx")


class FilenameTitleTests(unittest.TestCase):
    def test_hint_cleans_coded_filenames(self):
        for raw, want in [("wkv_120_cntryclub_120913_pt1", "Country Club (Part 1)"), ("wkv_120_cntryclub_120913_pt1.mp4", "Country Club (Part 1)"),
                          ("college_jock-(309)", "College Jock"), ("wkv_125_wrstlg_match_031514_part2", "Wrestling Match (Part 2)"), ("Country Club (Part3).mp4", "Country Club (Part 3)"),
                          ("coll_bldg_apt_univ", "College Building Apartment University")]:
            self.assertEqual(extract_title_hint_from_filename(raw), want, raw)
        for raw in ("IMG_1234", "video_001", "scene1_mobile", "wkv_120_xcvbn_120913", "", None, 5):
            self.assertIsNone(extract_title_hint_from_filename(raw), raw)
        self.assertEqual(extract_title_hint_from_filename("IMG_1234", "wkv_120_cntryclub_120913.mp4"), "Country Club")

    def test_picker_temp_names_are_eligible_for_ai_repair(self):
        raw = "rn_image_picker_lib_temp_a12b.jpg"
        existing = "rn image picker lib temp a12b"
        self.assertEqual(upload_display_title(raw, "image"), "Photo")
        self.assertEqual(upload_display_title("Summer Trip", "image"), "Summer Trip")
        self.assertTrue(is_raw_filename_title(existing))
        self.assertIsNone(extract_title_hint_from_filename(existing, raw))
        result = {"title": "Summer Trip", "caption": "A summer trip."}
        previous = {"title": existing, "original_filename": raw}
        self.assertEqual(metadata_update(result, False, previous)["$set"]["title"], "Summer Trip")
        self.assertNotIn("title", metadata_update(result, True, {**previous, "title_locked": True})["$set"])

    def test_original_filename_placeholders_do_not_override_ai_titles(self):
        result = {"title": "Summer Trip", "caption": "A summer trip."}
        for raw in ("Original", "0474 Original", "9170_original.jpg", "IMG_0446_original.png"):
            with self.subTest(raw=raw):
                self.assertTrue(is_raw_filename_title(raw))
                self.assertIsNone(extract_title_hint_from_filename(raw))
                self.assertEqual(upload_display_title(raw, "image"), "Photo")
                previous = {"title": raw, "original_filename": raw}
                self.assertEqual(metadata_update(result, False, previous)["$set"]["title"], "Summer Trip")
                locked = metadata_update(result, True, {**previous, "title_locked": True})["$set"]
                self.assertNotIn("title", locked)
        self.assertEqual(extract_title_hint_from_filename("Original_Cast_Reunion_pt2.jpg"),
                         "Original Cast Reunion (Part 2)")

    def test_raw_filename_detection(self):
        for raw in ("wkv_120_cntryclub_120913_pt1", "college_jock-(309)", "clip.mp4", "a-120913-b"):
            self.assertTrue(is_raw_filename_title(raw), raw)
        for ok in ("Country Club", "Shirtless Leather Outdoor", "Hello", "", None):
            self.assertFalse(is_raw_filename_title(ok), ok)

    def test_raw_title_resolves_to_clean_title_even_when_ai_does_not_replace(self):
        prev = {"title": "wkv_120_cntryclub_120913_pt1"}
        values = metadata_update({"caption": "Two men in a locker room.", "title": "Two Men Locker"}, False, prev)["$set"]
        self.assertEqual(values["title"], "Country Club (Part 1)")
        studio = metadata_update({"watermark": "StraightUpGuys", "caption": "Two men."}, False, prev)["$set"]
        self.assertEqual(studio["title"], "Country Club (Part 1)")
        values = metadata_update({"caption": "A shirtless man poses outdoors.", "title": "Shirtless Man"}, False,
                                 {"title": "college_jock-(309)", "original_filename": "college_jock-(309).mp4"})["$set"]
        self.assertEqual(values["title"], "College Jock")

    def test_ai_title_used_when_filename_has_no_hint(self):
        values = metadata_update({"caption": "A shirtless man poses outdoors.", "title": "Shirtless Man Outdoors"}, False,
                                 {"title": "IMG_1234_5678"})["$set"]
        self.assertEqual(values["title"], "Shirtless Man Outdoors")

    def test_title_lock_always_wins(self):
        prev = {"title": "wkv_120_cntryclub_120913_pt1", "title_locked": True}
        for result in ({"caption": "Two men.", "title": "Two Men"}, {"watermark": "FratX", "caption": "Two men."}):
            update = metadata_update(result, True, prev)
            self.assertNotIn("title", update["$set"])
        self.assertEqual(update["$set"]["studio_key"], "fratx")

class ArchiveTitleTests(unittest.TestCase):
    def test_descriptive_filename_wins_and_original_part_is_kept(self):
        self.assertEqual(archive_title({"original_filename": "wkv_120_cntryclub_120913_pt2.wmv"},
                                       "Model title (Part 8)"), "Country Club (Part 2)")
        self.assertEqual(archive_title({"original_filename": "Captive_Cadet_(Part3).mp4"},
                                       "Other name"), "Captive Cadet (Part 3)")

    def test_opaque_filename_uses_ai_and_never_adds_model_part(self):
        for original in ("0987245.mp4", "wkv_075_789876_pt6.wmv", "gtrplkx.mp4", "IMG_1045.jpg"):
            with self.subTest(original=original):
                expected = "A Leather Bag (Part 6)" if "pt6" in original else "A Leather Bag"
                self.assertEqual(archive_title({"original_filename": original}, "A Leather Bag (Part 9)"), expected)

    def test_archive_writes_caption_and_tags_with_title_and_studio(self):
        doc = {"title": "0987245.mp4", "original_filename": "0987245_pt2.mp4",
               "tags": ["my own tag"]}
        result = {"title": "A leather bag", "caption": "A leather bag on a bench.",
                  "tags": ["bag"], "watermark": "ExampleStudio.com"}
        update = metadata_update(result, True, doc, archive=True)
        values = update["$set"]
        self.assertEqual(values["title"], "A leather bag (Part 2)")
        self.assertIn("A leather bag on a bench.", values["description"])
        self.assertIn("bag", update["$addToSet"]["tags"]["$each"])
        locked = metadata_update(result, True, {**doc, "title_locked": True,
                                 "description": "My own description."}, archive=True)
        self.assertNotIn("title", locked["$set"])
        self.assertNotIn("description", locked["$set"])
