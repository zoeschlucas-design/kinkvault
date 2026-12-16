import unittest
from unittest import mock

from cloudflare import studio_collections as collections
from cloudflare import studio_directory as directory
from cloudflare.studio_directory import collection_groups, merge_near_keys, near_close, normalize_key

STUDIO = "Straight Up Guys"


def row(oid, filename, kind, studio=STUDIO):
    return {"_id": oid, "original_filename": filename, "media_type": kind, "studio_watermark": studio}


SET = [row("p1", "locker_room_sliders-(43).jpg", "image"), row("p2", "locker_room_sliders-(78).jpg", "image"),
       row("v1", "SUG_locker_room_sliders_720p.mp4", "video")]


def ids(group):
    return sorted(group["image"] + group["video"])


class NormalizeKeyTests(unittest.TestCase):
    def test_strips_quality_generic_studio_dates_and_counters(self):
        cases = {"sug sliders 720p": "sliders", "sliders full video hd": "sliders",
                 "straightupguys locker room 2023 05 01": "locker room", "locker room 20230501 3": "locker room",
                 "straight up guys sliders pics": "sliders", "sliders web 1080p mp4": "sliders",
                 "sliders preview": "sliders", "camp tour 4k trailer": "camp tour"}
        for raw, expected in cases.items():
            self.assertEqual(normalize_key(raw, STUDIO), expected, raw)

    def test_falls_back_when_nothing_meaningful_is_left(self):
        self.assertEqual(normalize_key("video 12", STUDIO), "video 12")
        self.assertEqual(normalize_key("sug hd", STUDIO), "sug hd")

    def test_inner_numbers_survive(self):
        self.assertEqual(normalize_key("4 on 1 sliders", STUDIO), "4 on 1 sliders")


class NearMergeTests(unittest.TestCase):
    def test_plural_spacing_and_typo(self):
        self.assertTrue(near_close("slider", "sliders"))
        self.assertTrue(near_close("jock strap", "jockstrap"))
        self.assertTrue(near_close("locker room", "lockr room"))
        self.assertTrue(near_close("aftr match", "after match"))
        self.assertTrue(near_close("office invsion", "office invasion"))
        for a, b in (("barefoot gag", "barefoot dad"), ("boxer bound", "biker bound"), ("duct taped", "duct tape"),
                     ("smart dresser", "sharp dresser"), ("wrestler roped", "wrestler ripped"), ("track tied", "tracked tied")):
            self.assertFalse(near_close(a, b), (a, b))
        self.assertFalse(near_close("4 on 1 sliders", "3 on 1 sliders"))
        self.assertFalse(near_close("jock", "jocks2"))
        self.assertFalse(near_close("camp", "cams"))  # short keys never typo-merge

    def test_folds_into_the_larger_key(self):
        self.assertEqual(merge_near_keys({"sliders": 9, "slider": 2})["slider"], "sliders")

    def test_word_prefix_folds_only_when_unambiguous(self):
        one = merge_near_keys({"sliders": 6, "sliders locker room": 1}, {"sliders": {"image"}, "sliders locker room": {"video"}})
        self.assertEqual(one["sliders locker room"], "sliders")
        videos = merge_near_keys({"clear tape": 3, "clear tape gag": 1}, {"clear tape": {"video"}, "clear tape gag": {"video"}})
        self.assertEqual(videos["clear tape gag"], "clear tape gag")
        two = merge_near_keys({"wrestling": 6, "wrestling match": 2, "wrestling practice": 2})
        self.assertEqual(two, {"wrestling": "wrestling", "wrestling match": "wrestling match",
                               "wrestling practice": "wrestling practice"})


class CollectionGroupingTests(unittest.TestCase):
    def test_v1_keeps_the_video_separate(self):
        groups = collection_groups(SET, filenames_only=True, v2=False)
        self.assertEqual([ids(g) for g in groups], [["p1", "p2"]])

    def test_v2_joins_photos_and_video_and_keeps_the_v1_id(self):
        v1, = collection_groups(SET, filenames_only=True, v2=False)
        group, = collection_groups(SET, filenames_only=True, v2=True)
        self.assertEqual((group["image"], group["video"]), (["p1", "p2"], ["v1"]))
        self.assertEqual(group["id"], v1["id"])
        self.assertEqual(len(group["parts"]), 2)

    def test_v2_folds_plurals_within_one_studio_only(self):
        rows = SET + [row("p3", "locker_room_slider-(1).jpg", "image"), row("x1", "locker_room_sliders-(2).jpg", "image", "Other Studio")]
        group, = collection_groups([r for r in rows if r["studio_watermark"] == STUDIO], filenames_only=True, v2=True)
        self.assertEqual(ids(group), ["p1", "p2", "p3", "v1"])

    def test_default_follows_the_flag(self):
        with mock.patch.object(directory, "GROUPING_V2", True):
            self.assertEqual([ids(g) for g in collection_groups(SET, filenames_only=True)], [["p1", "p2", "v1"]])


class SavedStateWinsTests(unittest.TestCase):
    def view(self, state, rows=SET):
        with mock.patch.object(directory, "GROUPING_V2", True):
            return collections.view(state, rows, rows)[0]

    def parts(self):
        group, = collection_groups(SET, filenames_only=True, v2=True)
        photo = next(pid for pid, members in group["parts"].items() if "p1" in members)
        video = next(pid for pid, members in group["parts"].items() if "v1" in members)
        return photo, video

    def test_automatic_v2_group(self):
        groups = self.view(collections.empty("s"))
        self.assertEqual([g["members"] for g in groups.values()], [["p1", "p2", "v1"]])

    def test_assignment_locks_win(self):
        state = collections.empty("s")
        state["assignment_locks"] = ["v1"]
        self.assertEqual([g["members"] for g in self.view(state).values()], [["p1", "p2"]])

    def test_suppressed_v1_part_stays_out(self):
        photo, video = self.parts()
        state = collections.empty("s")
        state["suppressed"] = [video]
        self.assertEqual([g["members"] for g in self.view(state).values()], [["p1", "p2"]])
        state["suppressed"] = [photo]
        self.assertEqual(self.view(state), {})  # one member left: not a collection

    def test_manual_collection_and_merge_win(self):
        photo, _ = self.parts()
        state = collections.empty("s")
        state["collections"][photo] = {"name": "Renamed", "members": ["p1", "p2"], "name_locked": True}
        groups = self.view(state)
        self.assertEqual(list(groups), [photo])
        self.assertEqual(groups[photo]["name"], "Renamed")
        self.assertEqual(sum(g["members"].count("p1") for g in groups.values()), 1)
        manual = collections.empty("s")
        manual["collections"]["m"] = {"name": "Manual", "members": ["v1", "p1"]}
        manual["assignment_locks"] = ["p1", "v1"]
        manual["suppressed"] = [photo]
        self.assertEqual({k: g["members"] for k, g in self.view(manual).items()}, {"m": ["v1", "p1"]})

    def test_legacy_bookmark_of_a_folded_part_opens_the_v2_group(self):
        _, video = self.parts()
        query = {"studio_watermark": {"$in": [STUDIO]}}
        by_id = {r["_id"]: r for r in SET}
        state = collections.empty("s")
        with mock.patch.object(directory, "GROUPING_V2", True):
            group = collections.legacy_group(state, by_id, query, video)
        self.assertEqual(group["members"], ["p1", "p2", "v1"])


if __name__ == "__main__":
    unittest.main()
