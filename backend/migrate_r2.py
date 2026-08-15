"""One-time migration: copy every stored object from the Emergent Object Store
into Cloudflare R2 under the exact same key.

Usage (run manually once R2 creds are in /app/backend/.env):
    cd /app/backend && python migrate_r2.py

- Unions storage_path across db.media, db.avatars, db.thumbs, db.chat_files.
- Fetches bytes from the Emergent object store (X-Storage-Key via EMERGENT_LLM_KEY).
- Writes each to R2 under the same key.
- Skips keys already present in R2 (head_object) so it is resumable.
"""
import os
import sys

import boto3
import requests
from botocore.config import Config
from botocore.exceptions import ClientError
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv()

STORAGE_URL = "https://integrations.emergentagent.com/objstore/api/v1/storage"
EMERGENT_KEY = os.environ.get("EMERGENT_LLM_KEY")
BUCKET = os.environ["R2_BUCKET_NAME"]

_storage_key = None


def storage_key():
    global _storage_key
    if _storage_key:
        return _storage_key
    resp = requests.post(f"{STORAGE_URL}/init", json={"emergent_key": EMERGENT_KEY}, timeout=30)
    resp.raise_for_status()
    _storage_key = resp.json()["storage_key"]
    return _storage_key


def r2_client():
    return boto3.client(
        "s3",
        endpoint_url=os.environ["R2_ENDPOINT_URL"],
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )


def collect_keys(db):
    keys = set()
    for coll in ("media", "avatars", "thumbs", "chat_files"):
        for doc in db[coll].find({"storage_path": {"$exists": True, "$ne": None}}, {"storage_path": 1}):
            sp = doc.get("storage_path")
            if sp:
                keys.add(sp)
    return sorted(keys)


def exists_in_r2(client, key):
    try:
        client.head_object(Bucket=BUCKET, Key=key)
        return True
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


def fetch_bytes(key):
    resp = requests.get(
        f"{STORAGE_URL}/objects/{key}",
        headers={"X-Storage-Key": storage_key()},
        timeout=3600,
    )
    resp.raise_for_status()
    return resp.content, resp.headers.get("Content-Type", "application/octet-stream")


def main():
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    client = r2_client()
    keys = collect_keys(db)
    total = len(keys)
    print(f"Found {total} unique storage keys to migrate.")
    migrated = skipped = failed = 0
    for i, key in enumerate(keys, 1):
        try:
            if exists_in_r2(client, key):
                skipped += 1
                if i % 50 == 0:
                    print(f"[{i}/{total}] skipped (already in R2): {key}")
                continue
            data, ctype = fetch_bytes(key)
            client.put_object(Bucket=BUCKET, Key=key, Body=data, ContentType=ctype)
            migrated += 1
            print(f"[{i}/{total}] migrated {key} ({len(data)} bytes)")
        except Exception as e:
            failed += 1
            print(f"[{i}/{total}] FAILED {key}: {e}", file=sys.stderr)
    print(f"\nDone. migrated={migrated} skipped={skipped} failed={failed} total={total}")


if __name__ == "__main__":
    main()
