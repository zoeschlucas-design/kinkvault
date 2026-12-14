"""Per-object decision: may this stored file be cached by browsers and shared caches?

A file is cacheable only when the object itself is fully public: not deleted, not private, not hidden,
not a scheduled draft, and its author is not banned, has a public profile and is discoverable.
The decision depends only on the stored object, never on who asks, so a public file is the same
response for everyone. Anything else returns None and stays "private, no-store".
Thumbnails and originals inherit their parent post. Avatars are shown even on restricted profiles.
If a post turns private later, copies already in browsers can live until max-age ends; the server-side
decision cache below is 30 seconds. No third-party imports, so it can be unit tested anywhere.
"""
import logging
import time

THUMB_CACHE_CONTROL = "public, max-age=86400, stale-while-revalidate=3600"
ORIGINAL_CACHE_CONTROL = "public, max-age=3600"
AVATAR_CACHE_CONTROL = "public, max-age=3600"
DECISION_SECONDS = 30
_MAX_DECISIONS = 20000
_decisions = {}

_FIELDS = {"is_private": 1, "hidden": 1, "publish_at": 1, "author_id": 1, "thumb_path": 1, "assets": 1, "storage_path": 1}


def ensure_thumbnail_indexes(media):
    """Provide an equality index for each branch of the parent-thumbnail lookup."""
    existing = {
        next(iter(index["key"])) for index in media.list_indexes()
        if index.get("key") and not any(index.get(option) for option in (
            "hidden", "sparse", "partialFilterExpression", "collation"))
    }
    for field in ("thumb_path", "assets.thumb_path"):
        if field not in existing:
            media.create_index(field)


def initialize_thumbnail_indexes(sync_db):
    try:
        ensure_thumbnail_indexes(sync_db().media)
    except Exception:
        logging.getLogger(__name__).exception("Could not initialize thumbnail lookup indexes")


def clear():
    _decisions.clear()


def media_is_public(media):
    """The post itself: no flag that limits who may see it."""
    if not media or media.get("is_deleted"):
        return False
    if media.get("is_private") or media.get("hidden") or media.get("publish_at"):
        return False
    return bool(media.get("author_id"))


def is_thumbnail(media, path):
    if media.get("thumb_path") == path:
        return True
    return any(isinstance(a, dict) and a.get("thumb_path") == path for a in media.get("assets") or [])


async def decide(db, privacy, path, to_object_id=lambda value: value):
    """Cache-Control for /api/files/<path>, or None when it must stay private, no-store."""
    media = await db.media.find_one(
        {"$or": [{"storage_path": path}, {"assets.storage_path": path},
                 {"thumb_path": path}, {"assets.thumb_path": path}],
         "is_deleted": {"$ne": True}}, _FIELDS)
    if media:
        if not media_is_public(media):
            return None
        try:
            author = await db.users.find_one({"_id": to_object_id(media["author_id"])}, {"banned": 1})
        except Exception:
            return None
        if not author or author.get("banned"):
            return None
        # profile_visibility other than public (members or followers only) and discoverable=false
        if str(media["author_id"]) in await privacy.discovery_excluded(db, None):
            return None
        return THUMB_CACHE_CONTROL if is_thumbnail(media, path) else ORIGINAL_CACHE_CONTROL
    if await db.avatars.find_one({"storage_path": path, "is_deleted": {"$ne": True}}, {"_id": 1}):
        return AVATAR_CACHE_CONTROL
    return None


async def cache_control_for(db, privacy, path, to_object_id=lambda value: value, now=time.monotonic):
    """decide() with a short in-process memory so a feed full of thumbnails is not one query each."""
    t = now()
    hit = _decisions.get(path)
    if hit and t - hit[0] < DECISION_SECONDS:
        return hit[1]
    value = await decide(db, privacy, path, to_object_id)
    if len(_decisions) >= _MAX_DECISIONS:
        _decisions.clear()
    _decisions[path] = (t, value)
    return value
