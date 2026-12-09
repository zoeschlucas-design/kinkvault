"""KV-023 fast Atlas feed: parity with the legacy candidate pool, signals and scores."""
import asyncio
import math
import os
import pathlib
import random
import re
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from bson import ObjectId

from cloudflare import fast_feed as ff
from cloudflare import fast_feed_runtime as rt

try:
    import mongomock
except ImportError:  # pragma: no cover
    mongomock = None

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUILT = ROOT / ".cloud-native" / "backend" / "server.py"
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
BASE_QUERY = {"is_deleted": {"$ne": True}, "hidden": {"$ne": True}, "is_private": {"$ne": True}}


class _Cursor:
    def __init__(self, cur):
        self.cur = cur

    def sort(self, *a, **k):
        self.cur = self.cur.sort(*a, **k)
        return self

    def limit(self, n):
        self.cur = self.cur.limit(n)
        return self

    async def to_list(self, n):
        out = list(self.cur)
        return out if n is None else out[:n]


class _Coll:
    def __init__(self, coll):
        self.coll = coll
        self.finds = []

    def find(self, *a, **k):
        self.finds.append(a)
        return _Cursor(self.coll.find(*a, **k))


class _DB:
    def __init__(self, raw):
        self.raw = raw
        self._c = {}

    def __getattr__(self, name):
        if name not in self._c:
            self._c[name] = _Coll(self.raw[name])
        return self._c[name]


def _seed(raw, n=2200, seed=7):
    rnd = random.Random(seed)
    tags = ["leather", "rubber", "boots", "socks", "gear", "jock", "suit", "uniform", "pup", "latex"]
    cats = ["Leather", "Rubber", "Boots", "Uniforms & Roleplay", "Sports Kits & Jerseys"]
    media = []
    for i in range(n):
        media.append({
            "_id": ObjectId(), "title": "post %d" % i, "description": "x" * rnd.randint(50, 400),
            "ai_caption": "caption", "created_at": (NOW - timedelta(minutes=17 * i)).isoformat(),
            "views": rnd.randint(0, 900), "likes_count": rnd.randint(0, 60), "comments_count": rnd.randint(0, 9),
            "tags": rnd.sample(tags, rnd.randint(0, 4)) + (["Leather"] if i % 13 == 0 else []),
            "category": rnd.choice(cats + [None]), "featured": i % 17 == 0,
            "author_id": "a%d" % rnd.randint(0, 40), "media_type": rnd.choice(["image", "video"]),
            "is_deleted": i % 29 == 0, "hidden": i % 31 == 0, "is_private": i % 37 == 0,
        })
    raw.media.insert_many(media)
    ids = [str(m["_id"]) for m in media]
    raw.likes.insert_many([{"user_id": "u1", "media_id": rnd.choice(ids)} for _ in range(340)]
                          + [{"user_id": "u1", "media_id": "not-an-id"}, {"user_id": "u2", "media_id": ids[0]}])
    raw.watch_events.insert_many([{
        "viewer_id": "u1", "media_id": rnd.choice(ids), "dwell_ms": rnd.choice([0, 500, 1200, 2000, 4000, 9000]),
        "tags": rnd.sample(tags, 2), "category": rnd.choice(cats), "updated_at": (NOW - timedelta(seconds=i)).isoformat(),
    } for i in range(460)])
    return media


def _scorer():
    """The scoring loop from the built server, unchanged, as a function of (pool, signals, now)."""
    src = BUILT.read_text(encoding="utf-8")
    rank = src[src.index("async def _feed_rank("):]
    body = rank[rank.index("    now = datetime.now(timezone.utc)\n"):rank.index("    # Weighted random sampling")]
    body = body.replace("    now = datetime.now(timezone.utc)\n", "")
    code = "def score(pool, tag_weights, cat_weights, watched, now):\n" + body + "    return scored\n"
    env = {"math": math, "datetime": datetime, "timezone": timezone}
    exec(code, env)
    return env["score"]


def run(coro):
    return asyncio.run(coro)


@unittest.skipIf(mongomock is None, "mongomock not installed")
class ParityTests(unittest.TestCase):
    def setUp(self):
        ff.reset()
        self.raw = mongomock.MongoClient().db
        self.media = _seed(self.raw)
        self.db = _DB(self.raw)

    def legacy_pool(self, query, cap=1500):
        return run(self.db.media.find(query).sort([("created_at", -1)]).limit(cap).to_list(cap))

    def _queries(self):
        visible = [m for m in self.media if not (m["is_deleted"] or m["hidden"] or m["is_private"])]
        out = []
        for extra in ({}, {"media_type": "video"}, {"tags": "boots"}, {"author_id": {"$nin": ["a1", "a2"]}},
                      {"author_id": {"$in": ["a3", "a4", "a5"]}}):
            for n_ex in (0, 40, 299, 450):
                q = dict(BASE_QUERY, **extra)
                if n_ex:
                    q["_id"] = {"$nin": [m["_id"] for m in visible[:n_ex]]}
                out.append(q)
        return out

    def test_candidate_pool_matches_legacy_ids_order_and_fields(self):
        for q in self._queries():
            for cap in (1500, 50):
                old = self.legacy_pool(q, cap)
                new = run(ff.candidate_pool(self.db, q, cap))
                self.assertEqual([m["_id"] for m in old], [m["_id"] for m in new], q)
                for o, n in zip(old, new):
                    for field in ff.POOL_FIELDS:
                        self.assertEqual(o.get(field), n.get(field))
                    self.assertNotIn("description", n)

    def test_cached_pool_is_reused_and_still_exact(self):
        q = dict(BASE_QUERY)
        run(ff.candidate_pool(self.db, q, 1500))
        before = len(self.db.media.finds)
        q2 = dict(q, _id={"$nin": [self.media[1]["_id"], self.media[2]["_id"]]})
        new = run(ff.candidate_pool(self.db, q2, 1500))
        self.assertEqual(len(self.db.media.finds), before)
        self.assertEqual([m["_id"] for m in new], [m["_id"] for m in self.legacy_pool(q2)])

    def test_signals_match_legacy(self):
        for cu in (None, {"_id": "u1"}, {"_id": "u2"}, {"_id": "nobody"}):
            self.assertEqual(run(ff.legacy_signals(self.db, cu)), run(ff.user_signals(self.db, cu)))

    def test_signal_cache_and_forget(self):
        cu = {"_id": "u1"}
        first = run(ff.user_signals(self.db, cu))
        self.raw.likes.insert_one({"user_id": "u1", "media_id": str(self.media[5]["_id"])})
        self.assertEqual(run(ff.user_signals(self.db, cu)), first)
        ff.forget("u1")
        self.assertEqual(run(ff.user_signals(self.db, cu)), run(ff.legacy_signals(self.db, cu)))

    def test_signals_are_per_viewer(self):
        a = run(ff.user_signals(self.db, {"_id": "u1"}))
        b = run(ff.user_signals(self.db, {"_id": "u2"}))
        self.assertNotEqual(a, b)

    @unittest.skipUnless(BUILT.is_file(), "run python3 cloudflare_build.py first")
    def test_scores_match_legacy(self):
        score = _scorer()
        for q in self._queries()[:8]:
            for cu in (None, {"_id": "u1"}):
                old = score(self.legacy_pool(q), *run(ff.legacy_signals(self.db, cu)), NOW)
                new = score(run(ff.candidate_pool(self.db, q, 1500)), *run(ff.user_signals(self.db, cu)), NOW)
                self.assertEqual([(s, m["_id"]) for s, m in old], [(s, m["_id"]) for s, m in new])

    def test_hydrate_keeps_order_and_rechecks_visibility(self):
        q = dict(BASE_QUERY)
        pool = run(ff.candidate_pool(self.db, q, 30))
        page = pool[:8][::-1]
        self.raw.media.update_one({"_id": page[2]["_id"]}, {"$set": {"hidden": True}})
        docs = run(ff.hydrate(self.db, page, dict(q, _id={"$nin": [ObjectId()]})))
        self.assertEqual([d["_id"] for d in docs], [m["_id"] for i, m in enumerate(page) if i != 2])
        self.assertIn("description", docs[0])

    def test_flag(self):
        with mock.patch.dict(os.environ, {"KV_FAST_FEED": "0"}):
            self.assertFalse(ff.enabled())
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertTrue(ff.enabled())

    def test_indexes_are_additive_and_skip_existing_keys(self):
        self.raw.likes.create_index([("user_id", 1)], name="existing_user")
        ff.ensure_indexes(self.raw)
        names = set(self.raw.media.index_information())
        self.assertIn("kvff_media_created", names)
        self.assertNotIn("kvff_likes_user", set(self.raw.likes.index_information()))
        ff.ensure_indexes(self.raw)  # idempotent


@unittest.skipUnless(BUILT.is_file(), "run python3 cloudflare_build.py first")
class BuildTests(unittest.TestCase):
    def test_built_server_uses_flagged_fast_path(self):
        src = BUILT.read_text(encoding="utf-8")
        rank = src[src.index("async def _feed_rank("):src.index('@api_router.get("/feed")')]
        for needle in ("fast_feed.candidate_pool", "fast_feed.user_signals", "fast_feed.legacy_signals",
                       "_candidate_pool(query, cap=1500)", "fast_feed.hydrate", "T = 3.0", "_diversify(head, limit)",
                       "2.2 * rec + 1.6 * taste + 1.0 * trending + featured - seen_penalty",
                       "max(-4.0, min(taste, 12.0))", "6.0 if dwell_seen < 1500 else 2.5"):
            self.assertIn(needle, rank)
        self.assertIn('@app.on_event("startup")\nasync def fast_feed_indexes', src)
        self.assertNotIn("app.add_event_handler(", src)

    def test_projection_covers_every_field_the_scorer_reads(self):
        src = BUILT.read_text(encoding="utf-8")
        rank = src[src.index("async def _feed_rank("):src.index('@api_router.get("/feed")')]
        scoring = rank[rank.index("    for m in pool:"):]
        read = set(re.findall(r'm\.get\("([a-z_]+)"', scoring))
        diversify = src[src.index("def _diversify("):src.index("async def _feed_rank(")]
        read |= set(re.findall(r'\.get\("([a-z_]+)"\)', diversify))
        self.assertTrue(read <= set(ff.POOL_FIELDS), read - set(ff.POOL_FIELDS))

    def test_worker_passes_flags(self):
        worker = (BUILT.parent.parent / "worker.mjs").read_text(encoding="utf-8")
        self.assertIn("KV_FAST_FEED:env.KV_FAST_FEED||'1'", worker)

    def test_patch_refuses_changed_signal_block(self):
        with self.assertRaises(Exception):
            rt.patch_server("import member_privacy\nasync def _feed_rank(cu):\n    pass\n")


if __name__ == "__main__":
    unittest.main()
