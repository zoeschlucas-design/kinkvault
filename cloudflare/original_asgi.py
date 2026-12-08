"""Cloudflare entry point for the byte-for-byte original application."""
import os
import secrets

from fastapi import HTTPException, Request
from starlette.responses import JSONResponse

import server

app = server.app


async def require_existing_admin():
    configured_email = os.environ.get("ADMIN_EMAIL")
    query = {"role": "admin", "banned": {"$ne": True}, "email": {"$type": "string", "$ne": ""}}
    if configured_email:
        query["email"] = configured_email
    account = await server.db.users.find_one(query, {"email": 1}, sort=[("_id", 1)])
    if not account:
        raise RuntimeError("Original app requires an existing administrator in MongoDB")
    os.environ["ADMIN_EMAIL"] = account["email"]
    os.environ.setdefault("ADMIN_PASSWORD", secrets.token_urlsafe(48))


app.router.on_startup.insert(0, require_existing_admin)


@app.get("/api/health", include_in_schema=False)
async def cloudflare_health():
    result = await server.db.command("ping")
    return JSONResponse(
        {"ok": bool(result.get("ok")), "mode": "cloudflare-native"},
        headers={"X-KinkVault-Database": "mongo"},
    )


def require_bridge(request: Request):
    token = os.environ.get("KV_BRIDGE_TOKEN", "")
    expected = f"Bearer {token}"
    if not token or not secrets.compare_digest(request.headers.get("Authorization", ""), expected):
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.post("/api/cron/native-tick", include_in_schema=False)
async def cloudflare_tick(request: Request):
    require_bridge(request)
    await server._publish_due_drafts()
    return {"ok": True}


@app.get("/api/internal-native/stats", include_in_schema=False)
async def cloudflare_stats(request: Request):
    require_bridge(request)
    media = server.db.media
    visible = {"is_deleted": {"$ne": True}}
    return {
        "ok": True,
        "snapshot_only": False,
        "Members": await server.db.users.count_documents({}),
        "Photographs": await media.count_documents({**visible, "media_type": "image"}),
        "Videos": await media.count_documents({**visible, "media_type": "video"}),
        "Galleries": await media.count_documents({**visible, "is_set": True}),
    }
