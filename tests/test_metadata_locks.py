"""Persistent title and studio locks: guarded automated writes, manual edits and authorization."""
import asyncio
import pathlib
import re
import sys
import threading
import unittest

from bson import ObjectId

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cloudflare import metadata_locks as ml  # noqa: E402
from cloudflare.ai_metadata import metadata_update  # noqa: E402

try:
    import mongomock
except ImportError:  # pragma: no cover
    mongomock = None

BUILT = ROOT / ".cloud-native" / "backend" / "server.py"
RESULT = {"watermark": "FratX", "caption": "A shirtless man in a gym.", "title": "Gym session", "tags": ["shirtless"]}


def make_doc(**extra):
    doc = {"_id": ObjectId(), "storage_path": "a/b.mp4", "is_deleted": False, "title": "training_session_1080p.mp4",
           "description": "", "tags": [], "author_id": "owner1"}
    doc.update(extra)
    return doc


def eligible(doc):
    return {"_id": doc["_id"], "storage_path": doc["storage_path"], "is_deleted": {"$ne": True}}


def run_job(coll, doc, result=RESULT, stale=None, skipped=None):
    """What analyze_media_ai does: read the record, build the update, write it guarded.
    stale lets a test pass the copy read earlier than the current stored record."""
    read = stale if stale is not None else coll.find_one({"_id": doc["_id"]})
    update = metadata_update(result, True, read)
    return ml.apply_metadata_update(coll, eligible(doc), read, update, skipped)


class Backends:
    """Shared scenarios; run against mongomock (a real mongod could not be started on this box)."""

    def collection(self):
        raise NotImplementedError

    def setUp(self):
        self.coll = self.collection()

    def put(self, **extra):
        doc = make_doc(**extra)
        self.coll.insert_one(doc)
        return doc

    def get(self, doc):
        return self.coll.find_one({"_id": doc["_id"]})

    # ---- locked fields -----------------------------------------------------------------------
    def test_locked_title_is_kept_while_other_fields_update(self):
        doc = self.put(title="My own title", title_locked=True)
        skipped = []
        self.assertTrue(run_job(self.coll, doc, skipped=skipped))
        after = self.get(doc)
        self.assertEqual(after["title"], "My own title")
        self.assertEqual(after["studio_watermark"], "FratX")
        self.assertEqual(after["ai_metadata_status"], "complete")

    def test_locked_studio_is_kept_and_title_follows_it(self):
        doc = self.put(studio_watermark="Manual Studio", studio_key="manualstudio", studio_locked=True)
        skipped = []
        run_job(self.coll, doc, skipped=skipped)
        after = self.get(doc)
        self.assertEqual(after["studio_watermark"], "Manual Studio")
        self.assertEqual(after["studio_key"], "manualstudio")
        # Filename-only studio titles (Dec 13 owner rule): the studio stays metadata and a tag,
        # and the unlocked title is not prefixed with the studio name.
        self.assertEqual(after["title"], "Training Session")
        self.assertFalse(after["title"].startswith("Manual Studio:"))
        self.assertIn("manual studio", after["tags"])
        self.assertIn("studio", skipped)
        self.assertNotIn("FratX", after["description"])

    def test_both_locked_leaves_title_and_studio_alone(self):
        doc = self.put(title="Keep", title_locked=True, studio_watermark="Mine", studio_key="mine", studio_locked=True)
        run_job(self.coll, doc)
        after = self.get(doc)
        self.assertEqual((after["title"], after["studio_watermark"]), ("Keep", "Mine"))
        self.assertTrue(after["ai_analyzed"])

    # ---- unlocked fields ---------------------------------------------------------------------
    def test_unlocked_fields_update_as_before(self):
        doc = self.put(title_locked=False, studio_locked=False)
        skipped = []
        run_job(self.coll, doc, skipped=skipped)
        after = self.get(doc)
        self.assertEqual(after["title"], "Training Session")
        self.assertEqual(after["studio_watermark"], "FratX")
        self.assertIn("Visible studio watermark: FratX.", after["description"])
        self.assertEqual(skipped, [])

    def test_unlocking_lets_automation_update_again(self):
        doc = self.put(title="Manual", title_locked=True)
        run_job(self.coll, doc)
        self.assertEqual(self.get(doc)["title"], "Manual")
        self.coll.update_one({"_id": doc["_id"]}, {"$set": {"title_locked": False}})
        run_job(self.coll, doc)
        self.assertEqual(self.get(doc)["title"], "Manual")

    def test_matches_unguarded_result_when_nothing_is_locked(self):
        doc = self.put()
        expected = metadata_update(RESULT, True, doc)["$set"]
        run_job(self.coll, doc)
        after = self.get(doc)
        for key in ("title", "description", "studio_watermark", "studio_key", "ai_caption", "ai_tags", "category"):
            if key in expected:
                self.assertEqual(after[key], expected[key], key)

    # ---- legacy records ----------------------------------------------------------------------
    def test_missing_lock_fields_are_unlocked(self):
        doc = self.put()
        self.assertNotIn("title_locked", doc)
        run_job(self.coll, doc)
        self.assertEqual(self.get(doc)["title"], "Training Session")

    def test_null_and_non_boolean_lock_values_are_unlocked(self):
        doc = self.put(title_locked=None, studio_locked="yes")
        run_job(self.coll, doc)
        self.assertEqual(self.get(doc)["title"], "Training Session")

    # ---- concurrent updates ------------------------------------------------------------------
    def test_lock_set_after_the_job_read_the_record_still_wins(self):
        doc = self.put()
        stale = self.coll.find_one({"_id": doc["_id"]})  # the job's read: unlocked
        sets, _ = ml.manual_lock_ops(stale, "Hand written", "Real Studio")
        self.coll.update_one({"_id": doc["_id"]}, {"$set": {"title": "Hand written", **sets}})
        skipped = []
        run_job(self.coll, doc, stale=stale, skipped=skipped)
        after = self.get(doc)
        self.assertEqual(after["title"], "Hand written")
        self.assertEqual(after["studio_watermark"], "Real Studio")
        self.assertTrue(after["title_locked"] and after["studio_locked"])
        self.assertTrue(after["ai_analyzed"])
        self.assertTrue({"title", "studio"} <= set(skipped))

    def test_description_not_written_after_concurrent_studio_lock(self):
        doc = self.put()
        stale = self.coll.find_one({"_id": doc["_id"]})
        self.coll.update_one({"_id": doc["_id"]}, {"$set": {"studio_locked": True, "studio_watermark": "Real"}})
        run_job(self.coll, doc, stale=stale)
        self.assertNotIn("FratX", self.get(doc)["description"])

    def test_threaded_race_never_overwrites_a_manual_edit(self):
        for _ in range(25):
            doc = self.put()
            stale = self.coll.find_one({"_id": doc["_id"]})
            go = threading.Barrier(2)

            def manual():
                go.wait()
                sets, _ = ml.manual_lock_ops(stale, "Hand written", "Real Studio")
                self.coll.update_one({"_id": doc["_id"]}, {"$set": {"title": "Hand written", **sets}})

            def job():
                go.wait()
                run_job(self.coll, doc, stale=stale)

            threads = [threading.Thread(target=manual), threading.Thread(target=job)]
            [t.start() for t in threads]
            [t.join() for t in threads]
            after = self.get(doc)
            # Whatever the order, the manual values and locks are what remain.
            self.assertEqual(after["title"], "Hand written")
            self.assertEqual(after["studio_watermark"], "Real Studio")
            self.assertTrue(after["title_locked"] and after["studio_locked"])


@unittest.skipIf(mongomock is None, "mongomock not installed")
class MockBackend(Backends, unittest.TestCase):
    def collection(self):
        return mongomock.MongoClient().db.media


class ManualEditTests(unittest.TestCase):
    def test_changed_title_locks_and_unchanged_does_not(self):
        media = {"title": "Old"}
        self.assertEqual(ml.manual_lock_ops(media, "New")[0], {"title_locked": True})
        self.assertEqual(ml.manual_lock_ops(media, "Old")[0], {})
        self.assertEqual(ml.manual_lock_ops(media, None)[0], {})

    def test_studio_edit_normalizes_and_locks(self):
        sets, unsets = ml.manual_lock_ops({"title": "t"}, None, "  straightmenintrouble.com ")
        self.assertEqual(sets["studio_watermark"], "Straight Men In Trouble")
        self.assertEqual(sets["studio_key"], "straightmenintrouble")
        self.assertTrue(sets["studio_locked"])
        self.assertEqual(unsets, {})

    def test_unchanged_studio_does_not_lock(self):
        self.assertEqual(ml.manual_lock_ops({"studio_watermark": "FratX"}, None, "FratX"), ({}, {}))

    def test_clearing_studio_locks_it_empty(self):
        sets, unsets = ml.manual_lock_ops({"studio_watermark": "FratX"}, None, "  ")
        self.assertEqual(sets, {"studio_locked": True})
        self.assertEqual(set(unsets), {"studio_watermark", "studio_key"})

    def test_invalid_studio_is_rejected(self):
        for bad in ("<script>", "none", "x"):
            with self.assertRaises(ml.LockError) as caught:
                ml.manual_lock_ops({}, None, bad)
            self.assertEqual(caught.exception.status, 400)

    def test_explicit_lock_overrides_automatic_lock(self):
        sets, _ = ml.manual_lock_ops({"title": "Old"}, "New", None, title_locked=False)
        self.assertEqual(sets, {"title_locked": False})
        self.assertEqual(ml.manual_lock_ops({}, None, None, studio_locked=True)[0], {"studio_locked": True})

    def test_locks_never_reach_the_title_from_ai_when_locked_in_metadata_update(self):
        update = metadata_update(RESULT, True, {"title": "Mine", "title_locked": True})
        self.assertNotIn("title", update["$set"])


class AuthorizationTests(unittest.TestCase):
    MEDIA = {"_id": ObjectId(), "author_id": "owner1"}

    def code(self, media, user):
        try:
            ml.authorize_edit(media, user)
        except ml.LockError as error:
            return error.status
        return 200

    def test_matrix(self):
        user = lambda uid, role="member": {"_id": uid, "role": role}  # noqa: E731
        self.assertEqual(self.code(self.MEDIA, None), 401)
        self.assertEqual(self.code(self.MEDIA, user("stranger")), 403)
        self.assertEqual(self.code(self.MEDIA, user("owner1")), 200)
        self.assertEqual(self.code(self.MEDIA, user("a", "admin")), 200)
        self.assertEqual(self.code(self.MEDIA, user("m", "moderator")), 200)
        self.assertEqual(self.code(None, user("owner1")), 404)

    def test_private_hidden_and_deleted_posts_are_not_revealed(self):
        stranger = {"_id": "stranger", "role": "member"}
        for flag in ("is_private", "hidden", "is_deleted"):
            self.assertEqual(self.code({**self.MEDIA, flag: True}, stranger), 404)
        self.assertEqual(self.code({**self.MEDIA, "is_private": True}, {"_id": "owner1", "role": "member"}), 200)
        self.assertEqual(self.code({**self.MEDIA, "hidden": True}, {"_id": "x", "role": "admin"}), 200)


class FakeHTTPException(Exception):
    def __init__(self, status_code, detail=None):
        self.status_code, self.detail = status_code, detail


class AsyncMedia:
    """Async wrapper with the Motor call shape over a sync collection."""

    def __init__(self, coll):
        self.coll = coll

    async def find_one(self, query, *a, **k):
        return self.coll.find_one(query)

    async def update_one(self, query, update, *a, **k):
        return self.coll.update_one(query, update)


@unittest.skipUnless(BUILT.exists() and mongomock, "built server.py or mongomock missing")
class BuiltRouteTests(unittest.TestCase):
    """Runs the generated edit_media and /locks routes against a fake database."""

    @classmethod
    def setUpClass(cls):
        import subprocess
        from typing import Optional
        # Other suites rebuild .cloud-native differently; make sure it is the mongo-only build.
        if "import metadata_locks" not in BUILT.read_text(encoding="utf-8"):
            subprocess.run([sys.executable, "cloudflare_build.py", "--prepare-mongo-only"], cwd=ROOT, check=True,
                           stdout=subprocess.DEVNULL)

        class BaseModel:  # minimal stand-in: Optional fields with None defaults
            def __init__(self, **kw):
                for name in type(self).__annotations__:
                    setattr(self, name, kw.get(name, getattr(type(self), name, None)))
        src = BUILT.read_text(encoding="utf-8")
        model = src[src.index("class MediaEditReq(BaseModel):"):src.index("class RoleReq(BaseModel):")]
        start = src.index('@api_router.put("/media/{media_id}")\nasync def edit_media')
        routes = src[start:src.index("\nMENTION_RX = re.compile(", start)]
        cls.coll = mongomock.MongoClient().db.media
        cls.ns = {
            "BaseModel": BaseModel, "Optional": Optional, "ObjectId": ObjectId, "HTTPException": FakeHTTPException,
            "Depends": lambda f: f, "get_current_user": lambda: None, "db": type("DB", (), {"media": AsyncMedia(cls.coll)})(),
            "metadata_locks": ml, "serialize_media": lambda m: {k: v for k, v in m.items() if k != "_id"} | {"id": str(m["_id"])},
            "full_media_url": lambda m: "u", "_sync_post_people": None,
            "api_router": type("R", (), {"put": lambda self, path: (lambda fn: fn)})(),
        }

        async def sync_people(fresh, user):
            return fresh
        cls.ns["_sync_post_people"] = sync_people
        exec(model + "\n" + routes, cls.ns)

    def setUp(self):
        self.doc = make_doc(author_id="owner1", title="Old title")
        self.coll.insert_one(self.doc)
        self.owner = {"_id": "owner1", "role": "member"}
        self.stranger = {"_id": "other", "role": "member"}
        self.mid = str(self.doc["_id"])

    def call(self, name, *args):
        return asyncio.run(self.ns[name](*args))

    def stored(self):
        return self.coll.find_one({"_id": self.doc["_id"]})

    def test_route_signatures_require_a_signed_in_user(self):
        src = BUILT.read_text(encoding="utf-8")
        for name in ("edit_media", "set_media_locks"):
            self.assertRegex(src, r"async def %s\([^)]*Depends\(get_current_user\)" % name)

    def test_manual_title_edit_locks_title(self):
        self.call("edit_media", self.mid, self.ns["MediaEditReq"](title="New title"), self.owner)
        stored = self.stored()
        self.assertEqual((stored["title"], stored["title_locked"]), ("New title", True))
        self.assertNotIn("studio_locked", stored)

    def test_saving_without_changes_does_not_lock(self):
        self.call("edit_media", self.mid, self.ns["MediaEditReq"](title="Old title", description="d"), self.owner)
        self.assertNotIn("title_locked", self.stored())

    def test_manual_studio_edit_sets_and_locks_studio(self):
        out = self.call("edit_media", self.mid, self.ns["MediaEditReq"](studio="FratX"), self.owner)
        stored = self.stored()
        self.assertEqual((stored["studio_watermark"], stored["studio_key"], stored["studio_locked"]), ("FratX", "fratx", True))
        self.assertEqual(out["studio"] if "studio" in out else out["studio_watermark"], "FratX")

    def test_lock_and_unlock_routes_for_owner(self):
        Req = self.ns["MediaLocksReq"]
        out = self.call("set_media_locks", self.mid, Req(title_locked=True, studio_locked=True), self.owner)
        self.assertEqual((out["title_locked"], out["studio_locked"]), (True, True))
        out = self.call("set_media_locks", self.mid, Req(title_locked=False), self.owner)
        self.assertEqual((out["title_locked"], out["studio_locked"]), (False, True))
        self.assertIs(self.stored()["title_locked"], False)

    def test_staff_may_lock(self):
        out = self.call("set_media_locks", self.mid, self.ns["MediaLocksReq"](title_locked=True), {"_id": "a", "role": "admin"})
        self.assertTrue(out["title_locked"])

    def test_unauthorized_users_cannot_change_locks_or_metadata(self):
        Req, Edit = self.ns["MediaLocksReq"], self.ns["MediaEditReq"]
        before = self.stored()
        for who, code in ((None, 401), (self.stranger, 403)):
            with self.assertRaises(FakeHTTPException) as caught:
                self.call("set_media_locks", self.mid, Req(title_locked=True), who)
            self.assertEqual(caught.exception.status_code, code)
        with self.assertRaises(FakeHTTPException) as caught:
            self.call("edit_media", self.mid, Edit(title="Hijack", studio="Evil", title_locked=False), self.stranger)
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(self.stored(), before)

    def test_unknown_private_and_bad_requests(self):
        Req = self.ns["MediaLocksReq"]
        with self.assertRaises(FakeHTTPException) as caught:
            self.call("set_media_locks", str(ObjectId()), Req(title_locked=True), self.owner)
        self.assertEqual(caught.exception.status_code, 404)
        self.coll.update_one({"_id": self.doc["_id"]}, {"$set": {"is_private": True}})
        with self.assertRaises(FakeHTTPException) as caught:
            self.call("set_media_locks", self.mid, Req(title_locked=True), self.stranger)
        self.assertEqual(caught.exception.status_code, 404)
        with self.assertRaises(FakeHTTPException) as caught:
            self.call("set_media_locks", self.mid, Req(), self.owner)
        self.assertEqual(caught.exception.status_code, 400)
        with self.assertRaises(FakeHTTPException) as caught:
            self.call("edit_media", self.mid, self.ns["MediaEditReq"](studio="<b>"), self.owner)
        self.assertEqual(caught.exception.status_code, 400)

    def test_automated_write_path_is_guarded_in_the_built_server(self):
        src = BUILT.read_text(encoding="utf-8")
        self.assertIn("metadata_locks.apply_metadata_update(sync.media, eligible, doc, update)", src)
        self.assertNotIn('update_one({**eligible, "title": doc.get("title")}', src)
        self.assertIn('"title_locked": m.get("title_locked") is True', src)


class PatchTests(unittest.TestCase):
    def test_missing_anchor_fails_the_build(self):
        with self.assertRaises(RuntimeError):
            ml.patch_server("nothing here")


if __name__ == "__main__":
    unittest.main()
