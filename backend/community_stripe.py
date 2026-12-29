"""Stripe-hosted, one-time KinkVault contributions (new account only)."""
import hashlib
import hmac
import json
import os
import re
import time
from datetime import datetime, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

MARKER = "kinkvault-community-v1"
CANONICAL_SITE = "https://kinkvault.online"
STRIPE_API = "https://api.stripe.com/v1"
CENTRAL = ZoneInfo("America/Chicago")
WEBHOOK_EVENTS = {
    "payment_intent.succeeded", "charge.refunded", "refund.updated", "refund.failed",
    "charge.dispute.created", "charge.dispute.updated", "charge.dispute.closed",
    "charge.dispute.funds_withdrawn", "charge.dispute.funds_reinstated",
}


STRIPE_BINDINGS = {
    "KINKVAULT_STRIPE_SECRET_KEY": r"(?:sk|rk)_(?:live|test)_[A-Za-z0-9_]+",
    "KINKVAULT_STRIPE_WEBHOOK_SECRET": r"whsec_[A-Za-z0-9_]+",
    "KINKVAULT_STRIPE_ACCOUNT_ID": r"acct_[A-Za-z0-9]+",
}


def stripe_binding_status():
    """Admin-safe checks: return only a binding name and status, never its value."""
    checks = {}
    for name, pattern in STRIPE_BINDINGS.items():
        value = os.environ.get(name, "").strip()
        checks[name] = "missing" if not value else ("valid" if re.fullmatch(pattern, value) else "invalid_format")
    return checks


def stripe_config(require_webhook=True):
    checks = stripe_binding_status()
    required = ("KINKVAULT_STRIPE_SECRET_KEY", "KINKVAULT_STRIPE_ACCOUNT_ID")
    if require_webhook:
        required += ("KINKVAULT_STRIPE_WEBHOOK_SECRET",)
    if any(checks[name] != "valid" for name in required):
        return None
    key = os.environ["KINKVAULT_STRIPE_SECRET_KEY"].strip()
    secret = os.environ.get("KINKVAULT_STRIPE_WEBHOOK_SECRET", "").strip()
    account = os.environ["KINKVAULT_STRIPE_ACCOUNT_ID"].strip()
    return {"key": key, "secret": secret, "account": account, "live": "_live_" in key}


def stripe_mode():
    cfg = stripe_config()
    return ("live" if cfg["live"] else "test") if cfg else "disabled"


class StripeGateway:
    def __init__(self, cfg):
        self.cfg = cfg

    async def request(self, method, path, *, fields=None, params=None, idempotency=None):
        headers = {"Authorization": "Bearer " + self.cfg["key"]}
        if idempotency:
            headers["Idempotency-Key"] = idempotency
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
                r = await client.request(method, STRIPE_API + path, data=fields, params=params, headers=headers)
            r.raise_for_status()
            result = r.json()
            if not isinstance(result, dict):
                raise ValueError("invalid reply")
            return result
        except (httpx.HTTPError, ValueError):
            # Do not surface processor errors, secrets or customer data.
            raise HTTPException(503, "Stripe is temporarily unavailable. Please try again.") from None

    async def verify_account(self):
        account = await self.request("GET", "/account")
        if account.get("id") != self.cfg["account"]:
            raise HTTPException(503, "Stripe account configuration does not match the intended account.")
        return account

    async def list_all(self, path, params):
        result = []
        for _ in range(20):
            reply = await self.request("GET", path, params=params)
            rows = reply.get("data")
            if not isinstance(rows, list):
                raise HTTPException(503, "Stripe returned an incomplete payment record.")
            result.extend(rows)
            if not reply.get("has_more"):
                return result
            if not rows or not rows[-1].get("id"):
                break
            params = {**params, "starting_after": rows[-1]["id"]}
        raise HTTPException(503, "Stripe returned an incomplete payment record.")


class CheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount_cents: int = Field(strict=True, ge=100, le=100000)
    request_id: UUID


def verify_signature(raw, signature, secret, now=None):
    if len(raw) > 1024 * 1024 or len(signature) > 4096:
        return False
    fields = {}
    for part in signature.split(","):
        k, sep, v = part.partition("=")
        if sep:
            fields.setdefault(k.strip(), []).append(v.strip())
    try:
        stamp = int(fields["t"][0])
    except (KeyError, ValueError, IndexError):
        return False
    if abs((time.time() if now is None else now) - stamp) > 300:
        return False
    expected = hmac.new(secret.encode(), str(stamp).encode() + b"." + raw, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, digest) for digest in fields.get("v1", []))


def object_id(value, prefix):
    if isinstance(value, dict):
        value = value.get("id")
    return value if isinstance(value, str) and re.fullmatch(prefix + r"_[A-Za-z0-9]+", value) else None


def net_balance(transaction):
    if (not isinstance(transaction, dict) or transaction.get("currency") != "usd"
            or type(transaction.get("net")) is not int):
        raise HTTPException(503, "Payment balance details are not yet available.")
    return transaction["net"]


async def reconcile_charge(gateway, db, charge_id):
    """Store a single authoritative snapshot per charge; retry concurrent writes."""
    key = gateway.cfg["account"] + ":" + charge_id
    collection = db.community_funding_payments
    previous = await collection.find_one({"_id": key})
    charge = await gateway.request("GET", "/charges/" + charge_id, params={"expand[]": ["balance_transaction", "payment_intent"]})
    pi = charge.get("payment_intent")
    if not isinstance(pi, dict):
        pi_id = object_id(pi, "pi")
        if not pi_id:
            return
        pi = await gateway.request("GET", "/payment_intents/" + pi_id)
    if (pi.get("metadata") or {}).get("kv_funding") != MARKER:
        return  # Unrelated transactions from the merchant's account never count.
    if charge.get("id") != charge_id or charge.get("currency") != "usd":
        raise HTTPException(503, "Payment record could not be verified.")
    if not (charge.get("paid") and charge.get("captured") and charge.get("status") == "succeeded"):
        return
    net = net_balance(charge.get("balance_transaction"))
    if charge.get("amount_refunded", 0):
        refunds = await gateway.list_all("/refunds", {
            "charge": charge_id, "limit": 100, "expand[]": "data.balance_transaction",
        })
        for refund in refunds:
            if refund.get("status") == "succeeded":
                net += net_balance(refund.get("balance_transaction"))
            elif refund.get("status") in ("pending", "requires_action"):
                # Conservatively subtract pending refunds until Stripe finalizes them.
                if type(refund.get("amount")) is int:
                    net -= refund["amount"]
    if charge.get("disputed"):
        disputes = await gateway.list_all("/disputes", {"charge": charge_id, "limit": 100})
        if not disputes:
            raise HTTPException(503, "Payment dispute details are not yet available.")
        for dispute in disputes:
            transactions = dispute.get("balance_transactions") or []
            if transactions:
                net += sum(net_balance(txn) for txn in transactions)
            elif dispute.get("status") not in ("won", "warning_closed"):
                # Do not count funds a customer is actively disputing.
                net = min(0, net)
    try:
        month = datetime.fromtimestamp(charge["created"], tz=timezone.utc).astimezone(CENTRAL).strftime("%Y-%m")
    except (KeyError, ValueError, TypeError, OverflowError):
        raise HTTPException(503, "Payment timestamp could not be verified.") from None
    snapshot = {"month": month, "net_cents": net, "currency": "USD", "updated_at": datetime.now(timezone.utc)}
    if previous:
        revision = previous.get("revision", 0)
        result = await collection.update_one(
            {"_id": key, "revision": revision},
            {"$set": snapshot, "$inc": {"revision": 1}},
        )
        if not result.matched_count:
            raise HTTPException(503, "Concurrent payment update; retry required.")
    else:
        result = await collection.update_one(
            {"_id": key},
            {"$setOnInsert": {**snapshot, "revision": 1}},
            upsert=True,
        )
        if result.upserted_id is None:
            raise HTTPException(503, "Concurrent payment update; retry required.")


async def stripe_month_total(db, month):
    # Aggregation uses only internal verified net snapshots, never the public request.
    pipeline = [{"$match": {"month": month, "currency": "USD"}},
                {"$group": {"_id": None, "total": {"$sum": "$net_cents"}}}]
    rows = await db.community_funding_payments.aggregate(pipeline).to_list(length=1)
    return int(rows[0]["total"]) if rows else 0


def install_routes(router, db, get_current_user, require_admin):
    @router.get("/admin/community-funding/stripe/status")
    async def stripe_status(response: Response, admin: dict = Depends(require_admin)):
        response.headers["Cache-Control"] = "no-store"
        checks = stripe_binding_status()
        cfg = stripe_config(require_webhook=False)
        if not cfg:
            issues = "; ".join(f"{name}: {state.replace('_', ' ')}" for name, state in checks.items() if state != "valid")
            return {"configured": False, "ready": False, "bindings": checks,
                    "detail": "Backend Stripe configuration is not ready. " + issues + "."}
        gateway = StripeGateway(cfg)
        account = await gateway.request("GET", "/account")
        matches = account.get("id") == cfg["account"]
        enabled = account.get("charges_enabled") is True
        webhook_present = bool(re.fullmatch(r"whsec_[A-Za-z0-9_]+", cfg["secret"]))
        return {
            "configured": True,
            "bindings": checks,
            "account_id": cfg["account"],
            "account_matches": matches,
            "charges_enabled": enabled,
            "webhook_secret_configured": webhook_present,
            "mode": "live" if cfg["live"] else "test",
            "ready": matches and enabled and webhook_present,
        }

    @router.post("/community-funding/checkout")
    async def create_checkout(req: CheckoutRequest, response: Response, user: dict = Depends(get_current_user)):
        cfg = stripe_config()
        if not cfg or (not cfg["live"] and user.get("role") != "admin"):
            raise HTTPException(503, "Stripe contributions are not enabled.")
        gateway = StripeGateway(cfg)
        account = await gateway.verify_account()
        if account.get("charges_enabled") is not True:
            raise HTTPException(503, "The configured Stripe account cannot currently accept payments.")
        identity = str(user.get("_id", user.get("id", "")))
        idempotency = hashlib.sha256(f"{cfg['account']}:{identity}:{req.request_id}:{req.amount_cents}".encode()).hexdigest()
        fields = {
            "mode": "payment",
            "line_items[0][price_data][currency]": "usd",
            "line_items[0][price_data][product_data][name]": "KinkVault Community Support",
            "line_items[0][price_data][unit_amount]": str(req.amount_cents),
            "line_items[0][quantity]": "1",
            "metadata[kv_funding]": MARKER,
            "payment_intent_data[metadata][kv_funding]": MARKER,
            "success_url": CANONICAL_SITE + "/support?checkout=complete",
            "cancel_url": CANONICAL_SITE + "/support?checkout=cancelled",
        }
        session = await gateway.request("POST", "/checkout/sessions", fields=fields, idempotency=idempotency)
        url = session.get("url", "")
        if not isinstance(url, str) or not re.fullmatch(r"https://checkout\.stripe\.com/[^\s]+", url):
            raise HTTPException(503, "Stripe checkout could not be created.")
        response.headers["Cache-Control"] = "no-store"
        return {"checkout_url": url}

    @router.post("/community-funding/stripe/webhook")
    async def stripe_webhook(request: Request, response: Response):
        cfg = stripe_config()
        if not cfg:
            raise HTTPException(503, "Stripe contributions are not configured.")
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 1024 * 1024:
                raise HTTPException(413, "Payment event is too large.")
        raw = bytes(raw)
        if not verify_signature(raw, request.headers.get("Stripe-Signature", ""), cfg["secret"]):
            raise HTTPException(400, "Invalid Stripe signature.")
        try:
            event = json.loads(raw)
            if not isinstance(event, dict):
                raise ValueError
        except (ValueError, UnicodeError):
            raise HTTPException(400, "Invalid Stripe event.") from None
        if event.get("livemode") is not cfg["live"] or (event.get("account") and event["account"] != cfg["account"]):
            raise HTTPException(400, "Stripe event does not match the configured account or mode.")
        response.headers["Cache-Control"] = "no-store"
        kind = event.get("type")
        if kind not in WEBHOOK_EVENTS or not cfg["live"]:
            # The sandbox can test signature delivery, but its payments never affect funding.
            return {"received": True}
        gateway = StripeGateway(cfg)
        await gateway.verify_account()
        obj = (event.get("data") or {}).get("object") or {}
        if kind == "payment_intent.succeeded":
            if (obj.get("metadata") or {}).get("kv_funding") != MARKER:
                return {"received": True}
            charge_id = object_id(obj.get("latest_charge"), "ch")
            if not charge_id:
                raise HTTPException(503, "Payment details are not yet available.")
        elif kind == "charge.refunded":
            charge_id = object_id(obj.get("id"), "ch")
        else:
            charge_id = object_id(obj.get("charge"), "ch")
        if not charge_id:
            raise HTTPException(400, "Invalid payment event.")
        await reconcile_charge(gateway, db, charge_id)
        return {"received": True}
