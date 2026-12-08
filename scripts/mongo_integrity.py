"""Report bounded MongoDB integrity findings without printing member data."""
import argparse
from collections import Counter
import json
import os

from bson import ObjectId
from pymongo import MongoClient
from pymongo.errors import PyMongoError


def sample(collection, fields, limit):
    with collection.find({}, {field: 1 for field in fields}).sort("_id", -1).limit(limit) as cursor:
        return list(cursor)


def existing_ids(collection, values):
    ids = {ObjectId(value) for value in values if ObjectId.is_valid(value)}
    if not ids:
        return set()
    with collection.find({"_id": {"$in": list(ids)}}, {"_id": 1}) as cursor:
        return {str(document["_id"]) for document in cursor}


def check_integrity(database, limit):
    report = {}
    for name in ("likes", "comments"):
        rows = sample(database[name], ("user_id", "media_id"), limit)
        counts = Counter()
        counts["sampled"] = len(rows)
        for field, target in (("user_id", "users"), ("media_id", "media")):
            values = [row.get(field) for row in rows]
            found = existing_ids(database[target], values)
            counts[f"invalid_{field}"] = sum(not ObjectId.is_valid(value) for value in values)
            counts[f"missing_{target}"] = sum(
                ObjectId.is_valid(value) and str(ObjectId(value)) not in found for value in values
            )
        if name == "likes":
            pairs = Counter(
                (str(ObjectId(row["user_id"])), str(ObjectId(row["media_id"])))
                for row in rows
                if ObjectId.is_valid(row.get("user_id")) and ObjectId.is_valid(row.get("media_id"))
            )
            counts["duplicate_pairs_in_sample"] = sum(count - 1 for count in pairs.values())
        report[name] = dict(counts)

    rows = sample(database.media, ("media_type", "storage_path", "assets"), limit)
    missing_storage = 0
    for row in rows:
        assets = row.get("assets")
        has_asset_path = isinstance(assets, list) and any(
            isinstance(asset, dict) and isinstance(asset.get("storage_path"), str) and asset["storage_path"]
            for asset in assets
        )
        if not has_asset_path and not (isinstance(row.get("storage_path"), str) and row["storage_path"]):
            missing_storage += 1
    report["media"] = {
        "sampled": len(rows),
        "missing_storage_reference": missing_storage,
        "invalid_media_type": sum(row.get("media_type") not in ("image", "video", "audio") for row in rows),
    }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=250, help="Records sampled per collection, 1 to 1000")
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000")
    uri, database = os.environ.get("MONGO_URL"), os.environ.get("DB_NAME")
    if not uri or not database:
        parser.error("Set MONGO_URL and DB_NAME in the runner environment")
    try:
        with MongoClient(uri, connectTimeoutMS=5000, serverSelectionTimeoutMS=5000, timeoutMS=10000) as client:
            client.admin.command("ping")
            report = check_integrity(client[database], args.limit)
    except (PyMongoError, ValueError) as error:
        print(json.dumps({"error": type(error).__name__}))
        return 2
    print(json.dumps(report, sort_keys=True))
    return int(any(value for counts in report.values() for key, value in counts.items() if key != "sampled"))


if __name__ == "__main__":
    raise SystemExit(main())
