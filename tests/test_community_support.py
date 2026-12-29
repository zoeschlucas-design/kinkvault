import copy
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from backend import community_support as funding


class Settings:
    def __init__(self):
        self.row = None

    async def find_one(self, filter_):
        return copy.deepcopy(self.row)

    async def update_one(self, filter_, update, *, upsert):
        self.row = self.row or {"_id": filter_["_id"]}
        for key, value in update["$set"].items():
            target = self.row
            keys = key.split(".")
            for part in keys[:-1]:
                target = target.setdefault(part, {})
            target[keys[-1]] = value


class EmptyCursor:
    async def to_list(self, length):
        return []


class EmptyPayments:
    def aggregate(self, pipeline):
        return EmptyCursor()


class DB:
    def __init__(self):
        self.site_settings = Settings()
        self.community_funding_payments = EmptyPayments()


async def require_admin(request: Request):
    role = request.headers.get("x-test-role")
    if role is None:
        raise HTTPException(401)
    if role != "admin":
        raise HTTPException(403)
    return {"role": role}


class CommunityFundingTests(unittest.TestCase):
    def setUp(self):
        self.db = DB()
        router = APIRouter(prefix="/api")
        funding.install_routes(router, self.db, require_admin)
        app = FastAPI()
        app.include_router(router)
        self.client = TestClient(app)
        self.now = patch.object(funding, "now_local", return_value=datetime(2026, 12, 28, 18, tzinfo=timezone.utc))
        self.clock = self.now.start()
        self.addCleanup(self.now.stop)
        self.body = {"month": "2026-12", "goal_cents": 9000, "raised_cents": 3456,
                     "contribution_url": "https://example.com/checkout"}

    def get(self):
        return self.client.get("/api/community-funding")

    def put(self, body=None, role="admin"):
        return self.client.put("/api/admin/community-funding", json=body or self.body,
                               headers={"x-test-role": role} if role else {})

    def test_default_goal_and_countdown(self):
        res = self.get()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers["Cache-Control"], "no-store")
        self.assertEqual(res.json()["goal_cents"], 8000)
        self.assertEqual(res.json()["raised_cents"], 0)
        self.assertEqual(res.json()["days_remaining"], 4)
        self.assertEqual(res.json()["reset_at"], "2027-01-01T00:00:00-06:00")
        self.assertEqual(res.json()["contribution_url"], "")

    def test_admin_save_and_month_rollover(self):
        res = self.put()
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["goal_cents"], 9000)
        self.assertEqual(res.json()["raised_cents"], 3456)
        self.assertEqual(res.json()["contribution_url"], "https://example.com/checkout")
        self.assertNotIn("raised_by_month", self.get().json())
        self.clock.return_value = datetime(2027, 1, 1, 5, 59, tzinfo=timezone.utc)
        self.assertEqual(self.get().json()["month"], "2026-12")
        self.assertEqual(self.get().json()["days_remaining"], 1)
        self.clock.return_value = datetime(2027, 1, 1, 6, tzinfo=timezone.utc)
        january = self.get().json()
        self.assertEqual(january["month"], "2027-01")
        self.assertEqual(january["raised_cents"], 0)
        self.assertEqual(january["goal_cents"], 9000)
        self.assertEqual(january["days_remaining"], 31)
        self.assertEqual(january["contribution_url"], self.body["contribution_url"])
        self.assertEqual(self.put().status_code, 409)
        self.assertEqual(self.put({**self.body, "month": "2027-01", "raised_cents": 100}).status_code, 200)
        self.assertEqual(self.db.site_settings.row["raised_by_month"], {"2026-12": 3456, "2027-01": 100})

    def test_permission(self):
        for role, status in [(None, 401), ("user", 403), ("moderator", 403)]:
            with self.subTest(role=role):
                self.assertEqual(self.put(role=role).status_code, status)
        self.assertIsNone(self.db.site_settings.row)

    def test_validation(self):
        for fields in [{"goal_cents": 0}, {"raised_cents": -1}, {"raised_cents": 2.5},
                       {"goal_cents": "8000"}, {"goal_cents": True}, {"month": "2026-13"},
                       {"contribution_url": "javascript:alert(1)"}, {"contribution_url": "http://example.com"},
                       {"contribution_url": "https://name:secret@example.com"},
                       {"contribution_url": "https://example.com\\bad"}, {"contribution_url": "https://example.com:bad"},
                       {"unexpected": True}]:
            with self.subTest(fields=fields):
                self.assertEqual(self.put({**self.body, **fields}).status_code, 422)
        self.assertIsNone(self.db.site_settings.row)

    def test_clear_link_and_overfunding(self):
        res = self.put({**self.body, "contribution_url": "", "raised_cents": 12000})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["raised_cents"], 12000)
        self.assertEqual(res.json()["contribution_url"], "")

    def test_leap_calendar_and_dst(self):
        for instant, month, days, reset in [
            (datetime(2028, 2, 29, 18, tzinfo=timezone.utc), "2028-02", 1, "2028-03-01T00:00:00-06:00"),
            (datetime(2027, 3, 14, 18, tzinfo=timezone.utc), "2027-03", 18, "2027-04-01T00:00:00-05:00"),
            (datetime(2027, 11, 7, 18, tzinfo=timezone.utc), "2027-11", 24, "2027-12-01T00:00:00-06:00"),
        ]:
            with self.subTest(instant=instant):
                self.clock.return_value = instant
                res = self.get().json()
                self.assertEqual((res["month"], res["days_remaining"], res["reset_at"]), (month, days, reset))


if __name__ == "__main__":
    unittest.main()
