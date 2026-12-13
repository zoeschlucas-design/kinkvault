"""Admin-only private mode: gate on/off, admin bypass, allowed paths, toggle auth, built wiring."""
import asyncio
import os
import pathlib
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone

from bson import ObjectId

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cloudflare import private_mode as pm  # noqa: E402

try:
    import mongomock
except ImportError:  # pragma: no cover
    mongomock = None


class _AsyncColl:
    """Minimal async wrapper over a synchronous mongomock collection."""

    def __init__(self, coll):
        self._c = coll

    async def find_one(self, *a, **k):
        return self._c.find_one(*a, **k)

    async def insert_many(self, *a, **k):
        return self._c.insert_many(*a, **k)

    async def update_one(self, *a, **k):
        return self._c.update_one(*a, **k)


class _AsyncDb:
    def __init__(self):
        self._db = mongomock.MongoClient()["kinkvault"]

    def __getattr__(self, name):
        return _AsyncColl(self._db[name])

BUILT = ROOT / ".cloud-native"
SECRET = "test-secret-for-private-mode"
MSG = "KinkVault is Currently Unavailable as we Untangle some ropes"


class _Req:
    def __init__(self, path, cookies=None, headers=None, method="GET"):
        self.url = type("U", (), {"path": path})()
        self.cookies = cookies or {}
        self.headers = headers or {}
        self.method = method


class AllowedPathTests(unittest.TestCase):
    def test_allowed(self):
        for p in ["/api/health", "/api/site-mode", "/api/auth/login", "/api/auth/me", "/api/auth/google/callback",
                  "/api/cron/native-tick", "/api/internal/processor/take", "/", "/static/js/main.abc.js", "/login"]:
            self.assertTrue(pm.is_allowed_path(p), p)

    def test_gated(self):
        for p in ["/api/feed", "/api/media", "/api/files/x/y.jpg", "/api/chat-files/a", "/api/admin/stats",
                  "/api/studios", "/api/auth", "/api"]:
            self.assertFalse(pm.is_allowed_path(p), p)

    def test_message_exact(self):
        self.assertEqual(pm.PRIVATE_MESSAGE, MSG)


@unittest.skipIf(mongomock is None, "mongomock not installed")
class GateTests(unittest.TestCase):
    def setUp(self):
        import jwt
        from fastapi import Depends, FastAPI, HTTPException, Request
        from fastapi.testclient import TestClient

        pm.reset_cache()
        self.db = _AsyncDb()
        self.admin_id, self.user_id, self.mod_id = ObjectId(), ObjectId(), ObjectId()

        async def seed():
            await self.db.users.insert_many([
                {"_id": self.admin_id, "role": "admin"},
                {"_id": self.user_id, "role": "user"},
                {"_id": self.mod_id, "role": "moderator"},
            ])
        asyncio.run(seed())

        def tok(uid):
            return jwt.encode({"sub": str(uid), "type": "access",
                               "exp": datetime.now(timezone.utc) + timedelta(days=1)}, SECRET, algorithm="HS256")
        self.admin_tok, self.user_tok, self.mod_tok = tok(self.admin_id), tok(self.user_id), tok(self.mod_id)

        app = FastAPI()
        db = self.db

        async def require_admin(request: Request):
            auth = request.headers.get("Authorization", "")
            token = request.cookies.get("access_token") or (auth[7:] if auth.startswith("Bearer ") else "")
            if not token:
                raise HTTPException(401, "Not authenticated")
            payload = jwt.decode(token, SECRET, algorithms=["HS256"])
            user = await db.users.find_one({"_id": ObjectId(payload["sub"])})
            if not user or user.get("role") != "admin":
                raise HTTPException(403, "Admin access required")
            return user

        import types
        sys.modules["server"] = types.SimpleNamespace(require_admin=require_admin)

        @app.get("/api/feed")
        async def feed():
            return {"ok": True}

        @app.get("/api/files/{p:path}")
        async def files(p: str):
            return {"file": p}

        @app.get("/api/health")
        async def health():
            return {"ok": True}

        @app.get("/api/auth/me")
        async def me():
            return {"user": None}

        @app.post("/api/auth/login")
        async def login():
            return {"ok": True}

        pm.install_private_mode(app, self.db, SECRET, "HS256")
        self.client = TestClient(app)
        self._server_stub = sys.modules["server"]

    def tearDown(self):
        if sys.modules.get("server") is self._server_stub:
            del sys.modules["server"]
        pm.reset_cache()

    def set_mode(self, value):
        asyncio.run(self.db.site_settings.update_one({"_id": "site"}, {"$set": {"private_mode": value}}, upsert=True))
        pm.reset_cache()

    def admin(self):
        return {"Authorization": "Bearer " + self.admin_tok}

    def test_missing_setting_is_off(self):
        self.assertEqual(self.client.get("/api/feed").status_code, 200)
        r = self.client.get("/api/site-mode")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"private_mode": False})

    def test_on_blocks_non_admins_with_503(self):
        self.set_mode(True)
        for headers in [{}, {"Authorization": "Bearer " + self.user_tok}, {"Authorization": "Bearer " + self.mod_tok},
                        {"Authorization": "Bearer not-a-jwt"}]:
            r = self.client.get("/api/feed", headers=headers)
            self.assertEqual(r.status_code, 503, headers)
            self.assertEqual(r.json()["detail"], MSG)
        self.assertEqual(self.client.get("/api/files/a/b.jpg").status_code, 503)
        self.assertEqual(self.client.get("/api/site-mode").json(), {"private_mode": True})

    def test_on_allows_admin_cookie_and_bearer(self):
        self.set_mode(True)
        self.assertEqual(self.client.get("/api/feed", headers=self.admin()).status_code, 200)
        self.client.cookies.set("access_token", self.admin_tok)
        self.assertEqual(self.client.get("/api/feed").status_code, 200)
        self.assertEqual(self.client.get("/api/files/a/b.jpg").status_code, 200)

    def test_on_allows_health_auth_and_internal_secret(self):
        self.set_mode(True)
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
        self.assertEqual(self.client.post("/api/auth/login").status_code, 200)
        old = os.environ.get("WEBHOOK_CRON_SECRET")
        os.environ["WEBHOOK_CRON_SECRET"] = "bridge-secret"
        try:
            self.assertEqual(self.client.get("/api/feed", headers={"Authorization": "Bearer bridge-secret"}).status_code, 200)
            self.assertEqual(self.client.get("/api/feed", headers={"Authorization": "Bearer wrong"}).status_code, 503)
        finally:
            if old is None:
                os.environ.pop("WEBHOOK_CRON_SECRET", None)
            else:
                os.environ["WEBHOOK_CRON_SECRET"] = old

    def test_off_again_allows_everyone(self):
        self.set_mode(True)
        self.assertEqual(self.client.get("/api/feed").status_code, 503)
        self.set_mode(False)
        self.assertEqual(self.client.get("/api/feed").status_code, 200)

    def test_cache_ttl(self):
        self.assertFalse(asyncio.run(pm.read_private_mode(self.db)))
        asyncio.run(self.db.site_settings.update_one({"_id": "site"}, {"$set": {"private_mode": True}}, upsert=True))
        # Within the TTL the cached OFF value is reused.
        self.assertFalse(asyncio.run(pm.read_private_mode(self.db)))
        pm._cache["at"] = time.monotonic() - pm.CACHE_TTL - 1
        self.assertTrue(asyncio.run(pm.read_private_mode(self.db)))
        self.assertTrue(10 <= pm.CACHE_TTL <= 15)

    def test_toggle_requires_admin(self):
        self.assertEqual(self.client.get("/api/admin/site-mode").status_code, 401)
        self.assertEqual(self.client.put("/api/admin/site-mode", json={"private_mode": True}).status_code, 401)
        user = {"Authorization": "Bearer " + self.user_tok}
        self.assertEqual(self.client.get("/api/admin/site-mode", headers=user).status_code, 403)
        self.assertEqual(self.client.put("/api/admin/site-mode", json={"private_mode": True}, headers=user).status_code, 403)
        self.assertIsNone(asyncio.run(self.db.site_settings.find_one({"_id": "site"})))

    def test_toggle_updates_cache_immediately(self):
        r = self.client.put("/api/admin/site-mode", json={"private_mode": True}, headers=self.admin())
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["private_mode"])
        row = asyncio.run(self.db.site_settings.find_one({"_id": "site"}))
        self.assertTrue(row["private_mode"])
        self.assertEqual(row["updated_by"], str(self.admin_id))
        self.assertIn("updated_at", row)
        # No cache reset: the instance that handled the toggle must enforce it right away.
        self.assertEqual(self.client.get("/api/feed").status_code, 503)
        self.assertTrue(self.client.get("/api/admin/site-mode", headers=self.admin()).json()["private_mode"])
        r = self.client.put("/api/admin/site-mode", json={"private_mode": False}, headers=self.admin())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/api/feed").status_code, 200)
        self.assertEqual(self.client.put("/api/admin/site-mode", json={"private_mode": "maybe"}, headers=self.admin()).status_code, 422)


class BuildWiringTests(unittest.TestCase):
    def test_built_files_wired(self):
        if not (BUILT / "backend" / "server.py").is_file():
            self.skipTest("build output missing")
        server = (BUILT / "backend" / "server.py").read_text(encoding="utf-8")
        self.assertIn("_install_private_mode(app, db, JWT_SECRET, JWT_ALGORITHM)", server)
        self.assertTrue((BUILT / "backend" / "private_mode.py").is_file())
        layout = (BUILT / "frontend" / "src" / "components" / "Layout.jsx").read_text(encoding="utf-8")
        self.assertIn("<PrivateModeGate>", layout)
        self.assertIn("<PrivateModeBanner />", layout)
        admin = (BUILT / "frontend" / "src" / "pages" / "Admin.jsx").read_text(encoding="utf-8")
        self.assertIn("<PrivateModeControl />", admin)
        gate = (BUILT / "frontend" / "src" / "components" / "PrivateModeGate.jsx").read_text(encoding="utf-8")
        self.assertIn(MSG, gate)


if __name__ == "__main__":
    unittest.main()
