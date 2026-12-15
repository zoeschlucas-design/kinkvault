import asyncio
import copy
import unittest

from pymongo.errors import DuplicateKeyError
from types import SimpleNamespace

from cloudflare import studio_collections as collections
from cloudflare.studio_directory import collection_groups


class MongoRegistry:
    def __init__(self):
        self.rows = {}

    async def find_one(self, match, session=None):
        return copy.deepcopy(self.rows.get(match["_id"]))

    async def update_one(self, match, update, upsert=False, session=None):
        document = self.rows.get(match["_id"])
        if document and document["revision"] != match["revision"]:
            if upsert:
                raise DuplicateKeyError("conflicting first write")
            return SimpleNamespace(matched_count=0, upserted_id=None)
        if document:
            document.update(copy.deepcopy(update["$set"]))
            document["revision"] += 1
            return SimpleNamespace(matched_count=1, upserted_id=None)
        if not upsert:
            return SimpleNamespace(matched_count=0, upserted_id=None)
        self.rows[match["_id"]] = {"_id": match["_id"], "revision": 1, **copy.deepcopy(update["$set"])}
        return SimpleNamespace(matched_count=0, upserted_id=match["_id"])


class StudioCollectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = SimpleNamespace(studio_collections=MongoRegistry())
        self.state = collections.empty("studio")
        self.groups = {"legacy": {"name": "Camp Tour", "members": ["a", "b"], "automatic": True}}
        self.media = {"a": {"_id": "a", "thumb_path": "a.jpg", "media_type": "image"},
                      "b": {"_id": "b", "thumb_path": "b.jpg", "media_type": "video"},
                      "c": {"_id": "c", "thumb_path": "c.jpg", "media_type": "video"}}

    def apply(self, **action):
        key = collections.apply(self.state, self.groups, self.media, action)
        self.groups.update(self.state["collections"])
        return key

    async def test_create_edit_and_cover_fallback_persist(self):
        key = self.apply(action="create", name="Session", media=["a", "b"])
        self.apply(action="edit", id=key, name="Training", description="Session notes", cover="b")
        self.assertEqual(await collections.save(self.db, self.state), 1)
        state = await collections.load(self.db, "studio")
        group = state["collections"][key]
        card = collections.card(key, group, self.media, lambda path: path)
        self.assertEqual((card["name"], card["description"], card["cover_url"], card["total"]),
                         ("Training", "Session notes", "b.jpg", 2))
        self.assertTrue(card["name_locked"] and card["cover_locked"])
        fallback = collections.card(key, group, {"a": self.media["a"]}, lambda path: path)
        self.assertEqual((fallback["cover_url"], fallback["total"]), ("a.jpg", 1))
        self.apply(action="edit", id=key, cover=None)
        self.assertFalse(group is self.state["collections"][key])
        self.assertFalse(self.state["collections"][key]["cover_locked"])

    async def test_bulk_add_move_remove_and_merge_are_nondestructive(self):
        key = self.apply(action="create", name="New group", media=["a", "c"])
        self.assertEqual(self.state["collections"]["legacy"]["members"], ["a", "b"])
        self.apply(action="move", id=key, media=["b"])
        self.assertEqual(self.state["collections"]["legacy"]["members"], ["a"])
        self.apply(action="remove", id=key, media=["a", "c"])
        self.assertEqual(self.state["collections"][key]["members"], ["b"])
        self.apply(action="merge", id=key, source="legacy")
        self.assertEqual(self.state["collections"][key]["members"], ["b", "a"])
        self.assertIn("legacy", self.state["suppressed"])
        self.apply(action="delete", id=key)
        self.assertEqual(set(self.media), {"a", "b", "c"})
        self.assertNotIn(key, self.state["collections"])

    async def test_reorder_move_studio_and_cover_reference(self):
        first = self.apply(action="create", name="First")
        second = self.apply(action="create", name="Second", media=["a"])
        self.apply(action="edit", id=second, cover="a")
        self.apply(action="reorder", order=[second, first, "legacy"])
        self.assertEqual(self.state["order"], [second, first, "legacy"])
        destination = collections.empty("destination")
        target = collections.move_collection(self.state, destination, self.groups, {}, second)
        self.assertEqual(destination["collections"][target]["cover"], "a")
        self.assertEqual(self.state["redirects"][second], {"studio": "destination", "id": target})
        self.assertNotIn(second, self.state["collections"])

    async def test_suggestions_cannot_overwrite_manual_name_or_assignment(self):
        key = self.apply(action="create", name="Manual", media=["a"])
        with self.assertRaisesRegex(collections.CollectionError, "name is locked"):
            self.apply(action="suggest", id=key, name="Model")
        with self.assertRaisesRegex(collections.CollectionError, "assignments are locked"):
            self.apply(action="suggest", id="legacy", media=["a"])
        self.apply(action="unlock", id=key, name=True, media=["a"])
        self.apply(action="suggest", id=key, name="Model")
        self.assertEqual(self.state["collections"][key]["name"], "Model")
        with self.assertRaisesRegex(collections.CollectionError, "unavailable"):
            self.apply(action="add", id=key, media=["unseen"])

    async def test_compare_and_swap_handles_concurrent_create_and_manual_locks(self):
        another = collections.empty("studio")
        results = await asyncio.gather(collections.save(self.db, self.state),
                                       collections.save(self.db, another), return_exceptions=True)
        self.assertEqual(sum(value == 1 for value in results), 1)
        self.assertEqual(sum(isinstance(value, collections.CollectionError) for value in results), 1)
        editor = await collections.load(self.db, "studio")
        indexer = await collections.load(self.db, "studio")
        editor["assignment_locks"] = ["a"]
        self.assertEqual(await collections.save(self.db, editor), 2)
        indexer["assignment_locks"] = []
        with self.assertRaisesRegex(collections.CollectionError, "changed"):
            await collections.save(self.db, indexer)
        self.assertEqual((await collections.load(self.db, "studio"))["assignment_locks"], ["a"])

    async def test_filenames_drive_grouping_and_old_records_do_not_require_fields(self):
        rows = [
            {"_id": "1", "media_type": "video", "title": "Different title", "original_filename": "Camp_Tour_pt10.mp4"},
            {"_id": "2", "media_type": "video", "title": "Another title", "original_filename": "Camp_Tour_pt2.mp4"},
            {"_id": "3", "media_type": "image", "title": "An AI title only"},
            {"_id": "4", "media_type": "image", "title": "An AI title only"},
        ]
        group, = collection_groups(rows, filenames_only=True)
        self.assertEqual((group["name"], group["video"]), ("Camp Tour", ["2", "1"]))
        fresh = await collections.load(self.db, "legacy")
        self.assertEqual(fresh["revision"], 0)
