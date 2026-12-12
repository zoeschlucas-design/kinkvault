"""Fast home feed on MongoDB Atlas (KV-023, the "SQL feed switch").

Production reads MongoDB Atlas only. The old feed loaded 1500 full media
documents plus the viewer's likes and watch history on every request. This
module keeps the ranking in server._feed_rank identical and only makes its
inputs cheap:

- the candidate pool is the same query, sort and cap, but projects only the
  fields the scorer reads, and the public pool is kept for a few seconds in
  this process's memory (keyed by the full visibility query, so viewers with
  different visibility never share an entry);
- the viewer's likes and watch signals are loaded with projections and kept
  for a few seconds in this process's memory, keyed by the viewer id;
- only the final ranked page (8 to 20 posts) is loaded in full, and that load
  re-applies the visibility query, so a post hidden or deleted since the pool
  was cached never reaches the response.

Nothing here writes to a shared cache, logs member data or deletes anything.
Set KV_FAST_FEED=0 (Workers Builds variable) to return to the legacy path.
"""
import json
import asyncio
from bson import json_util
import logging
import os
import threading
import time
from collections import OrderedDict

from bson import ObjectId

log = logging.getLogger("fast_feed")

# Every field server._feed_rank and _diversify read from a pool document.
POOL_FIELDS = ("created_at", "views", "likes_count", "comments_count", "tags",
               "category", "featured", "author_id")
POOL_PROJECTION = {field: 1 for field in POOL_FIELDS}
POOL_TTL = 20.0
POOL_ENTRIES = 32
OVERFETCH = 300          # excluded ids the cached pool can absorb exactly
SIGNAL_TTL = 30.0
SIGNAL_ENTRIES = 2000

# Additive indexes. Each is skipped when an index with the same keys exists.
INDEXES = (
    ("media", [("created_at", -1)], "kvff_media_created"),
    ("media", [("media_type", 1), ("created_at", -1)], "kvff_media_type_created"),
    ("media", [("tags", 1), ("created_at", -1)], "kvff_media_tags_created"),
    ("media", [("author_id", 1), ("created_at", -1)], "kvff_media_author_created"),
    ("likes", [("user_id", 1)], "kvff_likes_user"),
    ("watch_events", [("viewer_id", 1), ("updated_at", -1)], "kvff_watch_viewer_updated"),
    ("follows", [("follower_id", 1)], "kvff_follows_follower"),
)


def _flag(name, default="1"):
    return str(os.environ.get(name, default)).strip().lower() not in ("0", "off", "false", "no", "")


def enabled():
    return _flag("KV_FAST_FEED")


class _TTLCache:
    """Small LRU with expiry. Process memory only, never shared between containers."""

    def __init__(self, ttl, entries):
        self.ttl, self.entries = ttl, entries
        self._data = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            hit = self._data.get(key)
            if hit is None:
                return None
            stamp, value = hit
            if time.monotonic() - stamp > self.ttl:
                self._data.pop(key, None)
                return None
            self._data.move_to_end(key)
            return value

    def put(self, key, value):
        with self._lock:
            self._data[key] = (time.monotonic(), value)
            self._data.move_to_end(key)
            while len(self._data) > self.entries:
                self._data.popitem(last=False)

    def pop(self, key):
        with self._lock:
            self._data.pop(key, None)

    def clear(self):
        with self._lock:
            self._data.clear()


_pools = _TTLCache(POOL_TTL, POOL_ENTRIES)
_signals = _TTLCache(SIGNAL_TTL, SIGNAL_ENTRIES)
_pool_locks = [asyncio.Lock() for _ in range(32)]


def forget(user_id):
    """Drop a viewer's cached signals (called after a like or unlike)."""
    _signals.pop(str(user_id))


def reset():
    _pools.clear()
    _signals.clear()


def _split_exclusion(query):
    """Return (query without the _id exclusion, excluded ObjectIds) or None when _id is anything else."""
    base = dict(query)
    current = base.pop("_id", None)
    if current is None:
        return base, set()
    if isinstance(current, dict) and set(current) == {"$nin"}:
        return base, set(current["$nin"])
    return None


def _key(query):
    return json_util.dumps(query, sort_keys=True, json_options=json_util.CANONICAL_JSON_OPTIONS)


async def candidate_pool(db, query, cap):
    """Same documents as server._candidate_pool(query, cap) with only POOL_FIELDS."""
    split = _split_exclusion(query)
    if split is None or len(split[1]) > OVERFETCH:
        cur = db.media.find(query, POOL_PROJECTION).sort([("created_at", -1)]).limit(cap)
        return await cur.to_list(cap)
    base, excluded = split
    key = _key(base) + "|" + str(cap)
    rows = _pools.get(key)
    if rows is None:
        async with _pool_locks[hash(key) % len(_pool_locks)]:
            rows = _pools.get(key)
            if rows is None:
                size = cap + OVERFETCH
                rows = await db.media.find(base, POOL_PROJECTION).sort([("created_at", -1)]).limit(size).to_list(size)
                _pools.put(key, rows)
    if excluded:
        rows = [m for m in rows if m["_id"] not in excluded]
    return [dict(m) for m in rows[:cap]]


def _object_ids(likes):
    out = []
    for like in likes:
        try:
            out.append(ObjectId(like["media_id"]))
        except Exception:
            pass
    return out


def _fold_signals(liked_media, events):
    tag_weights, cat_weights, watched = {}, {}, {}
    for m in liked_media:
        for t in (m.get("tags") or []):
            tag_weights[t.lower()] = tag_weights.get(t.lower(), 0) + 2.0
        c = m.get("category")
        if c:
            cat_weights[c] = cat_weights.get(c, 0) + 3.0
    for ev in events:
        watched[ev["media_id"]] = max(watched.get(ev["media_id"], 0), ev.get("dwell_ms", 0) or 0)
        dwell = ev.get("dwell_ms", 0) or 0
        evt_tags = ev.get("tags") or []
        evt_cat = ev.get("category")
        if dwell >= 4000:
            for t in evt_tags:
                tag_weights[t.lower()] = tag_weights.get(t.lower(), 0) + 1.0
            if evt_cat:
                cat_weights[evt_cat] = cat_weights.get(evt_cat, 0) + 1.5
        elif dwell and dwell < 1500:
            for t in evt_tags:
                tag_weights[t.lower()] = tag_weights.get(t.lower(), 0) - 0.6
    return tag_weights, cat_weights, watched


async def legacy_signals(db, cu):
    """The original per-request loads, unchanged (used when the flag is off)."""
    if not cu:
        return {}, {}, {}
    likes = await db.likes.find({"user_id": str(cu["_id"])}).limit(300).to_list(300)
    lids = _object_ids(likes)
    liked_media = await db.media.find({"_id": {"$in": lids}}).to_list(300) if lids else []
    events = await db.watch_events.find({"viewer_id": str(cu["_id"])}).sort("updated_at", -1).limit(400).to_list(400)
    return _fold_signals(liked_media, events)


async def user_signals(db, cu):
    """Same taste and watch signals as legacy_signals, projected and cached for SIGNAL_TTL seconds."""
    if not cu:
        return {}, {}, {}
    uid = str(cu["_id"])
    hit = _signals.get(uid)
    if hit is not None:
        return hit
    likes = await db.likes.find({"user_id": uid}, {"media_id": 1, "_id": 0}).limit(300).to_list(300)
    lids = _object_ids(likes)
    liked_media = (await db.media.find({"_id": {"$in": lids}}, {"tags": 1, "category": 1}).to_list(300)
                   if lids else [])
    events = await db.watch_events.find(
        {"viewer_id": uid}, {"media_id": 1, "dwell_ms": 1, "tags": 1, "category": 1, "_id": 0}
    ).sort("updated_at", -1).limit(400).to_list(400)
    value = _fold_signals(liked_media, events)
    _signals.put(uid, value)
    return value


async def hydrate(db, ranked, query):
    """Load the full documents for the ranked page, in order, re-checking visibility."""
    if not ranked:
        return []
    ids = [m["_id"] for m in ranked]
    base = dict(query)
    base.pop("_id", None)
    base["_id"] = {"$in": ids}
    docs = await db.media.find(base).to_list(len(ids))
    by_id = {d["_id"]: d for d in docs}
    return [by_id[i] for i in ids if i in by_id]


def ensure_indexes(sync_db):
    """Create the feed indexes if missing. Additive only; failures are logged and ignored."""
    if not _flag("KV_FAST_FEED_INDEXES"):
        return
    candidates = INDEXES
    if _flag("KV_MEMBER_QUERY_INDEXES", "0"):
        candidates += (
            ("users", [("created_at", -1)], "kv_members_newest"),
            ("users", [("last_active", -1), ("created_at", -1)], "kv_members_active"),
            ("follows", [("follower_id", 1), ("following_id", 1)], "kv_members_follow_pair"),
            ("follows", [("following_id", 1)], "kv_members_following"),
            ("media", [("author_id", 1), ("is_deleted", 1), ("is_private", 1), ("hidden", 1)], "kv_members_public_posts"),
        )
    if _flag("KV_BROWSE_QUERY_INDEXES", "0"):
        candidates += (
            ("media", [("featured", -1), ("created_at", -1)], "kv_gallery_recent"),
            ("media", [("featured", -1), ("likes_count", -1)], "kv_gallery_popular"),
            ("media", [("author_username", 1), ("featured", -1), ("created_at", -1)], "kv_gallery_author_recent"),
            ("media", [("media_type", 1), ("featured", -1), ("created_at", -1)], "kv_gallery_type_recent"),
            ("conversations", [("member_ids", 1), ("last_message_at", -1)], "kv_conv_member_recent"),
            ("messages", [("conversation_id", 1), ("created_at", -1)], "kv_messages_recent"),
            ("conv_reads", [("conversation_id", 1), ("user_id", 1)], "kv_conv_reads_pair"),
            ("likes", [("user_id", 1), ("media_id", 1)], "kv_likes_pair"),
            ("saved", [("user_id", 1), ("media_id", 1)], "kv_saved_pair"),
            ("reblogs", [("user_id", 1), ("media_id", 1)], "kv_reblogs_pair"),
        )
    for collection, keys, name in candidates:
        try:
            coll = sync_db[collection]
            existing = [list(info.get("key", [])) for info in coll.index_information().values() if not info.get("partialFilterExpression") and not info.get("sparse") and not info.get("hidden")]
            if any([tuple(k) for k in e] == [tuple(k) for k in keys] for e in existing):
                continue
            coll.create_index(keys, name=name, background=True)
            log.info("feed index created: %s", name)
        except Exception as error:
            log.warning("feed index %s skipped: %s", name, type(error).__name__)
