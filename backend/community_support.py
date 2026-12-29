"""Provider-independent, manually reconciled community funding.

Manual receipts and verified Stripe net receipts are recorded separately.
Payments are processed off-site. Calendar months use US Central
time; old monthly records are retained but never included in a new month.
"""
from datetime import datetime, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

if __package__:
    from . import community_stripe
else:
    import community_stripe

SETTINGS_ID = "community_funding"
DEFAULT_GOAL_CENTS = 8000
MAX_CENTS = 100_000_000
FUNDING_ZONE = ZoneInfo("America/Chicago")


def now_local():
    return datetime.now(timezone.utc).astimezone(FUNDING_ZONE)


def month_window(now):
    local = now.astimezone(FUNDING_ZONE)
    month = local.strftime("%Y-%m")
    next_year = local.year + (local.month == 12)
    next_month = local.month % 12 + 1
    reset = datetime(next_year, next_month, 1, tzinfo=FUNDING_ZONE)
    return month, reset, (reset.date() - local.date()).days


class FundingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    goal_cents: int = Field(strict=True, ge=100, le=MAX_CENTS)
    raised_cents: int = Field(strict=True, ge=0, le=MAX_CENTS)
    contribution_url: str = Field(default="", max_length=2048)

    @field_validator("contribution_url")
    @classmethod
    def validate_url(cls, value):
        value = value.strip()
        if not value:
            return ""
        if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value) or "\\" in value:
            raise ValueError("Enter a valid HTTPS contribution URL.")
        try:
            parsed = urlsplit(value)
            # Read port to reject malformed URLs.
            port = parsed.port
            if (parsed.scheme != "https" or not parsed.hostname or
                    parsed.username is not None or parsed.password is not None or
                    port not in (None, 443)):
                raise ValueError
        except ValueError:
            raise ValueError("Enter a valid HTTPS contribution URL.") from None
        return value


def funding_payload(document, now, stripe_cents=0):
    month, reset, days = month_window(now)
    document = document or {}
    manual_cents = (document.get("raised_by_month") or {}).get(month, 0)
    return {
        "month": month,
        "timezone": "America/Chicago",
        "reset_at": reset.isoformat(),
        "days_remaining": days,
        "goal_cents": document.get("goal_cents", DEFAULT_GOAL_CENTS),
        "raised_cents": max(0, manual_cents + stripe_cents),
        "manual_raised_cents": manual_cents,
        "stripe_raised_cents": stripe_cents,
        "stripe_mode": community_stripe.stripe_mode(),
        "currency": "USD",
        "contribution_url": document.get("contribution_url", ""),
    }


async def current_funding_payload(db):
    document = await db.site_settings.find_one({"_id": SETTINGS_ID})
    now = now_local()
    month, _, _ = month_window(now)
    stripe_cents = await community_stripe.stripe_month_total(db, month)
    return funding_payload(document, now, stripe_cents)


def install_routes(router, db, require_admin, get_current_user=None):
    if get_current_user is not None:
        community_stripe.install_routes(router, db, get_current_user, require_admin)
    @router.get("/community-funding")
    async def get_community_funding(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return await current_funding_payload(db)

    @router.put("/admin/community-funding")
    async def update_community_funding(req: FundingUpdate, response: Response,
                                       admin: dict = Depends(require_admin)):
        now = now_local()
        month, _, _ = month_window(now)
        if req.month != month:
            raise HTTPException(status_code=409, detail="The funding month has reset. Reload and update the new month's total.")
        await db.site_settings.update_one(
            {"_id": SETTINGS_ID},
            {"$set": {
                "goal_cents": req.goal_cents,
                "contribution_url": req.contribution_url,
                f"raised_by_month.{month}": req.raised_cents,
                "updated_at": now.astimezone(timezone.utc).isoformat(),
            }},
            upsert=True,
        )
        response.headers["Cache-Control"] = "no-store"
        return await current_funding_payload(db)
