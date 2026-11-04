"""Stripe donations: one-time + monthly recurring, preset or custom amount.
Donations are gifts (not taxable goods), so no tax is applied — Stripe just
processes the payment. Amounts are validated server-side; the client never
sends raw Stripe amounts that bypass these bounds."""
import os
import logging
from datetime import datetime, timezone
from typing import Optional

import stripe
from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel, Field

logger = logging.getLogger("donations")
stripe.api_key = os.environ.get("STRIPE_SECRET_KEY") or "sk_test_emergent"
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")

PRESET_AMOUNTS = [5, 10, 25, 50, 100]
MIN_AMOUNT = 1
MAX_AMOUNT = 10000

DONOR_TIERS = [
    {"key": "legend", "min": 500},
    {"key": "champion", "min": 100},
    {"key": "patron", "min": 25},
    {"key": "supporter", "min": 5},
]

def _tier(total):
    total = float(total or 0)
    for t in DONOR_TIERS:
        if total >= t["min"]:
            return t["key"]
    return None

router = APIRouter(prefix="/api")
_db = None
_sync_db = None
_get_user = None


def init(db, sync_db=None, get_current_user=None):
    global _db, _sync_db, _get_user
    _db = db
    _sync_db = sync_db
    _get_user = get_current_user


class DonationRequest(BaseModel):
    amount: float = Field(..., gt=0)
    recurring: bool = False
    origin_url: str
    name: Optional[str] = Field(None, max_length=80)
    message: Optional[str] = Field(None, max_length=280)


@router.get("/donations/config")
async def donations_config():
    return {"presets": PRESET_AMOUNTS, "min": MIN_AMOUNT, "max": MAX_AMOUNT, "currency": "usd"}


@router.post("/donations/checkout")
async def create_donation_checkout(req: DonationRequest, request: Request):
    user = await _get_user(request)
    amount = round(float(req.amount), 2)
    if amount < MIN_AMOUNT or amount > MAX_AMOUNT:
        raise HTTPException(status_code=400, detail=f"Amount must be between ${MIN_AMOUNT} and ${MAX_AMOUNT}")
    cents = int(round(amount * 100))
    name = (req.name or "").strip()
    message = (req.message or "").strip()
    product_name = "Monthly support" if req.recurring else "Donation"
    price_data = {
        "currency": "usd",
        "unit_amount": cents,
        "product_data": {"name": f"KinkVault — {product_name}"},
    }
    if req.recurring:
        price_data["recurring"] = {"interval": "month"}
    uid = str(user["_id"])
    metadata = {"name": name[:80], "message": message[:280], "recurring": "1" if req.recurring else "0", "user_id": uid}
    try:
        session = stripe.checkout.Session.create(
            line_items=[{"price_data": price_data, "quantity": 1}],
            mode="subscription" if req.recurring else "payment",
            success_url=f"{req.origin_url}/donate/success?session_id={{CHECKOUT_SESSION_ID}}",
            cancel_url=f"{req.origin_url}/donate?cancelled=1",
            metadata=metadata,
            submit_type=None if req.recurring else "donate",
        )
    except stripe.error.StripeError as e:
        logger.error(f"donation checkout failed: {e}")
        raise HTTPException(status_code=502, detail="Could not start checkout — please retry")
    await _db.donations.insert_one({
        "session_id": session.id,
        "user_id": uid,
        "amount": amount,
        "currency": "usd",
        "recurring": req.recurring,
        "name": name,
        "message": message,
        "status": "initiated",
        "payment_status": "pending",
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    })
    return {"checkout_url": session.url, "session_id": session.id}


async def _credit_user(session_id: str):
    """Add this donation's amount to the user's lifetime total and refresh their badge tier."""
    rec = await _db.donations.find_one({"session_id": session_id})
    if not rec or not rec.get("user_id") or rec.get("credited"):
        return
    try:
        from bson import ObjectId
        res = await _db.users.find_one_and_update(
            {"_id": ObjectId(rec["user_id"])},
            {"$inc": {"donated_total": float(rec.get("amount", 0))}},
            return_document=True,
        )
        if res:
            await _db.users.update_one({"_id": res["_id"]}, {"$set": {"donor_tier": _tier(res.get("donated_total", 0))}})
        await _db.donations.update_one({"session_id": session_id}, {"$set": {"credited": True}})
    except Exception as e:
        logger.error(f"credit_user failed for {session_id}: {e}")


async def _mark_paid(session_id: str, subscription=None, payment_intent=None):
    await _db.donations.update_one(
        {"session_id": session_id, "payment_status": {"$ne": "paid"}},
        {"$set": {"status": "completed", "payment_status": "paid",
                  "stripe_subscription_id": subscription, "stripe_payment_intent_id": payment_intent,
                  "updated_at": datetime.now(timezone.utc)}},
    )
    await _credit_user(session_id)


@router.get("/donations/status/{session_id}")
async def donation_status(session_id: str):
    record = await _db.donations.find_one({"session_id": session_id})
    if not record:
        raise HTTPException(status_code=404, detail="Donation not found")
    if record.get("payment_status") != "paid":
        try:
            s = stripe.checkout.Session.retrieve(session_id)
            if s.payment_status == "paid" or s.status == "complete":
                await _mark_paid(session_id, s.subscription, s.payment_intent)
                record = await _db.donations.find_one({"session_id": session_id})
        except stripe.error.StripeError:
            pass
    return {"session_id": record["session_id"], "status": record["status"],
            "payment_status": record["payment_status"], "amount": record.get("amount"),
            "recurring": record.get("recurring", False)}


@router.get("/donations/recent")
async def recent_donations(limit: int = 20):
    """Public wall of supporters who left a name (amounts hidden)."""
    limit = max(1, min(limit, 50))
    rows = await _db.donations.find(
        {"payment_status": "paid", "name": {"$nin": ["", None]}},
        {"_id": 0, "name": 1, "message": 1, "recurring": 1, "created_at": 1, "user_id": 1},
    ).sort("created_at", -1).limit(limit).to_list(limit)
    from bson import ObjectId
    uids = list({r["user_id"] for r in rows if r.get("user_id") and ObjectId.is_valid(r["user_id"])})
    tier_by_uid = {}
    if uids:
        async for u in _db.users.find({"_id": {"$in": [ObjectId(i) for i in uids]}}, {"donated_total": 1}):
            tier_by_uid[str(u["_id"])] = _tier(u.get("donated_total", 0))
    out = []
    for r in rows:
        created = r.get("created_at")
        out.append({"name": r["name"], "message": r.get("message"), "recurring": r.get("recurring", False),
                    "donor_tier": tier_by_uid.get(r.get("user_id")),
                    "created_at": created.isoformat() if isinstance(created, datetime) else created})
    return out


@router.post("/stripe/webhook")
async def stripe_webhook(request: Request):
    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")
    try:
        event = stripe.Webhook.construct_event(payload, sig, STRIPE_WEBHOOK_SECRET)
    except (stripe.error.SignatureVerificationError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid signature")
    obj, t = event["data"]["object"], event["type"]
    if t == "checkout.session.completed":
        await _db.donations.update_one(
            {"session_id": obj["id"], "payment_status": {"$ne": "paid"}},
            {"$set": {"status": "completed", "payment_status": obj.get("payment_status", "paid"),
                      "stripe_subscription_id": obj.get("subscription"),
                      "stripe_payment_intent_id": obj.get("payment_intent"),
                      "updated_at": datetime.now(timezone.utc)}},
        )
        await _credit_user(obj["id"])
    elif t == "checkout.session.async_payment_succeeded":
        await _db.donations.update_one({"session_id": obj["id"]},
            {"$set": {"payment_status": "paid", "updated_at": datetime.now(timezone.utc)}})
        await _credit_user(obj["id"])
    elif t == "checkout.session.async_payment_failed":
        await _db.donations.update_one({"session_id": obj["id"]},
            {"$set": {"status": "failed", "payment_status": "failed", "updated_at": datetime.now(timezone.utc)}})
    elif t == "checkout.session.expired":
        await _db.donations.update_one({"session_id": obj["id"]},
            {"$set": {"status": "expired", "payment_status": "expired", "updated_at": datetime.now(timezone.utc)}})
    elif t == "charge.refunded":
        await _db.donations.update_one({"stripe_payment_intent_id": obj.get("payment_intent")},
            {"$set": {"status": "refunded", "payment_status": "refunded", "updated_at": datetime.now(timezone.utc)}})
    return {"status": "ok"}
