"""Local before/after latency for the home feed inputs (KV-023).

Seeds a throwaway local MongoDB with synthetic public posts (no member data),
then times what /api/feed loads per request: the legacy path (1500 full
documents plus likes and watch history) against the fast path (projected
pool, cached briefly, projected signals, full documents only for the page).

    python3 scripts/feed_bench.py                 # downloads a local mongod via pymongo_inmemory
    FEED_BENCH_MONGO_URL=mongodb://127.0.0.1:27017 python3 scripts/feed_bench.py

Never point FEED_BENCH_MONGO_URL at production: the script drops its own
database (feed_bench) before seeding.
"""
import asyncio
import os
import random
import statistics
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bson import BSON, ObjectId

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cloudflare import fast_feed as ff  # noqa: E402

N_MEDIA = int(os.environ.get("FEED_BENCH_MEDIA", "12000"))
RUNS = int(os.environ.get("FEED_BENCH_RUNS", "40"))
BASE = {"is_deleted": {"$ne": True}, "hidden": {"$ne": True}, "is_private": {"$ne": True}}


def seed(sync):
    rnd = random.Random(1)
    now = datetime.now(timezone.utc)
    tags = ["leather", "rubber", "boots", "socks", "gear", "jock", "suit", "uniform", "pup", "latex", "hood", "harness"]
    docs = []
    for i in range(N_MEDIA):
        docs.append({
            "_id": ObjectId(), "title": "Synthetic post %d" % i,
            "description": " ".join(rnd.choice(tags) for _ in range(120)),
            "ai_caption": " ".join(rnd.choice(tags) for _ in range(40)),
            "ai_description": " ".join(rnd.choice(tags) for _ in range(150)),
            "ai_visible": [rnd.choice(tags) for _ in range(20)],
            "tags": rnd.sample(tags, 6), "category": rnd.choice(["Leather", "Rubber", "Boots", "Gear"]),
            "created_at": (now - timedelta(minutes=7 * i)).isoformat(),
            "views": rnd.randint(0, 3000), "likes_count": rnd.randint(0, 80), "comments_count": rnd.randint(0, 12),
            "featured": i % 50 == 0, "author_id": "author%d" % rnd.randint(0, 60),
            "media_type": rnd.choice(["image", "video"]), "storage_path": "kinkvault/x/%d.jpg" % i,
            "thumb_path": "kinkvault/t/%d.webp" % i, "sr": {"status": "done", "path": "kinkvault/sr/%d.jpg" % i},
            "dup": {"v": 1, "phash": "%016x" % rnd.getrandbits(64)},
            "is_deleted": i % 40 == 0, "hidden": False, "is_private": i % 25 == 0,
        })
    sync.media.insert_many(docs)
    ids = [str(d["_id"]) for d in docs]
    sync.likes.insert_many([{"user_id": "bench-user", "media_id": rnd.choice(ids)} for _ in range(300)])
    sync.watch_events.insert_many([{"viewer_id": "bench-user", "media_id": rnd.choice(ids),
                                    "dwell_ms": rnd.choice([500, 2000, 6000]), "tags": rnd.sample(tags, 3),
                                    "category": "Leather", "updated_at": (now - timedelta(seconds=i)).isoformat()}
                                   for i in range(400)])
    # Background noise from other members, so per-user lookups need an index.
    sync.likes.insert_many([{"user_id": "m%d" % rnd.randint(0, 900), "media_id": rnd.choice(ids)} for _ in range(60000)])
    sync.watch_events.insert_many([{"viewer_id": "m%d" % rnd.randint(0, 900), "media_id": rnd.choice(ids),
                                    "dwell_ms": 3000, "updated_at": now.isoformat()} for _ in range(80000)])


async def legacy(db, cu):
    pool = await db.media.find(BASE).sort([("created_at", -1)]).limit(1500).to_list(1500)
    signals = await ff.legacy_signals(db, cu)
    return pool, signals, sum(len(BSON.encode(m)) for m in pool)


async def fast(db, cu, cold):
    if cold:
        ff.reset()
    pool = await ff.candidate_pool(db, BASE, 1500)
    signals = await ff.user_signals(db, cu)
    page = await ff.hydrate(db, pool[:8], BASE)
    return pool, signals, sum(len(BSON.encode(m)) for m in pool) + sum(len(BSON.encode(m)) for m in page)


async def timed(fn):
    samples, size = [], 0
    for _ in range(RUNS):
        t = time.perf_counter()
        _, _, size = await fn()
        samples.append((time.perf_counter() - t) * 1000)
    samples.sort()
    return statistics.median(samples), samples[int(len(samples) * 0.95) - 1], size


async def main(url):
    from motor.motor_asyncio import AsyncIOMotorClient
    from pymongo import MongoClient
    sync = MongoClient(url)
    sync.drop_database("feed_bench")
    sdb = sync.feed_bench
    seed(sdb)
    db = AsyncIOMotorClient(url).feed_bench
    rows = []
    for who, cu in (("signed out", None), ("signed in", {"_id": "bench-user"})):
        rows.append(("legacy, no indexes", who) + await timed(lambda: legacy(db, cu)))
    ff.ensure_indexes(sdb)
    for who, cu in (("signed out", None), ("signed in", {"_id": "bench-user"})):
        rows.append(("legacy, indexes", who) + await timed(lambda: legacy(db, cu)))
        rows.append(("fast, cold cache", who) + await timed(lambda: fast(db, cu, True)))
        rows.append(("fast, warm cache", who) + await timed(lambda: fast(db, cu, False)))
    print("%-20s %-11s %8s %8s %10s" % ("path", "viewer", "p50 ms", "p95 ms", "pool KB"))
    for name, who, p50, p95, size in rows:
        print("%-20s %-11s %8.1f %8.1f %10.0f" % (name, who, p50, p95, size / 1024))
    sync.drop_database("feed_bench")


if __name__ == "__main__":
    url = os.environ.get("FEED_BENCH_MONGO_URL")
    if url:
        asyncio.run(main(url))
    else:
        import pymongo_inmemory
        with pymongo_inmemory.MongoClient() as local:
            asyncio.run(main(local._mongod.connection_string))
