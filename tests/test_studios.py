"""Studios directory and studio pages: aggregation, slug lookup, privacy and built routes."""
import asyncio
import pathlib
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone

from bson import ObjectId

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cloudflare import studio_collections as sc, studio_directory as sd  # noqa: E402

try:
    import mongomock
except ImportError:  # pragma: no cover
    mongomock = None

BUILT = ROOT / ".cloud-native" / "backend" / "server.py"
APP = ROOT / ".cloud-native" / "frontend" / "src" / "App.js"
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def doc(studio=None, n=0, **kw):
    d = {"_id": ObjectId(), "title": "t", "author_id": "a1", "media_type": "image", "thumb_path": "x.jpg",
         "created_at": (T0 + timedelta(hours=n)).isoformat(), "likes_count": n}
    if studio is not None:
        d["studio_watermark"] = studio
    d.update(kw)
    return d


def seed(coll):
    rows = [doc("FratX", 1), doc("Frat X", 2), doc("fratx", 3), doc("Frat X", 4),
            doc("Bound Studio", 5), doc("Bound Studio", 6, author_id="blocked"),
            doc("FratX", 7, is_private=True), doc("FratX", 8, hidden=True), doc("FratX", 9, is_deleted=True),
            doc("Secret Co", 10, is_private=True), doc("Gone Co", 11, is_deleted=True), doc("Hid Co", 12, hidden=True),
            doc(None, 13), doc("", 14), doc(None, 15, studio_watermark=None), doc("  ", 16), doc("!!!", 17)]
    coll.insert_many(rows)
    return rows


class HelperTests(unittest.TestCase):
    def test_slug_normalizes_case_space_and_punctuation(self):
        self.assertEqual(sd.studio_key("Frat X"), "fratx")
        self.assertEqual(sd.studio_key("  FRAT-x! "), "fratx")
        self.assertEqual(sd.studio_key(None), "")
        self.assertEqual(sd.studio_key(5), "")

    def test_domain_decoration_is_stripped(self):
        for raw, want in [("StraightUpGuys.com", "StraightUpGuys"), ("www.ruscapturedboys.com", "ruscapturedboys"),
                          ("https://www.Boyztube.net/", "Boyztube"), ("Studio.TV", "Studio"), ("Studio.xxx", "Studio"),
                          ("STRAIGHTMENTROUBLE.COM", "STRAIGHTMENTROUBLE"), ("BoundGuys . com", "BoundGuys"),
                          ("Straight Men In Trouble", "Straight Men In Trouble"), (".com", ".com")]:
            self.assertEqual(sd.clean_studio_name(raw), want, raw)
        for raw in ("StraightUpGuys.com", "StraightUpGuys", "straightupguys-com", "straightupguyscom", "WWW.StraightUpGuys.com"):
            self.assertEqual(sd.studio_key(raw), "straightupguys", raw)
        self.assertEqual(sd.studio_key("www.ruscapturedboys.com"), "ruscapturedboys")
        self.assertEqual(sd.studio_key("KE"), "ke")

    def test_straightupguys_spellings_merge_into_one_studio(self):
        rows = [{"_id": "StraightUpGuys.com", "n": 2642, "latest": "2026-02", "cover": 1},
                {"_id": "StraightUpGuys", "n": 25, "latest": "2026-03", "cover": 2}]
        out = sd.merge_groups(rows)
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["slug"], out[0]["name"], out[0]["count"]), ("straightupguys", "StraightUpGuys", 2667))

    def test_merge_names_by_most_used_spelling_and_sums(self):
        rows = [{"_id": "FratX", "n": 1, "latest": "2026-01-01", "cover": 1},
                {"_id": "Frat X", "n": 3, "latest": "2026-03-01", "cover": 2},
                {"_id": None, "n": 4}, {"_id": "", "n": 2}, {"_id": "***", "n": 2}]
        out = sd.merge_groups(rows)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["name"], "Frat X")
        self.assertEqual(out[0]["count"], 4)
        self.assertEqual(out[0]["cover_id"], 2)

    def test_search_and_sorts(self):
        s = [{"slug": "a", "name": "Alpha", "count": 1, "latest": "2026-02"},
             {"slug": "bravo", "name": "Bravo", "count": 5, "latest": "2026-01"}]
        self.assertEqual([x["slug"] for x in sd.search_and_sort(s)], ["bravo", "a"])
        self.assertEqual([x["slug"] for x in sd.search_and_sort(s, sort="name")], ["a", "bravo"])
        self.assertEqual([x["slug"] for x in sd.search_and_sort(s, sort="recent")], ["a", "bravo"])
        self.assertEqual([x["slug"] for x in sd.search_and_sort(s, q="BRA")], ["bravo"])
        self.assertEqual(sd.search_and_sort(s, q="zzz"), [])

    def test_clamp(self):
        self.assertEqual(sd.clamp(9999, -5, 500), (500, 0))
        self.assertEqual(sd.clamp("x", 1, 100), (100, 0))
        self.assertEqual(sd.clamp(0, 3, 100), (1, 3))

    def test_public_match_excludes_private_hidden_deleted(self):
        m = sd.public_match()
        for f in ("is_private", "hidden", "is_deleted"):
            self.assertEqual(m[f], {"$ne": True})


@unittest.skipIf(mongomock is None, "mongomock not installed")
class AggregationTests(unittest.TestCase):
    def setUp(self):
        self.coll = mongomock.MongoClient().db.media
        self.rows = seed(self.coll)

    def studios(self):
        return {s["slug"]: s for s in sd.merge_groups(list(self.coll.aggregate(sd.directory_pipeline(sd.public_match()))))}

    def test_counts_only_public_posts_and_merges_spellings(self):
        s = self.studios()
        self.assertEqual(set(s), {"fratx", "boundstudio"})
        self.assertEqual(s["fratx"]["count"], 4)
        self.assertEqual(s["boundstudio"]["count"], 2)

    def test_private_hidden_deleted_never_cover_or_count(self):
        s = self.studios()
        private_ids = {r["_id"] for r in self.rows if r.get("is_private") or r.get("hidden") or r.get("is_deleted")}
        for st in s.values():
            self.assertNotIn(st["cover_id"], private_ids)
        self.assertEqual(s["fratx"]["cover_id"], self.rows[3]["_id"])  # newest public FratX post

    def test_legacy_records_without_studio_are_omitted(self):
        names = [r["_id"] for r in self.coll.aggregate(sd.directory_pipeline(sd.public_match()))]
        self.assertNotIn(None, names)
        self.assertNotIn("", names)


class _Base:
    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


class FakeHTTPException(Exception):
    def __init__(self, status_code, detail=None):
        super().__init__(detail)
        self.status_code = status_code


class Cursor:
    def __init__(self, cur):
        self.cur = cur

    def sort(self, spec):
        self.cur = self.cur.sort(spec)
        return self

    def skip(self, n):
        self.cur = self.cur.skip(n)
        return self

    def limit(self, n):
        self.cur = self.cur.limit(n)
        return self

    async def to_list(self, length=None):
        return list(self.cur)


class AsyncColl:
    def __init__(self, coll):
        self.coll = coll

    def find(self, q=None, *a, **k):
        return Cursor(self.coll.find(q or {}, *a, **k))

    async def find_one(self, q, *a, session=None, **k):
        return self.coll.find_one(q, *a, **k)

    async def update_one(self, q, u, session=None, **k):
        return self.coll.update_one(q, u, **k)

    def aggregate(self, pipeline, **k):
        return Cursor(iter(list(self.coll.aggregate(pipeline))))

    async def update_many(self, q, u):
        return self.coll.update_many(q, u)

    async def distinct(self, key, q=None):
        return self.coll.distinct(key, q or {})

    async def count_documents(self, q, *a, **k):
        return self.coll.count_documents(q)


class Privacy:
    blocked = set()

    @staticmethod
    async def hidden_authors(db, cu):
        return set(Privacy.blocked)

    @staticmethod
    async def undiscoverable_authors(db, cu):
        return set()

    @staticmethod
    def exclude_authors(query, ids):
        if ids:
            query["author_id"] = {"$nin": sorted(ids)}
        return query


@unittest.skipUnless(mongomock is not None, "mongomock missing")
class BuiltRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not BUILT.exists() or "import studio_directory" not in BUILT.read_text(encoding="utf-8"):
            subprocess.run([sys.executable, "cloudflare_build.py", "--prepare-mongo-only"], cwd=ROOT, check=True,
                           stdout=subprocess.DEVNULL)
        src = BUILT.read_text(encoding="utf-8")
        routes = src[src.index("# studios routes begin"):src.index("# studios routes end")]
        from typing import Optional
        cls.ns = {"Optional": Optional, "Request": object, "HTTPException": FakeHTTPException,
                  "studio_directory": sd, "studio_collections": sc, "member_privacy": Privacy,
                  "ObjectId": ObjectId, "StarletteResponse": object, "media_url": lambda path: "/files/" + path,
                  "app": type("App", (), {"on_event": lambda self, event: (lambda fn: fn)})(),
                  "api_router": type("R", (), {"get": lambda self, path: (lambda fn: fn), "post": lambda self, path: (lambda fn: fn)})(),
                  "BaseModel": _Base, "Depends": lambda f: f, "require_admin": None}

        async def optional_user(request):
            return None

        async def attach(items, cu):
            return [{"id": str(m["_id"]), "studio": m.get("studio_watermark")} for m in items]
        cls.ns.update(optional_user=optional_user, _attach_liked=attach,
                      serialize_media=lambda m: {"id": str(m["_id"]), "thumb_url": m.get("thumb_path"), "url": "u",
                                                 "media_type": m.get("media_type")})
        exec(routes, cls.ns)

    def setUp(self):
        database = mongomock.MongoClient().db
        self.coll = database.media
        self.rows = seed(self.coll)
        self.ns["db"] = type("DB", (), {"media": AsyncColl(self.coll),
                                        "studio_collections": AsyncColl(database.studio_collections)})()
        Privacy.blocked = set()

    def call(self, name, *a, **k):
        return asyncio.run(self.ns[name](*a, **k))

    def test_routes_are_registered_in_built_server_and_app(self):
        src = BUILT.read_text(encoding="utf-8")
        self.assertIn('@api_router.get("/studios")', src)
        self.assertIn('@api_router.get("/studios/{slug}")', src)
        app = APP.read_text(encoding="utf-8")
        self.assertIn('path="/studios"', app)
        self.assertIn('path="/studios/:slug"', app)
        for page in sd.PAGES:
            self.assertTrue((ROOT / ".cloud-native" / page).is_file(), page)

    def test_directory_counts_covers_and_privacy(self):
        out = self.call("list_studios", None)
        self.assertEqual(out["total"], 2)
        by = {s["slug"]: s for s in out["studios"]}
        self.assertEqual(by["fratx"]["count"], 4)
        self.assertEqual(by["fratx"]["cover"]["id"], str(self.rows[3]["_id"]))
        flat = repr(out)
        for name in ("Secret Co", "Gone Co", "Hid Co"):
            self.assertNotIn(name, flat)

    def test_directory_respects_hidden_authors(self):
        Privacy.blocked = {"blocked"}
        by = {s["slug"]: s for s in self.call("list_studios", None)["studios"]}
        self.assertEqual(by["boundstudio"]["count"], 1)

    def test_directory_search_sort_and_paging(self):
        self.assertEqual([s["slug"] for s in self.call("list_studios", None, q="bound")["studios"]], ["boundstudio"])
        self.assertEqual([s["slug"] for s in self.call("list_studios", None, sort="name")["studios"]], ["boundstudio", "fratx"])
        page = self.call("list_studios", None, limit=1, skip=1)
        self.assertEqual(page["total"], 2)
        self.assertEqual(len(page["studios"]), 1)

    def test_detail_lookup_by_any_spelling_lists_only_public_posts(self):
        for slug in ("fratx", "FratX", "Frat X", "frat-x"):
            out = self.call("get_studio", slug, None)
            self.assertEqual(out["studio"]["slug"], "fratx")
            self.assertEqual(out["studio"]["count"], 4)
            ids = [i["id"] for i in out["items"]]
            self.assertEqual(ids, [str(self.rows[i]["_id"]) for i in (3, 2, 1, 0)])
            self.assertFalse(out["has_more"])

    def test_domain_suffix_spellings_merge_and_old_slugs_resolve(self):
        self.coll.insert_many([doc("StraightUpGuys.com", 20), doc("StraightUpGuys.com", 21, is_private=True),
                               doc("StraightUpGuys", 22), doc("www.ruscapturedboys.com", 23)])
        by = {s["slug"]: s for s in self.call("list_studios", None)["studios"]}
        self.assertEqual((by["straightupguys"]["name"], by["straightupguys"]["count"]), ("StraightUpGuys", 2))
        self.assertIn("ruscapturedboys", by)
        self.assertNotIn("straightupguyscom", by)
        self.assertFalse(any("." in s["name"] or s["name"].lower().startswith("www") for s in by.values()))
        for slug in ("straightupguys", "straightupguys-com", "straightupguyscom", "StraightUpGuys.com"):
            out = self.call("get_studio", slug, None)
            self.assertEqual(out["studio"]["slug"], "straightupguys", slug)
            self.assertEqual(len(out["items"]), 2)

    def test_detail_paging_and_sort(self):
        out = self.call("get_studio", "fratx", None, limit=2)
        self.assertEqual(len(out["items"]), 2)
        self.assertTrue(out["has_more"])
        out = self.call("get_studio", "fratx", None, sort="oldest", limit=2, skip=2)
        self.assertEqual([i["id"] for i in out["items"]], [str(self.rows[i]["_id"]) for i in (2, 3)])
        self.assertFalse(out["has_more"])

    def test_persistent_collection_actions_refresh_overview_immediately(self):
        item = doc("FratX", 30, original_filename="Field Trip.mp4", media_type="video")
        self.coll.insert_one(item)

        def action(revision, **payload):
            class Request:
                async def json(self):
                    return {"revision": revision, **payload}
            return self.call("edit_studio_collections", "fratx", Request(), {"role": "admin"})

        created = action(0, action="create", name="Field Trip", media=[str(item["_id"])])
        first = self.call("get_studio", "fratx", None, browse=True)["collections"]
        self.assertEqual(first[0]["name"], "Field Trip")
        action(1, action="edit", id=created["id"], name="Outdoor Trip", description="Archive notes",
               cover=str(item["_id"]))
        current = self.call("get_studio_collection", "fratx", created["id"], None)
        self.assertEqual((current["collection"]["name"], current["collection"]["description"]),
                         ("Outdoor Trip", "Archive notes"))
        with self.assertRaises(FakeHTTPException) as stale:
            action(1, action="delete", id=created["id"])
        self.assertEqual(stale.exception.status_code, 409)
        action(2, action="delete", id=created["id"])
        self.assertTrue(self.coll.find_one({"_id": item["_id"]}))
        self.assertEqual(self.call("get_studio", "fratx", None, browse=True)["collections"], [])

    def test_collection_mutation_requires_admin(self):
        import ast
        source = BUILT.read_text()
        tree = ast.parse(source)
        edit = next(node for node in tree.body if getattr(node, "name", None) == "edit_studio_collections")
        self.assertIn("Depends(require_admin)", ast.unparse(edit.args))
        require = next(node for node in tree.body if getattr(node, "name", None) == "require_admin")
        async def get_current_user(request):
            return {"role": request}
        ns = {"Request": object, "get_current_user": get_current_user, "HTTPException": FakeHTTPException}
        exec(compile(ast.Module(body=[require], type_ignores=[]), "<generated role check>", "exec"), ns)
        for role in ("member", "moderator"):
            with self.assertRaises(FakeHTTPException) as denied:
                asyncio.run(ns["require_admin"](role))
            self.assertEqual(denied.exception.status_code, 403)
        self.assertEqual(asyncio.run(ns["require_admin"]("admin")), {"role": "admin"})

    def test_studio_collections_keep_media_separate_and_in_part_order(self):
        video10 = doc("FratX", 30, title="Arrival", original_filename="Camp_Tour_pt10.mp4", media_type="video")
        video2 = doc("Frat X", 31, title="First room", original_filename="Camp_Tour_pt2.mp4", media_type="video")
        photo = doc("FratX", 32, title="Pictures", original_filename="Camp_Tour_001.jpg", tags=["outdoors"])
        private = doc("FratX", 33, title="Camp Tour (Part 1)", media_type="video", is_private=True)
        other_studio = doc("Bound Studio", 34, title="Camp Tour (Part 3)", media_type="video")
        self.coll.insert_many([video10, video2, photo, private, other_studio])

        listing = self.call("get_studio", "fratx", None, browse=True)
        group, = listing["collections"]
        self.assertEqual((group["name"], group["photos"], group["videos"]), ("Camp Tour", 1, 2))
        for skip, expected in enumerate((video2, video10)):
            page = self.call("get_studio", "fratx", None, collection=group["id"], limit=1, skip=skip)
            self.assertEqual([item["id"] for item in page["items"]], [str(expected["_id"])])
            self.assertEqual(page["media_type"], "video")
        photos = self.call("get_studio", "fratx", None, collection=group["id"], media_type="photo")
        self.assertEqual([item["id"] for item in photos["items"]], [str(photo["_id"])])
        search = self.call("get_studio", "fratx", None, q="Outdoors")
        self.assertEqual([item["id"] for item in search["items"]], [str(photo["_id"])])

    def test_media_type_filter_photos_videos_all(self):
        self.coll.insert_many([doc("FratX", 30, media_type="video"), doc("Frat X", 31, media_type="video"),
                               doc("FratX", 32, media_type="video", is_private=True)])
        every = self.call("get_studio", "fratx", None)
        self.assertEqual((every["media_type"], every["filtered_total"], every["total"]), ("all", 6, 6))
        photos = self.call("get_studio", "fratx", None, media_type="photo")
        self.assertEqual((photos["media_type"], photos["filtered_total"], photos["total"]), ("image", 4, 6))
        self.assertEqual(len(photos["items"]), 4)
        videos = self.call("get_studio", "fratx", None, media_type="video")
        self.assertEqual((videos["media_type"], videos["filtered_total"]), ("video", 2))
        self.assertEqual(len(videos["items"]), 2)
        self.assertEqual(self.call("get_studio", "fratx", None, type="videos")["filtered_total"], 2)
        self.assertTrue(self.call("get_studio", "fratx", None, media_type="video", limit=1)["has_more"])
        self.assertFalse(self.call("get_studio", "fratx", None, media_type="video", limit=1, skip=1)["has_more"])
        self.assertFalse(videos["has_more"])

    def test_private_only_and_unknown_studios_are_404(self):
        for slug in ("secretco", "goneco", "hidco", "nope", "!!!", ""):
            with self.assertRaises(FakeHTTPException) as e:
                self.call("get_studio", slug, None)
            self.assertEqual(e.exception.status_code, 404)

    def test_hidden_author_posts_drop_out_of_detail(self):
        Privacy.blocked = {"blocked"}
        out = self.call("get_studio", "boundstudio", None)
        self.assertEqual(out["studio"]["count"], 1)
        self.assertEqual(len(out["items"]), 1)


    # ---- typo merging and admin rename/merge (Dec 13 2026) ----
    def seed_typos(self):
        self.coll.insert_many([doc("StraightUpGuys.com", 100 + i) for i in range(6)] + [doc("StraightUpGuys", 110 + i) for i in range(4)]
                              + [doc("StaightUpGuys", 120), doc("StarightUpGuys", 121), doc("StraightUpGuy", 122)]
                              + [doc("ropetopsofbay", 130 + i) for i in range(3)] + [doc("ropetopsfbay", 140)]
                              + [doc("StraightMenInTrouble", 150), doc("StraightMenInTrouble", 151), doc("BoundGuys", 152), doc("Frat Y", 153)])

    def test_ocr_typos_merge_into_the_larger_studio_and_distinct_studios_stay_apart(self):
        self.seed_typos()
        by = {s["slug"]: s for s in self.call("list_studios", None)["studios"]}
        self.assertEqual((by["straightupguys"]["name"], by["straightupguys"]["count"]), ("StraightUpGuys", 13))
        self.assertEqual(by["ropetopsofbay"]["count"], 4)
        for gone in ("staightupguys", "starightupguys", "straightupguy", "ropetopsfbay"):
            self.assertNotIn(gone, by)
        for kept in ("straightmenintrouble", "boundguys", "boundstudio", "fratx"):
            self.assertIn(kept, by)
        self.assertEqual(by["straightmenintrouble"]["count"], 2)
        self.assertEqual(by["fratx"]["count"], 4)  # "Frat Y" is too short to merge into it
        for slug in ("staightupguys", "StarightUpGuys", "straightupguy"):
            out = self.call("get_studio", slug, None, limit=100)
            self.assertEqual((out["studio"]["slug"], len(out["items"])), ("straightupguys", 13), slug)

    def test_typo_rule_limits(self):
        self.assertTrue(sd.typo_close("straightupguys", "staightupguys"))
        self.assertTrue(sd.typo_close("straightupguys", "straightupguy"))
        self.assertTrue(sd.typo_close("ropetopsofbay", "ropetopsfbay"))
        self.assertTrue(sd.typo_close("abcdefgh", "abcdefhg"))        # transposition
        self.assertFalse(sd.typo_close("abcdef", "abcxyf"))           # 6-7 chars allow one edit only
        self.assertFalse(sd.typo_close("fratx", "fratz"))             # under 6 never merges
        self.assertFalse(sd.typo_close("studio1guys", "studio2guys"))  # different numbers
        self.assertFalse(sd.typo_close("straightupguys", "straightmenintrouble"))
        rows = [{"_id": "Alpha Boys", "n": 3}, {"_id": "Alpha Boyz", "n": 3}]
        self.assertEqual(len(sd.merge_groups(rows)), 2)  # equal counts: no strictly larger target

    def merge(self, source, target, include_locked=False):
        req = _Base(source_studio=source, target_studio=target, include_locked=include_locked)
        return self.call("merge_studios", req, {"role": "admin"})

    def test_admin_merge_renames_every_variant_and_respects_locks(self):
        self.coll.update_one({"_id": self.rows[0]["_id"]}, {"$set": {"studio_locked": True}})
        out = self.merge("Frat X", "Frat Brothers.com")
        self.assertEqual((out["modified"], out["skipped_locked"], out["target"]["slug"]), (6, 1, "fratbrothers"))
        self.assertEqual(self.coll.find_one({"_id": self.rows[0]["_id"]})["studio_watermark"], "FratX")
        moved = list(self.coll.find({"studio_watermark": "Frat Brothers"}))
        self.assertEqual(len(moved), 6)
        self.assertTrue(all(m["studio_locked"] is True and m["studio_key"] == "fratbrothers" for m in moved))
        out = self.merge("fratx", "Frat Brothers", include_locked=True)
        self.assertEqual((out["modified"], out["skipped_locked"]), (1, 0))
        self.assertEqual(self.coll.count_documents({"studio_watermark": "Frat Brothers"}), 7)
        self.assertEqual(self.coll.find_one({"studio_watermark": "Bound Studio"})["studio_watermark"], "Bound Studio")

    def test_admin_merge_resolves_typo_sources_and_validates(self):
        self.seed_typos()
        out = self.merge("StaightUpGuys", "StraightUpGuys")
        self.assertEqual(out["source"], "straightupguys")
        self.assertEqual(self.coll.count_documents({"studio_watermark": "StraightUpGuys"}), 13)
        for source, target, code in (("", "X Studio", 400), ("Frat X", "  ", 400), ("Frat X", "...", 400), ("No Such Studio", "X Studio", 404)):
            with self.assertRaises(FakeHTTPException) as e:
                self.merge(source, target)
            self.assertEqual(e.exception.status_code, code, (source, target))

    def test_merge_route_is_admin_only(self):
        src = BUILT.read_text(encoding="utf-8")
        self.assertIn('@api_router.post("/admin/studios/merge")', src)
        self.assertIn("admin: dict = Depends(require_admin)", src[src.index('"/admin/studios/merge"'):])
        guard = src[src.index("async def require_admin"):src.index("async def require_staff")]

        async def current_user(request):
            if request is None:
                raise FakeHTTPException(401, "Not authenticated")
            return request
        ns = {"Request": object, "HTTPException": FakeHTTPException, "get_current_user": current_user}
        exec(guard, ns)
        for who, code in ((None, 401), ({"role": "member"}, 403), ({"role": "moderator"}, 403)):
            with self.assertRaises(FakeHTTPException) as e:
                asyncio.run(ns["require_admin"](who))
            self.assertEqual(e.exception.status_code, code)
        self.assertEqual(asyncio.run(ns["require_admin"]({"role": "admin"}))["role"], "admin")


if __name__ == "__main__":
    unittest.main()
