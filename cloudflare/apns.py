"""Optional production APNs transport. Tokens are bound to live device sessions."""
import logging
import os
import time
from datetime import datetime, timezone

import httpx
import jwt
from bson import ObjectId

_cached = ("", 0)


def configured():
    return all(os.getenv(k) for k in ("APNS_KEY_ID", "APNS_TEAM_ID", "APNS_PRIVATE_KEY"))


def authorization():
    global _cached
    now = int(time.time())
    if now - _cached[1] > 2400:
        token = jwt.encode({"iss": os.environ["APNS_TEAM_ID"], "iat": now},
                           os.environ["APNS_PRIVATE_KEY"].replace("\\n", "\n"), algorithm="ES256",
                           headers={"kid": os.environ["APNS_KEY_ID"]})
        _cached = (token, now)
    return _cached[0]


async def send(db, ids):
    if not configured():
        return
    query = {"user_id": {"$in": ids}, "expires": {"$gt": datetime.now(timezone.utc).replace(tzinfo=None)},
             "revoked": {"$ne": True}, "apns": {"$exists": True}}
    try:
        async with httpx.AsyncClient(http2=True, timeout=8) as client:
            async for session in db.device_sessions.find(query):
                uid = session["user_id"]
                user = await db.users.find_one({"_id": ObjectId(uid)})
                if not user or user.get("banned"):
                    continue
                count = await db.notifications.count_documents({"user_id": uid, "read": False})
                body = "New activity" if user.get("discreet", True) else f"You have {count} unread updates."
                headers = {"authorization": "bearer " + authorization(), "apns-push-type": "alert",
                           "apns-topic": "online.kinkvault.app", "apns-expiration": "0"}
                result = await client.post("https://api.push.apple.com/3/device/" + session["apns"],
                    headers=headers, json={"aps": {"alert": {"body": body}, "badge": count}})
                if result.status_code == 410 or (result.status_code == 400 and result.json().get("reason") == "BadDeviceToken"):
                    await db.device_sessions.update_one({"_id": session["_id"], "apns": session["apns"]},
                                                        {"$unset": {"apns": ""}})
                elif result.status_code != 200:
                    logging.warning("Apple push rejected with status %d", result.status_code)
    except Exception as error:
        logging.warning("Apple push unavailable (%s)", type(error).__name__)
