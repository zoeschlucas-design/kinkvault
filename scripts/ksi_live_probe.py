#!/usr/bin/env python3
"""Live KSI search probe: latency and a lexical relevance proxy, aggregates only.

Calls the public POST /api/ksi/search signed out (public results only). Prints counts,
percentiles and ratios. It never prints or stores query results, titles, ids or members.
Usage: python3 scripts/ksi_live_probe.py [--base https://kinkvault.online] [--json out.json]
"""
import argparse
import json
import re
import statistics
import sys
import time

import requests

QUERIES = [
    "leather", "rubber", "rope bondage", "jockstrap", "pup hood", "boots",
    "military uniform", "firefighter", "locker room shower", "muscle worship",
    "red leather harness", "black latex suit", "guys in gear outdoors",
    "videos of rope bondage", "leather from last month", "sneakers and socks",
]
# Phrases the startup warm does not cover, for first-seen latency.
EXTRA_QUERIES = [
    "gas mask", "chastity cage", "handcuffs", "football gear", "skinhead boots and braces", "wrestling singlet",
    "motorcycle leather", "tied up in the woods", "sports gear", "cowboy boots", "neoprene wetsuit", "cuffs and collar",
    "bound and gagged", "uniform fetish", "gym locker", "bear in leather",
]
STOP = {"a", "an", "and", "the", "of", "in", "on", "with", "from", "for", "to", "guys", "videos", "photos",
        "last", "month", "week", "year", "this", "me", "show", "some"}
WORD = re.compile(r"[a-z0-9]+")


def stem(tok):
    for suf in ("ings", "ing", "es", "s"):
        if len(tok) > len(suf) + 2 and tok.endswith(suf):
            return tok[: -len(suf)]
    return tok


def toks(text):
    return {stem(t) for t in WORD.findall((text or "").lower()) if t not in STOP and len(t) > 1}


def pct(values, p):
    if not values:
        return 0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(p / 100.0 * (len(ordered) - 1)))))
    return ordered[idx]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="https://kinkvault.online")
    ap.add_argument("--json")
    ap.add_argument("--set", choices=("core", "extra"), default="core", help="extra = phrases the startup warm does not cover")
    ap.add_argument("--passes", type=int, default=1, help="repeat the query set; pass 2+ hits the embedding cache")
    args = ap.parse_args()
    global QUERIES
    if args.set == "extra":
        QUERIES = EXTRA_QUERIES
    url = args.base.rstrip("/") + "/api/ksi/search"
    session = requests.Session()
    # The API rejects cross-site POSTs; send the site origin like the web app does.
    session.headers.update({"Origin": args.base.rstrip("/"), "User-Agent": "KinkVault-KSI-probe/1"})
    session.post(url, json={"query": "warmup"}, timeout=30)
    lat, hit10, zero, counts, statuses = [], [], 0, [], {}
    legs, per_pass = {}, []
    for q in QUERIES * max(1, args.passes):
        start = time.perf_counter()
        try:
            r = session.post(url, json={"query": q}, timeout=30)
            status = r.status_code
        except requests.RequestException:
            status = 0
        lat.append(int((time.perf_counter() - start) * 1000))
        statuses[status] = statuses.get(status, 0) + 1
        if status != 200:
            continue
        for part in (r.headers.get("Server-Timing") or "").split(","):
            name, _, dur = part.strip().partition(";dur=")
            if name and dur.replace(".", "", 1).isdigit():
                legs.setdefault(name, []).append(float(dur))
        items = (r.json() or {}).get("items") or []
        counts.append(len(items))
        if not items:
            zero += 1
            hit10.append(0.0)
            continue
        want = toks(q)
        good = 0
        for it in items[:10]:
            blob = " ".join([str(it.get("title") or ""), " ".join(map(str, it.get("tags") or [])),
                             str(it.get("category") or ""), str(it.get("ai_caption") or "")[:400]])
            if want & toks(blob):
                good += 1
        hit10.append(good / min(10, len(items)))
    n = len(QUERIES)
    for i in range(max(1, args.passes)):
        chunk = lat[i * n:(i + 1) * n]
        per_pass.append({"p50_ms": pct(chunk, 50), "p95_ms": pct(chunk, 95)})
    out = {
        "queries": len(QUERIES), "passes": per_pass, "statuses": statuses,
        "server_timing_p50": {k: pct(v, 50) for k, v in sorted(legs.items())},
        "server_timing_p95": {k: pct(v, 95) for k, v in sorted(legs.items())},
        "p50_ms": pct(lat, 50), "p95_ms": pct(lat, 95), "mean_ms": int(statistics.mean(lat)),
        "zero_result_queries": zero,
        "lexical_precision_at_10": round(statistics.mean(hit10), 3) if hit10 else 0,
        "median_results": statistics.median(counts) if counts else 0,
    }
    print(json.dumps(out))
    if args.json:
        with open(args.json, "w") as fh:
            json.dump(out, fh)
    return 0 if statuses.get(200) == len(QUERIES) * max(1, args.passes) else 1


if __name__ == "__main__":
    sys.exit(main())
