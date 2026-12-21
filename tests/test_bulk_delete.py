"""Bulk delete endpoint (POST /api/media/bulk-delete): auth, cap, per-item results, single-delete semantics.

Runs the route exactly as the production build installs it (cloudflare_build.py --prepare-mongo-only
output in .cloud-native), against in-memory fakes. No database or network is touched."""
import asyncio
import logging
import pathlib
import unittest

from bson import ObjectId
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.routing import APIRouter
from fastapi.testclient import TestClient
from pydantic import BaseModel
from typing import List, Optional
import uuid
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
BUILT = ROOT / ".cloud-native" / "backend" / "server.py"
START = "# ---- Bulk delete (installed by cloudflare/bulk_delete.py) ----"
END = "\napp.include_router(api_router)\n"


def _match(doc, query):
    for key, cond in query.items():
        value = doc.get(key)
        if isinstance(cond, dict):
            for op, arg in cond.items():
                if op == "$in" and value not in arg:
                    return False
                if op == "$ne" and value == arg:
                    return False
                if op == "$type" and arg == "string" and not isinstance(value, str):
                    return False
        elif value != cond:
            return False
    return True


class _Coll:
    def __init__(self):
        self.rows = []

    async def find_one(self, query, projection=None):
        return next((r for r in self.rows if _match(r, query)), None)

    async def update_one(self, query, update):
        for r in self.rows:
            if _match(r, query):
                r.update(update.get("$set", {}))
                for k in update.get("$unset", {}):
                    r.pop(k, None)
                return type("R", (), {"modified_count": 1})()
        return type("R", (), {"modified_count": 0})()

    async def update_many(self, query, update):
        n = 0
        for r in self.rows:
            if _match(r, query):
                r.update(update.get("$set", {}))
                for k in update.get("$unset", {}):
                    r.pop(k, None)
                n += 1
        return type("R", (), {"modified_count": n})()

    async def delete_many(self, query):
        self.rows = [r for r in self.rows if not _match(r, query)]


class _Db:
    def __init__(self):
        self.media = _Coll()
        self.notifications = _Coll()
        self.backfill_job_items = _Coll()


async def _threadpool(fn, *args):
    return fn(*args)


def _load():
    text = BUILT.read_text(encoding="utf-8")
    block = text[text.index(START):text.index(END, text.index(START))]
    db = _Db()
    deleted_objects = []
    users = {}

    async def get_current_user(request: Request):
        uid = request.headers.get("x-test-user")
        if not uid:
            raise HTTPException(status_code=401, detail="Not authenticated")
        return users[uid]

    ns = {"BaseModel": BaseModel, "List": List, "ObjectId": ObjectId, "Depends": Depends,
          "HTTPException": HTTPException, "api_router": APIRouter(), "db": db,
          "get_current_user": get_current_user, "run_in_threadpool": _threadpool,
          "delete_object": deleted_objects.append, "logger": logging.getLogger("test"),
          # Restorable soft-delete routes share this block.
          "require_admin": get_current_user, "Optional": Optional, "uuid": uuid,
          "datetime": datetime, "timezone": timezone}
    exec(compile(block, "bulk_delete_route", "exec"), ns)
    app = FastAPI()
    app.include_router(ns["api_router"], prefix="/api")
    return TestClient(app), db, deleted_objects, users


def _media(author, **extra):
    oid = ObjectId()
    return {"_id": oid, "author_id": author, "storage_path": f"media/{oid}.mp4", **extra}


class BulkDeleteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not BUILT.is_file():
            raise unittest.SkipTest("run python3 cloudflare_build.py --prepare-mongo-only first")

    def setUp(self):
        self.client, self.db, self.deleted_objects, self.users = _load()
        self.owner = {"_id": ObjectId(), "role": "user"}
        self.other = {"_id": ObjectId(), "role": "user"}
        self.admin = {"_id": ObjectId(), "role": "admin"}
        self.mod = {"_id": ObjectId(), "role": "moderator"}
        for name, u in (("owner", self.owner), ("other", self.other), ("admin", self.admin), ("mod", self.mod)):
            self.users[name] = u
        self.a = _media(str(self.owner["_id"]))
        self.b = _media(str(self.owner["_id"]))
        self.c = _media(str(self.other["_id"]))
        self.gone = _media(str(self.owner["_id"]), is_deleted=True)
        self.db.media.rows += [self.a, self.b, self.c, self.gone]
        self.db.notifications.rows += [
            {"media_id": str(self.a["_id"]), "type": "tag"},
            {"media_id": str(self.a["_id"]), "type": "like"}]
        self.db.backfill_job_items.rows += [
            {"job_id": "j1", "id": str(self.a["_id"]), "status": "pending"},
            {"job_id": "j1", "id": str(self.b["_id"]), "status": "running"}]

    def post(self, ids, user=None):
        headers = {"x-test-user": user} if user else {}
        return self.client.post("/api/media/bulk-delete", json={"ids": ids}, headers=headers)

    def test_unauthenticated_is_rejected(self):
        r = self.post([str(self.a["_id"])])
        self.assertEqual(r.status_code, 401)
        self.assertFalse(self.a.get("is_deleted"))

    def test_owner_deletes_own_and_cannot_delete_others(self):
        r = self.post([str(self.a["_id"]), str(self.c["_id"])], "owner")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["deleted"], 1)
        self.assertEqual(body["failed"], 1)
        self.assertEqual(body["results"][0], {"id": str(self.a["_id"]), "status": "deleted", "cancelled_jobs": 1})
        self.assertEqual(body["results"][1]["reason"], "Not allowed")
        self.assertTrue(self.a["is_deleted"])
        self.assertFalse(self.c.get("is_deleted"))
        # Same cleanup as single delete: original removed from storage, tag/mention notifications removed.
        self.assertEqual(self.deleted_objects, [self.a["storage_path"]])
        self.assertEqual([n["type"] for n in self.db.notifications.rows], ["like"])
        # Queued job cancelled, running job left alone.
        self.assertEqual(self.db.backfill_job_items.rows[0]["status"], "cancelled")
        self.assertEqual(self.db.backfill_job_items.rows[1]["status"], "running")

    def test_admin_and_moderator_delete_any(self):
        r = self.post([str(self.c["_id"])], "admin")
        self.assertEqual(r.json()["deleted"], 1)
        r = self.post([str(self.b["_id"])], "mod")
        self.assertEqual(r.json()["deleted"], 1)

    def test_per_item_failures(self):
        missing = str(ObjectId())
        r = self.post(["not-an-id", missing, str(self.gone["_id"]), str(self.a["_id"]), str(self.a["_id"])], "owner")
        body = r.json()
        self.assertEqual([x.get("reason", x["status"]) for x in body["results"]],
                         ["Invalid id", "Not found", "Already deleted", "deleted"])
        self.assertEqual(body["deleted_ids"], [str(self.a["_id"])])

    def test_cap_and_empty(self):
        r = self.post([str(ObjectId()) for _ in range(201)], "owner")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.post([str(ObjectId()) for _ in range(200)], "owner").status_code, 200)
        self.assertEqual(self.post([], "owner").status_code, 400)

    def test_build_registers_route_before_include(self):
        text = BUILT.read_text(encoding="utf-8")
        self.assertLess(text.index('@api_router.post("/media/bulk-delete")'), text.index(END))
        self.assertEqual(text.count('@api_router.post("/media/bulk-delete")'), 1)


if __name__ == "__main__":
    unittest.main()


H = {"x-test-user": "admin"}


class SoftDeleteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not BUILT.is_file():
            raise unittest.SkipTest("run python3 cloudflare_build.py --prepare-mongo-only first")

    def setUp(self):
        self.client, self.db, self.deleted_objects, self.users = _load()
        self.users["admin"] = {"_id": ObjectId(), "role": "admin"}

    def test_soft_delete_keeps_stored_files_and_restores(self):
        docs = [_media("a"), _media("a")]
        self.db.media.rows.extend(docs)
        ids = [str(d["_id"]) for d in docs]
        r = self.client.post("/api/admin/media/soft-delete", headers=H, json={"ids": ids, "batch": "b1"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["deleted"], 2)
        self.assertEqual(self.deleted_objects, [])
        self.assertTrue(all(d["is_deleted"] and d["deleted_restorable"] == "b1" for d in self.db.media.rows))
        again = self.client.post("/api/admin/media/soft-delete", headers=H, json={"ids": ids, "batch": "b2"}).json()
        self.assertEqual(again["deleted"], 0)
        r = self.client.post("/api/admin/media/soft-restore", headers=H, json={"batch": "b1"})
        self.assertEqual(r.json()["restored"], 2)
        self.assertTrue(all(not d["is_deleted"] and "deleted_restorable" not in d for d in self.db.media.rows))

    def test_restore_never_touches_other_deletions(self):
        gone = _media("a", is_deleted=True)
        self.db.media.rows.append(gone)
        r = self.client.post("/api/admin/media/soft-restore", headers=H, json={"ids": [str(gone["_id"])]}).json()
        self.assertEqual(r["restored"], 0)
        self.assertTrue(gone["is_deleted"])
