"""Member privacy settings, stored on each MongoDB user document.

Fields live under users.privacy (profile_visibility, incognito, blur_nsfw,
discoverable) plus the existing users.show_activity flag. Missing fields mean
today's behavior: public, not incognito, no blur, discoverable, status shown.
The owner and staff (admin, moderator) can always see a member's profile.
This module has no third-party imports so it can be unit tested anywhere.
"""
import time

VISIBILITIES = ("public", "members", "followers")
DEFAULTS = {"profile_visibility": "public", "incognito": False, "blur_nsfw": False, "discoverable": True}
BOOLEAN_FIELDS = ("incognito", "blur_nsfw", "discoverable", "show_activity")
STAFF_ROLES = ("admin", "moderator")
CACHE_SECONDS = 15
RESTRICTED_PROFILE_FIELDS = ("id", "username", "display_name", "avatar_url", "role", "verified",
                             "verified_manual", "donor_tier")

_snapshot_cache = {}


def settings_of(user):
    """Effective settings for a user document, with defaults for missing fields."""
    user = user or {}
    raw = user.get("privacy") if isinstance(user.get("privacy"), dict) else {}
    out = dict(DEFAULTS)
    if raw.get("profile_visibility") in VISIBILITIES:
        out["profile_visibility"] = raw["profile_visibility"]
    for key in ("incognito", "blur_nsfw", "discoverable"):
        if isinstance(raw.get(key), bool):
            out[key] = raw[key]
    out["show_activity"] = user.get("show_activity", True) is not False
    return out


def privacy_updates(payload):
    """Validate a privacy update and return the MongoDB $set fields. Raises ValueError."""
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise ValueError("Privacy settings must be an object")
    unknown = sorted(set(payload) - set(DEFAULTS) - {"show_activity"})
    if unknown:
        raise ValueError("Unknown privacy setting: " + ", ".join(str(k)[:40] for k in unknown))
    updates = {}
    if "profile_visibility" in payload:
        value = payload["profile_visibility"]
        if not isinstance(value, str) or value not in VISIBILITIES:
            raise ValueError("Profile visibility must be public, members or followers")
        updates["privacy.profile_visibility"] = value
    for key in BOOLEAN_FIELDS:
        if key in payload:
            if type(payload[key]) is not bool:
                raise ValueError(key + " must be true or false")
            updates["show_activity" if key == "show_activity" else "privacy." + key] = payload[key]
    return updates


def is_staff(user):
    return bool(user) and user.get("role") in STAFF_ROLES


def _uid(user):
    return str(user["_id"]) if user and user.get("_id") is not None else None


def visibility_allows(visibility, viewer, owner_id, viewer_follows):
    if visibility not in ("members", "followers"):
        return True
    if not viewer:
        return False
    if _uid(viewer) == str(owner_id) or is_staff(viewer):
        return True
    if visibility == "members":
        return True
    return bool(viewer_follows)


def invalidate():
    _snapshot_cache.clear()


async def _snapshot(db):
    now = time.monotonic()
    if _snapshot_cache and now - _snapshot_cache["at"] < CACHE_SECONDS:
        return _snapshot_cache
    restricted, undiscoverable = {}, set()
    cursor = db.users.find({"$or": [{"privacy.profile_visibility": {"$in": ["members", "followers"]}},
                                    {"privacy.discoverable": False}]}, {"privacy": 1})
    for user in await cursor.to_list(None):
        settings = settings_of(user)
        uid = str(user["_id"])
        if settings["profile_visibility"] != "public":
            restricted[uid] = settings["profile_visibility"]
        if not settings["discoverable"]:
            undiscoverable.add(uid)
    _snapshot_cache.clear()
    _snapshot_cache.update(at=now, restricted=restricted, undiscoverable=undiscoverable)
    return _snapshot_cache


async def _followed_among(db, viewer, ids):
    if not viewer or not ids:
        return set()
    rows = await db.follows.find({"follower_id": _uid(viewer), "following_id": {"$in": sorted(ids)}},
                                 {"following_id": 1}).to_list(len(ids))
    return {row["following_id"] for row in rows}


async def hidden_authors(db, viewer):
    """Author ids whose profile and posts this viewer may not see."""
    if is_staff(viewer):
        return set()
    restricted = (await _snapshot(db))["restricted"]
    if not restricted:
        return set()
    if not viewer:
        return set(restricted)
    me = _uid(viewer)
    followers_only = {a for a, v in restricted.items() if v == "followers" and a != me}
    if not followers_only:
        return set()
    return followers_only - await _followed_among(db, viewer, followers_only)


async def undiscoverable_authors(db, viewer):
    """Members who opted out of search, suggestions and recommendations for this viewer.
    The member, staff and the member's followers still find them."""
    if is_staff(viewer):
        return set()
    ids = set((await _snapshot(db))["undiscoverable"])
    ids.discard(_uid(viewer))
    if not ids or not viewer:
        return ids
    return ids - await _followed_among(db, viewer, ids)


async def discovery_excluded(db, viewer):
    return (await hidden_authors(db, viewer)) | (await undiscoverable_authors(db, viewer))


async def can_view_profile(db, viewer, owner):
    visibility = settings_of(owner)["profile_visibility"]
    if visibility == "public":
        return True
    owner_id = str(owner["_id"])
    follows = False
    if visibility == "followers" and viewer and not is_staff(viewer) and _uid(viewer) != owner_id:
        follows = bool(await db.follows.find_one({"follower_id": _uid(viewer), "following_id": owner_id}))
    return visibility_allows(visibility, viewer, owner_id, follows)


async def can_view_author(db, viewer, author_id):
    return str(author_id) not in await hidden_authors(db, viewer)


def activity_visible(viewer, owner):
    """Online dot and last-seen are shown unless the member hid them; the member and staff still see."""
    if (owner or {}).get("show_activity", True) is not False:
        return True
    return bool(viewer) and (_uid(viewer) == _uid(owner) or is_staff(viewer))


def identified_view_allowed(viewer):
    """Incognito members must never be recorded in a list other members can read.
    Any future profile-view, who-viewed or view-notification feature must check this."""
    return bool(viewer) and not settings_of(viewer)["incognito"]


def exclude_authors(query, ids):
    """Merge an author_id exclusion into a MongoDB media query in place."""
    if not ids:
        return query
    ids = sorted(str(i) for i in ids)
    current = query.get("author_id")
    if current is None:
        query["author_id"] = {"$nin": ids}
    elif isinstance(current, dict):
        current["$nin"] = sorted(set(current.get("$nin", [])) | set(ids))
    else:
        query["author_id"] = {"$in": [current], "$nin": ids}
    return query


def drop_authors(docs, ids):
    if not ids:
        return list(docs)
    return [doc for doc in docs if str(doc.get("author_id")) not in ids]


def restricted_profile(public, visibility, is_following, followers, following):
    """What a non-allowed viewer sees: identity and follow controls, no bio, cover, song or posts."""
    out = {key: public.get(key) for key in RESTRICTED_PROFILE_FIELDS}
    out.update({"restricted": visibility, "is_following": bool(is_following), "followers": followers,
                "following": following, "media_count": None, "bio": "", "cover_url": None,
                "profile_song": None, "show_activity": False})
    return out
