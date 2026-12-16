"""Persistent studio organization over the existing filename-derived collections."""
import asyncio
import re
import uuid

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

if __package__:
    from . import studio_directory as directory
else:
    import studio_directory as directory

PROJECTION = {"title": 1, "original_filename": 1, "studio_watermark": 1,
              "media_type": 1, "thumb_path": 1}
MAX_BATCH = 10000


class CollectionError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def empty(slug):
    return {"_id": slug, "revision": 0, "collections": {}, "order": [],
            "suppressed": [], "assignment_locks": []}


async def load(db, slug, session=None):
    return await db.studio_collections.find_one({"_id": slug}, session=session) or empty(slug)


async def save(db, state, session=None):
    """The version check also protects against a lock set after a suggestion was generated."""
    revision = state["revision"]
    fields = {key: value for key, value in state.items() if key not in ("_id", "revision")}
    try:
        result = await db.studio_collections.update_one(
            {"_id": state["_id"], "revision": revision},
            {"$set": fields, "$inc": {"revision": 1}}, upsert=revision == 0, session=session)
    except DuplicateKeyError as error:
        raise CollectionError("Collections changed. Refresh and try again.", 409) from error
    if not result.matched_count and result.upserted_id is None:
        raise CollectionError("Collections changed. Refresh and try again.", 409)
    return revision + 1


def ordered_ids(group):
    return [str(oid) for kind in ("image", "video") for oid in group[kind]]


def _automatic(state, group, taken):
    """Members an automatic group may show. Saved state wins: a v1 part that was suppressed,
    merged, deleted or saved as a collection keeps its members out, as do assignment locks."""
    locked = set(state["assignment_locks"])
    blocked = set(state["suppressed"]) | set(state["collections"])
    parts = group.get("parts") or {group["id"]: ordered_ids(group)}
    live = [pid for pid in parts if pid not in blocked]
    key = group["id"] if group["id"] not in blocked else next((pid for pid in live if pid not in taken), None)
    if key is None or key in taken:
        return None, []
    allowed = {oid for pid in live for oid in parts[pid]}
    return key, [oid for oid in ordered_ids(group) if oid in allowed and oid not in locked]


def view(state, rows, studio_rows):
    """Combine durable records and legacy filename-derived groups, with current privacy checks."""
    by_id = {str(row["_id"]): row for row in rows}
    groups = {}
    for group in directory.collection_groups(studio_rows, filenames_only=True):
        key, members = _automatic(state, group, groups)
        if key is not None and len(members) > 1:
            groups[key] = {"name": group["name"], "members": members, "automatic": True}
    groups.update(state["collections"])
    order = list(dict.fromkeys([*state["order"], *groups]))
    return {key: groups[key] for key in order if key in groups}, by_id


def legacy_group(state, by_id, studio_query, key):
    """Resolve an older title-based bookmark using the viewer's visible rows."""
    if not isinstance(key, str) or len(key) != 24 or key in state["suppressed"]:
        return None
    names = set(studio_query["studio_watermark"]["$in"])
    rows = [row for row in by_id.values() if row.get("studio_watermark") in names]
    locks = set(state["assignment_locks"])
    if directory.GROUPING_V2 and key not in state["collections"]:
        # A v1 bookmark whose group was folded into a larger v2 group opens that group.
        for group in directory.collection_groups(rows, filenames_only=True):
            if key in group["parts"]:
                _, members = _automatic(state, group, {})
                return {"name": group["name"], "members": members, "automatic": True} if members else None
    for group in directory.collection_groups(rows, v2=False):
        if group["id"] == key:
            return {"name": group["name"], "members": [oid for oid in ordered_ids(group) if oid not in locks],
                    "automatic": True}
    return None


def card(key, group, by_id, media_url):
    members = [by_id[oid] for oid in group["members"] if oid in by_id]
    photos = sum(row.get("media_type") == "image" for row in members)
    videos = sum(row.get("media_type") == "video" for row in members)
    custom = by_id.get(group.get("cover")) if group.get("cover") in group["members"] else None
    cover = custom if custom and custom.get("thumb_path") else next(
        (row for row in members if row.get("thumb_path")), None)
    return {"id": key, "name": group["name"], "description": group.get("description", ""),
            "photos": photos, "videos": videos, "total": photos + videos,
            "cover_url": media_url(cover["thumb_path"]) if cover else None,
            "cover_id": str(cover["_id"]) if cover else None,
            "name_locked": bool(group.get("name_locked")), "cover_locked": bool(group.get("cover_locked")),
            "automatic": bool(group.get("automatic"))}


def title(value):
    value = " ".join(value.split()) if isinstance(value, str) else ""
    if not value or len(value) > 120:
        raise CollectionError("Enter a collection name between 1 and 120 characters.")
    return value


def unique_name(groups, name, exclude=None):
    if any(key != exclude and item["name"].casefold() == name.casefold() for key, item in groups.items()):
        raise CollectionError("A collection with this name already exists in this studio.", 409)


def materialize(state, groups, key):
    if key in state["collections"]:
        return state["collections"][key]
    if key not in groups:
        raise CollectionError("Collection not found", 404)
    record = {**groups[key], "members": list(groups[key]["members"])}
    record.pop("automatic", None)
    state["collections"][key] = record
    return record


def selected_ids(values, allowed):
    if not isinstance(values, list) or len(values) > MAX_BATCH or not all(isinstance(value, str) for value in values):
        raise CollectionError(f"Select up to {MAX_BATCH} items at a time.")
    values = list(dict.fromkeys(values))
    if any(value not in allowed for value in values):
        raise CollectionError("Some selected items are unavailable in this studio.", 409)
    return values


def suppress(state, key):
    state["collections"].pop(key, None)
    state["order"] = [entry for entry in state["order"] if entry != key]
    if key not in state["suppressed"]:
        state["suppressed"].append(key)


def apply(state, groups, by_id, data):
    action, key = data.get("action"), data.get("id")
    if action == "reorder":
        order = data.get("order")
        if not isinstance(order, list) or not all(isinstance(i, str) for i in order) \
                or len(order) != len(groups) or set(order) != groups.keys():
            raise CollectionError("The collection order changed. Refresh and try again.", 409)
        state["order"] = order
        return None
    if action == "create":
        name = title(data.get("name"))
        unique_name(groups, name)
        key = uuid.uuid4().hex
        groups[key] = {"name": name, "members": [], "name_locked": True}
    if action not in {"create", "edit", "delete", "merge", "add", "move", "remove", "unlock", "suggest"}:
        raise CollectionError("Unknown collection action.")
    if not isinstance(key, str):
        raise CollectionError("Choose a collection.")
    group = materialize(state, groups, key)
    locks = set(state["assignment_locks"])
    if action in ("edit", "suggest"):
        if "name" in data:
            if action == "suggest" and group.get("name_locked"):
                raise CollectionError("The collection name is locked.", 409)
            name = title(data["name"])
            unique_name(groups, name, key)
            group.update(name=name, name_locked=action == "edit")
        if action == "edit":
            if "description" in data:
                description = data["description"]
                if not isinstance(description, str) or len(description) > 1000:
                    raise CollectionError("Descriptions must be 1,000 characters or fewer.")
                group["description"] = description.strip()
            if "cover" in data:
                cover = data["cover"]
                if cover is not None and (cover not in group["members"] or cover not in by_id
                                          or not by_id[cover].get("thumb_path")):
                    raise CollectionError("Choose a collection item with a thumbnail.")
                group.update(cover=cover, cover_locked=cover is not None)
    if action in ("create", "add", "move", "remove", "unlock", "suggest"):
        ids = selected_ids(data.get("media", []), by_id)
        if action == "unlock":
            locks.difference_update(ids)
            if data.get("name") is True:
                group["name_locked"] = False
            if data.get("cover") is True:
                group["cover_locked"] = False
        else:
            if action == "suggest" and locks.intersection(ids):
                raise CollectionError("Some media assignments are locked.", 409)
            if action in ("create", "add", "remove"):
                selected = set(ids)
                for other, value in groups.items():
                    if other != key and value.get("automatic") and selected.intersection(value["members"]):
                        materialize(state, groups, other)
            if action == "move":
                selected = set(ids)
                for other, value in groups.items():
                    if other != key and selected.intersection(value["members"]):
                        record = materialize(state, groups, other)
                        record["members"] = [oid for oid in record["members"] if oid not in selected]
            if action == "remove":
                excluded = set(ids)
                group["members"] = [oid for oid in group["members"] if oid not in excluded]
            else:
                group["members"] = list(dict.fromkeys([*group["members"], *ids]))
            if action != "suggest":
                locks.update(ids)
    if action == "merge":
        source = data.get("source")
        if not isinstance(source, str) or source == key:
            raise CollectionError("Choose a different collection to merge.")
        other = materialize(state, groups, source)
        group["members"] = list(dict.fromkeys([*group["members"], *other["members"]]))
        if not group.get("cover_locked") and not group.get("cover") and other.get("cover") in group["members"]:
            group.update(cover=other["cover"], cover_locked=bool(other.get("cover_locked")))
        locks.update(other["members"])
        suppress(state, source)
    if action == "delete":
        locks.update(group["members"])
        suppress(state, key)
    state["assignment_locks"] = sorted(locks)
    return key


_reads = {}


async def read_view(db, state, studio_query, visibility):
    """One projected media query for legacy groups, membership counts, and cover candidates."""
    explicit = {ObjectId(oid) for item in state["collections"].values()
                for oid in item["members"] if ObjectId.is_valid(oid)}
    scope = {"$or": [studio_query, {**visibility, "_id": {"$in": sorted(explicit)}}]} if explicit else studio_query
    key = (id(asyncio.get_running_loop()), id(db), repr(scope))
    task = _reads.get(key)
    if task is None:
        task = asyncio.ensure_future(db.media.find(scope, PROJECTION).to_list(None))
        _reads[key] = task
        task.add_done_callback(lambda done: _reads.pop(key, None))
    rows = await asyncio.shield(task)
    names = set(studio_query["studio_watermark"]["$in"])
    return view(state, rows, [row for row in rows if row.get("studio_watermark") in names])


def filename_sort(row):
    source = str(row.get("original_filename") or "")
    return (not source, re.sub(r"\d+", lambda match: match.group().zfill(12), source.casefold()), str(row["_id"]))


def sorted_members(group, by_id):
    visible = [oid for oid in group["members"] if oid in by_id]
    if group.get("automatic"):
        return visible
    # Indexed and display titles never participate in the ordering.
    return sorted(visible, key=lambda oid: filename_sort(by_id[oid]))


def move_collection(source, target, groups, target_groups, key):
    group = materialize(source, groups, key)
    unique_name(target_groups, group["name"])
    if key in target_groups or key in target["suppressed"]:
        key_at_target = uuid.uuid4().hex
    else:
        key_at_target = key
    target["collections"][key_at_target] = group
    target["order"].append(key_at_target)
    target["assignment_locks"] = sorted(set(target["assignment_locks"]) | set(group["members"]))
    source["assignment_locks"] = sorted(set(source["assignment_locks"]) | set(group["members"]))
    suppress(source, key)
    source.setdefault("redirects", {})[key] = {"studio": target["_id"], "id": key_at_target}
    return key_at_target


def suggestions(groups, by_id, selected, evidence, locked=()):
    """Use indexed concepts and AI metadata as suggestions only, never as organizing keys."""
    from collections import Counter

    locks = set(locked)
    chosen = [oid for oid in selected if oid not in locks]

    def terms(oid):
        row = by_id.get(oid, {})
        indexed = evidence.get(oid, {})
        return {tag.strip().casefold() for tag in row.get("ai_tags") or [] if isinstance(tag, str) and tag.strip()} | {
            tag.replace("_", " ").casefold() for category in (indexed.get("concept_dna") or {}).values()
            if isinstance(category, dict) for tag, confidence in category.items()
            if isinstance(confidence, (int, float)) and confidence >= 0.6}

    common = Counter(term for oid in chosen for term in terms(oid))
    proposed = [term.title() for term, count in common.most_common(2) if count >= max(2, len(chosen) / 2)]
    title_hint = next((by_id[oid].get("ai_title") for oid in chosen if by_id[oid].get("ai_title")), None)
    assignments = []
    for key, group in groups.items():
        member_set = set(group["members"])
        reference = set().union(*(terms(oid) for oid in group["members"][:40]))
        matches = [oid for oid in chosen if oid not in member_set and len(reference & terms(oid)) >= 2]
        if matches:
            assignments.append({"id": key, "name": group["name"], "media": matches})
    assignments.sort(key=lambda item: -len(item["media"]))
    name = " / ".join(proposed) or title_hint or ""
    return {"name": name[:120], "assignments": assignments[:8]}


def merge_registries(source, destination):
    names = {entry["name"].casefold(): key for key, entry in destination["collections"].items()}
    for key in dict.fromkeys([*source["order"], *source["collections"]]):
        if key not in source["collections"]:
            continue
        entry = source["collections"][key]
        target = names.get(entry["name"].casefold())
        if target:
            existing = destination["collections"][target]
            existing["members"] = list(dict.fromkeys([*existing["members"], *entry["members"]]))
            if not existing.get("description"):
                existing["description"] = entry.get("description", "")
            if not existing.get("cover") and not existing.get("cover_locked"):
                existing.update(cover=entry.get("cover"), cover_locked=bool(entry.get("cover_locked")))
            existing["name_locked"] = bool(existing.get("name_locked") or entry.get("name_locked"))
        else:
            target = key if key not in destination["collections"] else uuid.uuid4().hex
            destination["collections"][target] = entry
            destination["order"].append(target)
            names[entry["name"].casefold()] = target
        source.setdefault("redirects", {})[key] = {"studio": destination["_id"], "id": target}
    destination["assignment_locks"] = sorted(set(destination["assignment_locks"]) | set(source["assignment_locks"]))
    destination["suppressed"] = list(dict.fromkeys([*destination["suppressed"], *source["suppressed"]]))
    source.update(collections={}, order=[], assignment_locks=[], suppressed=[])
