#!/usr/bin/env python3
"""MongoDB backup + restore rehearsal for KinkVault. Read-only on the source.

  export   : copy every collection of the source database to gzipped Extended JSON files
             plus manifest.json (collection counts and file sha256) under --out.
  restore  : load an export into a LOCAL throwaway database and compare counts.
  rehearse : export, then restore into a throwaway local database, then verify.

The source URL comes from the MONGO_URL environment variable or --url-file (a file only you
can read). It is never printed or logged. Restore refuses any host that is not localhost, so
it can never write to Atlas. Nothing here deletes data in the source.

  MONGO_URL=... python3 scripts/mongo_backup_rehearsal.py rehearse --db kinkvault \
      --local mongodb://127.0.0.1:27017 --out /workspace/kinkvault-backups
"""
import argparse
import datetime
import gzip
import hashlib
import json
import os
import pathlib
import sys
import urllib.parse

from bson import json_util
from pymongo import MongoClient

BATCH = 1000


def _source_url(args):
    if args.url_file:
        return pathlib.Path(args.url_file).read_text().strip()
    url = os.environ.get("MONGO_URL", "").strip()
    if not url:
        sys.exit("Set MONGO_URL or pass --url-file (the value is never printed).")
    return url


def _assert_local(url):
    host = urllib.parse.urlsplit(url).hostname or ""
    if url.startswith("mongodb+srv://") or host not in ("127.0.0.1", "localhost", "::1"):
        sys.exit("Restore target must be a local mongod (127.0.0.1/localhost). Refusing.")


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def export(url, dbname, out_root):
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = pathlib.Path(out_root) / f"{dbname}-{stamp}"
    out.mkdir(parents=True, exist_ok=False)
    os.chmod(out, 0o700)
    client = MongoClient(url, readPreference="secondaryPreferred", serverSelectionTimeoutMS=20000)
    db = client[dbname]
    manifest = {"database": dbname, "created_at": stamp, "collections": {}}
    for name in sorted(db.list_collection_names()):
        if name.startswith("system."):
            continue
        path = out / f"{name}.jsonl.gz"
        count = 0
        with gzip.open(path, "wt", encoding="utf-8") as fh:
            for doc in db[name].find({}, batch_size=BATCH):
                fh.write(json_util.dumps(doc, json_options=json_util.CANONICAL_JSON_OPTIONS) + "\n")
                count += 1
        os.chmod(path, 0o600)
        manifest["collections"][name] = {"count": count, "sha256": _sha(path)}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    client.close()
    total = sum(c["count"] for c in manifest["collections"].values())
    print(f"export ok: {len(manifest['collections'])} collections, {total} documents -> {out}")
    return out


def restore(folder, local_url, target_db=None):
    _assert_local(local_url)
    folder = pathlib.Path(folder)
    manifest = json.loads((folder / "manifest.json").read_text())
    target_db = target_db or f"kv_restore_{manifest['created_at'].lower()}"
    client = MongoClient(local_url, serverSelectionTimeoutMS=10000)
    if target_db in client.list_database_names():
        sys.exit(f"{target_db} already exists locally; pick another --target-db.")
    db = client[target_db]
    mismatches = []
    for name, meta in manifest["collections"].items():
        path = folder / f"{name}.jsonl.gz"
        if _sha(path) != meta["sha256"]:
            mismatches.append((name, "checksum"))
            continue
        batch = []
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            for line in fh:
                batch.append(json_util.loads(line))
                if len(batch) >= BATCH:
                    db[name].insert_many(batch, ordered=False)
                    batch = []
        if batch:
            db[name].insert_many(batch, ordered=False)
        got = db[name].count_documents({})
        if got != meta["count"]:
            mismatches.append((name, f"{got} != {meta['count']}"))
    client.close()
    status = "verified" if not mismatches else f"MISMATCH {mismatches}"
    print(f"restore {status}: {len(manifest['collections'])} collections into local {target_db}")
    return not mismatches


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["export", "restore", "rehearse"])
    ap.add_argument("--db", default=os.environ.get("DB_NAME", "kinkvault"))
    ap.add_argument("--url-file")
    ap.add_argument("--out", default="/workspace/kinkvault-backups")
    ap.add_argument("--folder")
    ap.add_argument("--local", default="mongodb://127.0.0.1:27017")
    ap.add_argument("--target-db")
    args = ap.parse_args()
    if args.mode == "restore":
        return 0 if restore(args.folder, args.local, args.target_db) else 1
    _assert_local(args.local) if args.mode == "rehearse" else None
    folder = export(_source_url(args), args.db, args.out)
    if args.mode == "rehearse":
        return 0 if restore(folder, args.local, args.target_db) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
