"""Member privacy settings: enforcement for a stranger, a member, a follower, the owner and staff."""
import asyncio
import pathlib
import re
import unittest

from cloudflare import member_privacy as mp

BUILT = pathlib.Path(__file__).resolve().parent.parent / ".cloud-native"


def _get(doc, dotted):
    for part in dotted.split("."):
        if not isinstance(doc, dict) or part not in doc:
            return None
        doc = doc[part]
    return doc


def _matches(doc, query):
    for key, cond in query.items():
        if key == "$or":
            if not any(_matches(doc, q) for q in cond):
                return False
            continue
        value = _get(doc, key)
        if isinstance(cond, dict):
            for op, arg in cond.items():
                if op == "$in" and value not in arg:
                    return False
                if op == "$nin" and value in arg:
                    return False
                if op == "$ne" and value == arg:
                    return False
        elif value != cond:
            return False
    return True


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    async def to_list(self, length):
        return list(self.rows)


class _Collection:
    def __init__(self, rows):
        self.rows = rows

    def find(self, query=None, projection=None):
        return _Cursor([r for r in self.rows if _matches(r, query or {})])

    async def find_one(self, query):
        return next((r for r in self.rows if _matches(r, query)), None)


class _DB:
    def __init__(self, users, follows):
        self.users = _Collection(users)
        self.follows = _Collection(follows)


def run(coro):
    return asyncio.run(coro)


OWNER = {"_id": "owner"}
MEMBER = {"_id": "member", "role": "user"}
FOLLOWER = {"_id": "follower", "role": "user"}
STAFF = {"_id": "staff", "role": "moderator"}
FOLLOWS = [{"follower_id": "follower", "following_id": "owner"}]


def world(**privacy):
    owner = dict(OWNER, privacy=privacy) if privacy else dict(OWNER)
    mp.invalidate()
    return owner, _DB([owner, MEMBER, FOLLOWER, STAFF], FOLLOWS)


VIEWERS = {"stranger": None, "member": MEMBER, "follower": FOLLOWER, "owner": OWNER, "staff": STAFF}


class DefaultsTests(unittest.TestCase):
    def test_existing_members_keep_todays_behavior(self):
        owner, db = world()
        self.assertEqual(mp.settings_of(owner), {"profile_visibility": "public", "incognito": False,
                                                 "blur_nsfw": False, "discoverable": True, "show_activity": True})
        for name, viewer in VIEWERS.items():
            self.assertTrue(run(mp.can_view_profile(db, viewer, owner)), name)
            self.assertEqual(run(mp.hidden_authors(db, viewer)), set(), name)
            self.assertEqual(run(mp.undiscoverable_authors(db, viewer)), set(), name)
            self.assertTrue(mp.activity_visible(viewer, owner), name)
        self.assertTrue(mp.identified_view_allowed(owner))
        query = {"is_deleted": {"$ne": True}}
        self.assertEqual(mp.exclude_authors(query, set()), {"is_deleted": {"$ne": True}})

    def test_malformed_stored_values_fall_back_to_defaults(self):
        settings = mp.settings_of({"privacy": {"profile_visibility": "secret", "discoverable": "no"}})
        self.assertEqual(settings["profile_visibility"], "public")
        self.assertTrue(settings["discoverable"])


class ProfileVisibilityTests(unittest.TestCase):
    def check(self, visibility, expected):
        owner, db = world(profile_visibility=visibility)
        for name, viewer in VIEWERS.items():
            self.assertEqual(run(mp.can_view_profile(db, viewer, owner)), expected[name], (visibility, name))
            hidden = "owner" in run(mp.hidden_authors(db, viewer))
            self.assertEqual(hidden, not expected[name], (visibility, name, "listings"))
            self.assertEqual(run(mp.can_view_author(db, viewer, "owner")), expected[name], (visibility, name, "detail"))

    def test_members_only(self):
        self.check("members", {"stranger": False, "member": True, "follower": True, "owner": True, "staff": True})

    def test_followers_only(self):
        self.check("followers", {"stranger": False, "member": False, "follower": True, "owner": True, "staff": True})

    def test_listing_queries_exclude_hidden_authors(self):
        query = {"author_id": {"$in": ["owner", "other"]}}
        mp.exclude_authors(query, {"owner"})
        self.assertEqual(query["author_id"], {"$in": ["owner", "other"], "$nin": ["owner"]})
        query = {"author_id": "owner"}
        mp.exclude_authors(query, {"owner"})
        self.assertFalse(_matches({"author_id": "owner"}, query))
        self.assertEqual(mp.drop_authors([{"author_id": "owner"}, {"author_id": "x"}], {"owner"}), [{"author_id": "x"}])

    def test_restricted_profile_omits_private_fields(self):
        public = {"id": "owner", "username": "o", "display_name": "O", "avatar_url": None, "bio": "secret",
                  "cover_url": "c", "profile_song": {"url": "s"}, "email": "e", "privacy": {}}
        out = mp.restricted_profile(public, "followers", False, 3, 4)
        self.assertEqual(out["restricted"], "followers")
        self.assertEqual(out["bio"], "")
        self.assertIsNone(out["cover_url"])
        self.assertNotIn("email", out)
        self.assertNotIn("privacy", out)


class ActivityStatusTests(unittest.TestCase):
    def test_hidden_status_only_for_owner_and_staff(self):
        owner = dict(OWNER, show_activity=False)
        expected = {"stranger": False, "member": False, "follower": False, "owner": True, "staff": True}
        for name, viewer in VIEWERS.items():
            self.assertEqual(mp.activity_visible(viewer, owner), expected[name], name)


class DiscoverabilityTests(unittest.TestCase):
    def test_opted_out_member_is_hidden_from_discovery(self):
        owner, db = world(discoverable=False)
        expected = {"stranger": True, "member": True, "follower": False, "owner": False, "staff": False}
        for name, viewer in VIEWERS.items():
            self.assertEqual("owner" in run(mp.undiscoverable_authors(db, viewer)), expected[name], name)
            self.assertEqual("owner" in run(mp.discovery_excluded(db, viewer)), expected[name], name)
            # Discoverability does not lock the profile itself.
            self.assertTrue(run(mp.can_view_profile(db, viewer, owner)), name)


class IncognitoAndBlurTests(unittest.TestCase):
    def test_incognito_blocks_identified_views_only_for_that_member(self):
        incognito = dict(MEMBER, privacy={"incognito": True})
        self.assertFalse(mp.identified_view_allowed(incognito))
        self.assertFalse(mp.identified_view_allowed(None))
        self.assertTrue(mp.identified_view_allowed(FOLLOWER))

    def test_blur_is_a_viewer_preference_that_changes_no_access(self):
        owner, db = world(blur_nsfw=True)
        self.assertTrue(mp.settings_of(owner)["blur_nsfw"])
        for name, viewer in VIEWERS.items():
            self.assertTrue(run(mp.can_view_profile(db, viewer, owner)), name)
            self.assertEqual(run(mp.hidden_authors(db, viewer)), set(), name)


class ValidationTests(unittest.TestCase):
    def test_valid_update_maps_to_user_fields(self):
        self.assertEqual(mp.privacy_updates({"profile_visibility": "followers", "incognito": True,
                                             "blur_nsfw": False, "discoverable": False, "show_activity": False}),
                         {"privacy.profile_visibility": "followers", "privacy.incognito": True,
                          "privacy.blur_nsfw": False, "privacy.discoverable": False, "show_activity": False})
        self.assertEqual(mp.privacy_updates(None), {})

    def test_invalid_updates_are_rejected(self):
        for bad in ({"profile_visibility": "everyone"}, {"profile_visibility": 1}, {"incognito": "yes"},
                    {"discoverable": 0}, {"role": "admin"}, {"privacy.profile_visibility": "public"}, ["public"]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                mp.privacy_updates(bad)


def _block(server, start):
    first = server.index(start)
    end = server.find("\n@api_router.", first + len(start))
    return server[first:end]


@unittest.skipUnless((BUILT / "backend/server.py").is_file(), "run python3 cloudflare_build.py --prepare-mongo-only first")
class GeneratedBackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = (BUILT / "backend/server.py").read_text(encoding="utf-8")
        if "__container_alive" not in cls.server:
            raise unittest.SkipTest("the last build was not the MongoDB production package")

    def test_each_route_enforces_its_setting(self):
        checks = {
            '@api_router.get("/users/{username}")': "member_privacy.can_view_profile(db, cu, u)",
            '@api_router.get("/users/{user_id}/connections")': "member_privacy.can_view_profile(",
            '@api_router.get("/users/{username}/reblogs")': "member_privacy.can_view_profile(",
            '@api_router.get("/media")': "member_privacy.hidden_authors(db, cu)",
            '@api_router.get("/feed")': "member_privacy.undiscoverable_authors(db, cu)",
            '@api_router.get("/media/{media_id}")': "member_privacy.can_view_author(db, cu",
            '@api_router.get("/presence")': "member_privacy.activity_visible(viewer, x)",
            '@api_router.get("/members")': "member_privacy.undiscoverable_authors(db, cu)",
            '@api_router.get("/users/suggested")': "member_privacy.discovery_excluded(db, cu)",
            '@api_router.get("/search/users")': "member_privacy.undiscoverable_authors(db, user)",
            '@api_router.get("/media/{media_id}/related")': "member_privacy.discovery_excluded(db, cu)",
            '@api_router.get("/recommendations")': "member_privacy.discovery_excluded(db, cu)",
            '@api_router.post("/ksi/search")': "member_privacy.discovery_excluded(db, cu)",
            '@api_router.post("/ai/search")': "member_privacy.discovery_excluded(db, cu)",
            '@api_router.get("/foryou")': "member_privacy.discovery_excluded(db, user)",
            '@api_router.put("/auth/profile")': "member_privacy.privacy_updates(req.privacy)",
        }
        for route, needle in checks.items():
            self.assertIn(needle, _block(self.server, route), route)
        self.assertIn('m.get("author_id") in hidden', self.server)
        self.assertIn('"privacy": member_privacy.settings_of(u)', self.server)
        self.assertIn('p.pop("privacy", None)', _block(self.server, '@api_router.get("/users/{username}")'))

    def test_personalized_responses_are_never_shared_cached(self):
        worker = (BUILT / "worker.mjs").read_text(encoding="utf-8")
        self.assertIn("'Cache-Control':'private, no-store'", worker)
        self.assertFalse((BUILT / "public-cache.mjs").exists())
        warm = (BUILT / "warm-worker.mjs").read_text(encoding="utf-8")
        self.assertNotIn("caches.default", warm)
        self.assertIsNone(re.search(r"public, max-age", _block(self.server, '@api_router.get("/feed")')))
        app = (BUILT / "frontend/src/App.js").read_text(encoding="utf-8")
        self.assertIn('path="/settings"', app)
        self.assertIn("<PrivacyBlur />", app)


if __name__ == "__main__":
    unittest.main()
