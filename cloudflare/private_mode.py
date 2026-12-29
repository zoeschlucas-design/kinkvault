"""Admin-only "Private mode" for KinkVault (Dec 13 2026).

When site_settings {_id: "site", private_mode: true} is set, every /api request from anyone who is
not a signed-in admin gets HTTP 503 with detail PRIVATE_MESSAGE. Always allowed: /api/health,
/api/site-mode, /api/auth/* (login, me, logout, OAuth, password reset), plus server-to-server paths
(/api/cron/*, /api/internal/*, /api/internal-native/*) which already require the bridge/cron secret. The exact community funding Stripe webhook is
also allowed so its own raw-body signature validation can handle delayed payments.
Requests carrying that secret are also allowed. Page (asset) requests are not gated: the SPA loads
and shows the private screen itself.

The flag is cached in-process for CACHE_TTL seconds; the toggle endpoint refreshes the cache of the
instance that handled it immediately. A missing document means OFF. If the settings read fails, the
last known value is kept (OFF if never read) so a database blip cannot lock the owner out.
"""

import hmac
import logging
import os
import shutil
import time
from datetime import datetime, timezone

PRIVATE_MESSAGE = "KinkVault is Currently Unavailable as we Untangle some ropes"
CACHE_TTL = 12.0
SETTINGS_ID = "site"

log = logging.getLogger("private_mode")

_cache = {"value": False, "at": None, "loaded": False}

ALLOWED_EXACT = {"/api/health", "/api/health/", "/api/site-mode", "/api/site-mode/",
                 "/api/community-funding/stripe/webhook"} # Stripe verifies the raw-body signature.
ALLOWED_PREFIXES = ("/api/auth/", "/api/cron/", "/api/internal/", "/api/internal-native/")


def reset_cache():
    _cache.update(value=False, at=None, loaded=False)


def set_cached(value):
    _cache.update(value=bool(value), at=time.monotonic(), loaded=True)


async def read_private_mode(db, force=False):
    now = time.monotonic()
    if not force and _cache["at"] is not None and now - _cache["at"] < CACHE_TTL:
        return _cache["value"]
    try:
        row = await db.site_settings.find_one({"_id": SETTINGS_ID}, {"private_mode": 1})
        set_cached(bool(row and row.get("private_mode")))
    except Exception:
        log.warning("private mode read failed; keeping last known value=%s", _cache["value"])
        _cache["at"] = now  # do not hammer a failing database on every request
    return _cache["value"]


def is_allowed_path(path):
    if not path.startswith("/api/") and path != "/api":
        return True
    return path in ALLOWED_EXACT or path.startswith(ALLOWED_PREFIXES)


def has_internal_secret(request):
    secret = os.environ.get("WEBHOOK_CRON_SECRET") or os.environ.get("BRIDGE_TOKEN") or ""
    auth = request.headers.get("authorization", "")
    token = auth[7:] if auth.lower().startswith("bearer ") else ""
    return bool(secret) and bool(token) and hmac.compare_digest(token, secret)


async def is_admin_request(request, db, jwt_secret, jwt_algorithm="HS256"):
    import jwt
    from bson import ObjectId

    token = request.cookies.get("access_token")
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:]
    if not token:
        return False
    try:
        payload = jwt.decode(token, jwt_secret, algorithms=[jwt_algorithm])
        if payload.get("type") != "access" or not ObjectId.is_valid(str(payload.get("sub", ""))):
            return False
        user = await db.users.find_one({"_id": ObjectId(payload["sub"])}, {"role": 1, "banned": 1})
    except Exception:
        return False
    return bool(user) and user.get("role") == "admin" and not user.get("banned")


def install_private_mode(app, db, jwt_secret, jwt_algorithm="HS256"):
    from fastapi import Depends, HTTPException, Request
    from fastapi.responses import JSONResponse
    from pydantic import BaseModel

    class SiteModeReq(BaseModel):
        private_mode: bool

    async def require_admin(request: Request):
        # Reuse the app's own admin dependency (cookie or Bearer JWT, role == admin).
        import server
        return await server.require_admin(request)

    @app.middleware("http")
    async def private_mode_gate(request: Request, call_next):
        path = request.url.path
        if request.method == "OPTIONS" or is_allowed_path(path):
            return await call_next(request)
        if not await read_private_mode(db):
            return await call_next(request)
        if has_internal_secret(request) or await is_admin_request(request, db, jwt_secret, jwt_algorithm):
            return await call_next(request)
        return JSONResponse({"detail": PRIVATE_MESSAGE, "private_mode": True}, status_code=503,
                            headers={"Cache-Control": "private, no-store", "Retry-After": "600"})

    @app.get("/api/site-mode")
    async def public_site_mode():
        return JSONResponse({"private_mode": await read_private_mode(db)},
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/admin/site-mode")
    async def admin_get_site_mode(admin: dict = Depends(require_admin)):
        row = await db.site_settings.find_one({"_id": SETTINGS_ID}) or {}
        value = bool(row.get("private_mode"))
        set_cached(value)
        return {"private_mode": value, "updated_at": row.get("updated_at"), "updated_by": row.get("updated_by")}

    @app.put("/api/admin/site-mode")
    async def admin_put_site_mode(req: SiteModeReq, admin: dict = Depends(require_admin)):
        now = datetime.now(timezone.utc).isoformat()
        await db.site_settings.update_one(
            {"_id": SETTINGS_ID},
            {"$set": {"private_mode": bool(req.private_mode), "updated_at": now, "updated_by": str(admin["_id"])}},
            upsert=True)
        set_cached(req.private_mode)
        return {"private_mode": bool(req.private_mode), "updated_at": now, "updated_by": str(admin["_id"])}


# ---------------------------------------------------------------- build-time install

GATE_COMPONENT = "frontend/src/components/PrivateModeGate.jsx"

LAYOUT_IMPORT = 'import PrivateModeGate, { PrivateModeBanner } from "./PrivateModeGate";\n'
LAYOUT_OLD = "  return <CommunityLayout key={JSON.stringify(user?.id ?? null)} user={user} personal={personal} allowMinimal={allowMinimal}>{children}</CommunityLayout>;"
LAYOUT_NEW = "  return <PrivateModeGate><CommunityLayout key={JSON.stringify(user?.id ?? null)} user={user} personal={personal} allowMinimal={allowMinimal}><PrivateModeBanner />{children}</CommunityLayout></PrivateModeGate>;"

ADMIN_OLD = '{tab === "settings" && isAdmin && <div className="space-y-4"><AnnouncementEditor />'
ADMIN_NEW = '{tab === "settings" && isAdmin && <div className="space-y-4"><PrivateModeControl /><AnnouncementEditor />'


def _once(text, old, new, label):
    if text.count(old) != 1:
        raise RuntimeError(f"private mode anchor not unique: {label} ({text.count(old)})")
    return text.replace(old, new, 1)


def install(root, out):
    shutil.copy(root / "cloudflare" / "private_mode.py", out / "backend" / "private_mode.py")
    server = out / "backend" / "server.py"
    text = server.read_text(encoding="utf-8")
    if "install_private_mode(" in text:
        raise RuntimeError("private mode already installed")
    text += ("\n\n# Admin-only private mode (Dec 13 2026).\n"
             "from private_mode import install_private_mode as _install_private_mode\n"
             "_install_private_mode(app, db, JWT_SECRET, JWT_ALGORITHM)\n")
    server.write_text(text, encoding="utf-8")

    shutil.copyfile(root / GATE_COMPONENT, out / GATE_COMPONENT)

    layout = out / "frontend/src/components/Layout.jsx"
    ltext = layout.read_text(encoding="utf-8")
    ltext = LAYOUT_IMPORT + _once(ltext, LAYOUT_OLD, LAYOUT_NEW, "Layout return")
    layout.write_text(ltext, encoding="utf-8")

    admin = out / "frontend/src/pages/Admin.jsx"
    atext = admin.read_text(encoding="utf-8")
    atext = 'import { PrivateModeControl } from "../components/PrivateModeGate";\n' + _once(atext, ADMIN_OLD, ADMIN_NEW, "Admin settings tab")
    admin.write_text(atext, encoding="utf-8")
