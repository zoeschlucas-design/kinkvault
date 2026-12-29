import copy
import hashlib
import hmac
import json
import os
import time
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from backend import community_stripe as stripe
from backend import community_support

ENV = {
    "KINKVAULT_STRIPE_SECRET_KEY": "sk_live_synthetic",
    "KINKVAULT_STRIPE_WEBHOOK_SECRET": "whsec_synthetic",
    "KINKVAULT_STRIPE_ACCOUNT_ID": "acct_synthetic",
}


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    async def to_list(self, length):
        return self.rows[:length]


class Payments:
    def __init__(self):
        self.rows = {}

    async def find_one(self, query):
        return copy.deepcopy(self.rows.get(query["_id"]))

    async def update_one(self, query, update, upsert=False):
        key = query["_id"]
        row = self.rows.get(key)
        if row is None and upsert:
            self.rows[key] = {"_id": key, **copy.deepcopy(update["$setOnInsert"])}
            return SimpleNamespace(upserted_id=key, matched_count=0)
        if "$setOnInsert" in update:
            return SimpleNamespace(upserted_id=None, matched_count=int(row is not None))
        if row and row["revision"] == query["revision"]:
            row.update(copy.deepcopy(update["$set"]))
            row["revision"] += update["$inc"]["revision"]
            return SimpleNamespace(upserted_id=None, matched_count=1)
        return SimpleNamespace(upserted_id=None, matched_count=0)

    def aggregate(self, pipeline):
        month = pipeline[0]["$match"]["month"]
        total = sum(row["net_cents"] for row in self.rows.values() if row["month"] == month)
        return Cursor([{"total": total}])


class Settings:
    async def find_one(self, query):
        return {"goal_cents": 8000, "raised_by_month": {"2026-12": 100}}


async def fake_user(request: Request):
    role = request.headers.get("x-role")
    if not role:
        raise HTTPException(401)
    return {"role": role, "_id": "uid"}


async def fake_admin(request: Request):
    user = await fake_user(request)
    if user["role"] != "admin":
        raise HTTPException(403)
    return user


class StripeIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, ENV, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.clock = patch.object(community_support, "now_local",
                                  return_value=datetime(2026, 12, 29, tzinfo=timezone.utc))
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.db = SimpleNamespace(community_funding_payments=Payments(), site_settings=Settings())
        self.charge = {
            "id": "ch_synthetic", "currency": "usd", "paid": True, "captured": True,
            "status": "succeeded", "created": int(datetime(2026, 12, 29, tzinfo=timezone.utc).timestamp()),
            "payment_intent": {"id": "pi_synthetic", "metadata": {"kv_funding": stripe.MARKER}},
            "balance_transaction": {"net": 471, "currency": "usd"}, "amount_refunded": 0,
            "disputed": False,
        }
        self.account = "acct_synthetic"
        self.charges_enabled = True
        self.refunds = []
        self.disputes = []
        self.calls = []
        testing = self

        async def fake_stripe(gateway, method, path, **kw):
            testing.calls.append((method, path, kw))
            if path == "/account":
                return {"id": testing.account, "charges_enabled": testing.charges_enabled}
            if path == "/checkout/sessions":
                return {"url": "https://checkout.stripe.com/c/pay/example"}
            if path == "/charges/ch_synthetic":
                return copy.deepcopy(testing.charge)
            if path == "/refunds":
                return {"data": copy.deepcopy(testing.refunds), "has_more": False}
            if path == "/disputes":
                return {"data": copy.deepcopy(testing.disputes), "has_more": False}
            raise AssertionError(path)

        self.gateway = patch.object(stripe.StripeGateway, "request", fake_stripe)
        self.gateway.start()
        self.addCleanup(self.gateway.stop)
        router = APIRouter(prefix="/api")
        community_support.install_routes(router, self.db, fake_admin, fake_user)
        app = FastAPI()
        app.include_router(router)
        self.client = TestClient(app)

    def checkout(self, amount=500, role="user", body=None):
        return self.client.post("/api/community-funding/checkout",
                                json=body or {"amount_cents": amount, "request_id": str(uuid4())},
                                headers={"x-role": role} if role else {})

    def event(self, kind="payment_intent.succeeded", obj=None, *, live=True, signature=None, timestamp=None):
        if obj is None:
            obj = {"metadata": {"kv_funding": stripe.MARKER}, "latest_charge": "ch_synthetic"}
        raw = json.dumps({"type": kind, "livemode": live, "data": {"object": obj}}).encode()
        t = int(time.time()) if timestamp is None else timestamp
        digest = hmac.new(ENV["KINKVAULT_STRIPE_WEBHOOK_SECRET"].encode(), str(t).encode()+b"."+raw, hashlib.sha256).hexdigest()
        return self.client.post("/api/community-funding/stripe/webhook", content=raw,
                                headers={"Stripe-Signature": signature or f"t={t},v1={digest}"})

    def funding(self):
        return self.client.get("/api/community-funding").json()

    def test_checkout_and_server_controlled_fields(self):
        res = self.checkout()
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["checkout_url"], "https://checkout.stripe.com/c/pay/example")
        method, path, kw = self.calls[-1]
        self.assertEqual((method, path), ("POST", "/checkout/sessions"))
        self.assertEqual(kw["fields"]["line_items[0][price_data][unit_amount]"], "500")
        self.assertEqual(kw["fields"]["payment_intent_data[metadata][kv_funding]"], stripe.MARKER)
        self.assertTrue(kw["fields"]["success_url"].startswith("https://kinkvault.online/support"))
        self.assertEqual(self.funding()["raised_cents"], 100)  # Creating checkout never credits funds.
        self.assertEqual(self.checkout(role=None).status_code, 401)
        for bad in (0, -1, 99, 100001, 2.5, "500", True):
            self.assertEqual(self.checkout(amount=bad).status_code, 422)

    def test_wrong_account_and_disabled_account(self):
        self.account = "acct_other"
        self.assertEqual(self.checkout().status_code, 503)
        self.assertEqual(self.event().status_code, 503)
        self.account = "acct_synthetic"
        self.charges_enabled = False
        self.assertEqual(self.checkout().status_code, 503)
        self.assertFalse(any(path == "/checkout/sessions" for _, path, _ in self.calls))

    def test_valid_webhook_refund_and_idempotency(self):
        self.assertEqual(self.event().status_code, 200)
        self.assertEqual(self.funding()["stripe_raised_cents"], 471)
        self.assertEqual(self.funding()["raised_cents"], 571)
        self.assertEqual(self.event().status_code, 200)
        self.assertEqual(len(self.db.community_funding_payments.rows), 1)
        self.assertEqual(self.funding()["raised_cents"], 571)
        self.charge["amount_refunded"] = 200
        self.refunds = [{"status": "succeeded", "balance_transaction": {"net": -200, "currency": "usd"}}]
        self.assertEqual(self.event("charge.refunded", {"id": "ch_synthetic"}).status_code, 200)
        self.assertEqual(self.funding()["raised_cents"], 371)
        # Replayed success reads the current charge/refunds, so it cannot undo the refund.
        self.assertEqual(self.event().status_code, 200)
        self.assertEqual(self.funding()["raised_cents"], 371)

    def test_disputes_and_reinstatement(self):
        self.assertEqual(self.event().status_code, 200)
        self.charge["disputed"] = True
        self.disputes = [{"status": "needs_response", "balance_transactions": [{"currency": "usd", "net": -500}]}]
        self.assertEqual(self.event("charge.dispute.created", {"charge": "ch_synthetic"}).status_code, 200)
        self.assertEqual(self.funding()["stripe_raised_cents"], -29)
        self.disputes = [{"status": "won", "balance_transactions": [
            {"currency": "usd", "net": -500}, {"currency": "usd", "net": 500}]}]
        self.assertEqual(self.event("charge.dispute.closed", {"charge": "ch_synthetic"}).status_code, 200)
        self.assertEqual(self.funding()["stripe_raised_cents"], 471)

    def test_bad_signature_stale_timestamp_unrelated_and_missing_balance(self):
        self.assertEqual(self.event(signature="t=1,v1=forged").status_code, 400)
        self.assertEqual(self.event(timestamp=int(time.time())-301).status_code, 400)
        self.assertEqual(self.event(obj={"metadata": {}, "latest_charge": "ch_synthetic"}).status_code, 200)
        self.charge["payment_intent"]["metadata"] = {}
        self.assertEqual(self.event("charge.refunded", {"id": "ch_synthetic"}).status_code, 200)
        self.charge["payment_intent"]["metadata"] = {"kv_funding": stripe.MARKER}
        self.charge["balance_transaction"] = None
        self.assertEqual(self.event().status_code, 503)
        self.assertFalse(self.db.community_funding_payments.rows)

    def test_test_mode_and_legacy_credentials_do_not_credit(self):
        with patch.dict(os.environ, {"KINKVAULT_STRIPE_SECRET_KEY": "sk_test_synthetic"}):
            self.assertEqual(self.checkout().status_code, 503)
            self.assertEqual(self.checkout(role="admin").status_code, 200)
            self.assertEqual(self.event(live=False).status_code, 200)
            self.assertFalse(self.db.community_funding_payments.rows)
            self.assertEqual(self.event(live=True).status_code, 400)
        with patch.dict(os.environ, {"KINKVAULT_STRIPE_SECRET_KEY": "", "STRIPE_SECRET_KEY": "sk_live_oldaccount"}):
            self.assertEqual(self.checkout().status_code, 503)
            self.assertEqual(self.funding()["stripe_mode"], "disabled")

    def test_admin_connection_status_before_webhook_secret(self):
        path = "/api/admin/community-funding/stripe/status"
        self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.client.get(path, headers={"x-role": "user"}).status_code, 403)
        with patch.dict(os.environ, {"KINKVAULT_STRIPE_WEBHOOK_SECRET": ""}):
            res = self.client.get(path, headers={"x-role": "admin"})
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.json()["account_matches"])
            self.assertTrue(res.json()["charges_enabled"])
            self.assertFalse(res.json()["ready"])
            self.assertFalse(res.json()["webhook_secret_configured"])
        live = self.client.get(path, headers={"x-role": "admin"}).json()
        self.assertTrue(live["ready"])
        self.assertNotIn("secret", live)
        self.assertNotIn("key", live)
        self.account = "acct_other"
        self.assertFalse(self.client.get(path, headers={"x-role": "admin"}).json()["account_matches"])

    def test_admin_reports_missing_and_invalid_binding_without_values(self):
        path = "/api/admin/community-funding/stripe/status"
        with patch.dict(os.environ, {
            "KINKVAULT_STRIPE_SECRET_KEY": "pk_live_wrong_type",
            "KINKVAULT_STRIPE_ACCOUNT_ID": "",
            "KINKVAULT_STRIPE_WEBHOOK_SECRET": "whsec_synthetic",
        }):
            res = self.client.get(path, headers={"x-role": "admin"})
            self.assertEqual(res.status_code, 200)
            data = res.json()
            self.assertFalse(data["configured"])
            self.assertEqual(data["bindings"], {
                "KINKVAULT_STRIPE_SECRET_KEY": "invalid_format",
                "KINKVAULT_STRIPE_ACCOUNT_ID": "missing",
                "KINKVAULT_STRIPE_WEBHOOK_SECRET": "valid",
            })
            self.assertNotIn("pk_live_wrong_type", res.text)
            self.assertNotIn("whsec_synthetic", res.text)
            self.assertEqual(self.funding()["stripe_mode"], "disabled")
            self.assertFalse(self.calls)

    def test_monthly_period_is_charge_time(self):
        self.charge["created"] = int(datetime(2026, 12, 1, 5, 59, tzinfo=timezone.utc).timestamp())
        self.assertEqual(self.event().status_code, 200)
        self.assertEqual(self.funding()["stripe_raised_cents"], 0)
        self.assertEqual(next(iter(self.db.community_funding_payments.rows.values()))["month"], "2026-11")

if __name__ == "__main__":
    unittest.main()
