"""Web Push (VAPID) delivery for KinkVault phone/desktop notifications."""
import asyncio
import json
import logging
import os
from datetime import datetime, timezone

from pywebpush import webpush, WebPushException

logger = logging.getLogger("push")

TITLES = {
    "message": "New message", "follow": "New follower", "like": "New like", "comment": "New comment",
    "reply": "New reply", "mention": "You were mentioned", "tag": "You were tagged", "reblog": "New reblog",
    "comment_like": "Comment liked", "new_post": "New post", "verification": "Verification update",
}


def _send(sub: dict, payload: dict):
    webpush(subscription_info={"endpoint": sub["endpoint"], "keys": sub["keys"]},
            data=json.dumps(payload), vapid_private_key=os.environ["VAPID_PRIVATE_KEY"],
            vapid_claims={"sub": os.environ["VAPID_SUBJECT"]}, ttl=3600)


async def push_to_users(db, user_ids, payload: dict):
    ids = list({u for u in user_ids if u})
    if not ids:
        return
    from bson import ObjectId
    import apns
    await apns.send(db, ids)
    recipients = [ObjectId(x) for x in ids if ObjectId.is_valid(x)]
    private_ids = {str(x) for x in await db.users.distinct("_id", {"_id": {"$in": recipients}, "discreet": True})}
    async for sub in db.push_subscriptions.find({"user_id": {"$in": ids}}):
        try:
            await asyncio.to_thread(_send, sub, {"title": "Update", "body": "New activity"} if sub["user_id"] in private_ids else payload)
        except WebPushException as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            if code in (404, 410):
                await db.push_subscriptions.delete_one({"_id": sub["_id"]})
            else:
                logger.warning(f"push failed {code}: {e}")
        except Exception as e:
            logger.warning(f"push error: {e}")


def payload_for(ntype: str, actor_username: str, text: str, media_id=None, conv_id=None) -> dict:
    url = f"/chat/{conv_id}" if conv_id else ("/chat" if ntype == "message" else f"/media/{media_id}" if media_id else
                                              f"/u/{actor_username}" if ntype == "follow" else "/")
    return {"title": TITLES.get(ntype, "KinkVault"), "body": f"@{actor_username} {text}".strip(),
            "url": url, "tag": f"{ntype}:{actor_username}:{media_id or ''}",
            "ts": datetime.now(timezone.utc).isoformat()}
