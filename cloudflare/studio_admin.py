"""Admin-only bulk assignment to the existing studio directory."""

import re
from typing import Literal

from bson import ObjectId
from fastapi import Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from studio_directory import MAX_GROUPS, find_studio, merge_groups, search_and_sort, storage_key, studio_key


class StudioSelection(BaseModel):
    media_ids: list[str] = Field(min_length=1, max_length=200)


UNASSIGNED = {"studio_watermark": {"$in": [None, ""]}, "studio_locked": {"$ne": True}}


def install_routes(router, db, require_admin, media_url):
    async def catalog():
        rows = await db.media.aggregate([
            {"$match": {"is_deleted": {"$ne": True}, "studio_watermark": {"$gt": ""}}},
            {"$group": {"_id": "$studio_watermark", "n": {"$sum": 1}}},
            {"$limit": MAX_GROUPS},
        ]).to_list(MAX_GROUPS)
        return merge_groups(rows), rows

    async def resolve(slug):
        studios, rows = await catalog()
        studio = find_studio(studios, slug)
        if not studio:
            raise HTTPException(status_code=404, detail="Studio not found")
        variants = [row["_id"] for row in rows if studio_key(row["_id"]) in studio["keys"]]
        return studio, variants

    @router.get("/admin/studios")
    async def list_studios(response: Response, admin=Depends(require_admin)):
        response.headers["Cache-Control"] = "private, no-store"
        studios, _ = await catalog()
        return [{"id": studio["slug"], "name": studio["name"]}
                for studio in search_and_sort(studios, sort="name")]

    @router.get("/admin/studio-media")
    async def list_studio_media(
        response: Response, studio: str, media_type: Literal["all", "image", "video"] = "all",
        scope: Literal["available", "assigned"] = "available", q: str = Query("", max_length=100),
        before: str | None = None, admin=Depends(require_admin),
    ):
        response.headers["Cache-Control"] = "private, no-store"
        _, variants = await resolve(studio)
        criteria = {"is_deleted": {"$ne": True}}
        criteria.update({"studio_watermark": {"$in": variants}} if scope == "assigned" else UNASSIGNED)
        if media_type != "all":
            criteria["media_type"] = media_type
        if q.strip():
            criteria["title"] = {"$regex": re.escape(q.strip()), "$options": "i"}
        if before:
            if not ObjectId.is_valid(before):
                raise HTTPException(status_code=400, detail="Invalid page cursor")
            criteria["_id"] = {"$lt": ObjectId(before)}
        page = await db.media.find(
            criteria, {"title": 1, "media_type": 1, "thumb_path": 1}
        ).sort("_id", -1).limit(49).to_list(49)
        items = [{"id": str(row["_id"]), "title": row.get("title") or "Untitled",
                  "media_type": row.get("media_type"), "assigned": scope == "assigned",
                  "thumbnail": media_url(row["thumb_path"]) if row.get("thumb_path") else None}
                 for row in page[:48]]
        return {"items": items, "next": items[-1]["id"] if len(page) > 48 else None}

    @router.post("/admin/studio-media")
    async def assign_studio_media(studio: str, req: StudioSelection, admin=Depends(require_admin)):
        if any(not ObjectId.is_valid(item) for item in req.media_ids):
            raise HTTPException(status_code=400, detail="Invalid media selection")
        target, variants = await resolve(studio)
        ids = list({ObjectId(item) for item in req.media_ids})
        selection = {"_id": {"$in": ids}, "is_deleted": {"$ne": True}}
        result = await db.media.update_many(
            {**selection, **UNASSIGNED},
            {"$set": {"studio_watermark": target["name"], "studio_key": storage_key(target["name"]),
                      "studio_locked": True}},
        )
        matched = await db.media.count_documents({
            **selection, "studio_watermark": {"$in": [*variants, target["name"]]},
        })
        return {"added": result.modified_count, "matched": matched, "selected": len(ids)}
