#!/usr/bin/env python3
"""Offline-from-the-box comparison of the v1 and v2 semantic legs on the public library.

Embeds each query with the matching model (Workers AI REST), queries each Vectorize index
(v2 with the public/not-deleted filter), and scores the top 10 with a lexical-proxy graded
relevance: the share of the query's stemmed words found in the item's title, tags, category and
caption. nDCG is normalised against the best possible ordering of the whole public library.
Aggregates only. Needs CLOUDFLARE_API_TOKEN. Usage:
  python3 scripts/ksi_v2_compare.py --state <fill state json> --json out.json
"""
import argparse, json, math, os, re, statistics, sys, time
import requests

ACCOUNT = os.environ.get("CLOUDFLARE_ACCOUNT_ID") or "dfc9fcc2fd8feb14fe36496681b97198"
API = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}"
QUERIES = [
    "leather", "rubber", "rope bondage", "jockstrap", "pup hood", "boots", "military uniform", "firefighter",
    "locker room shower", "muscle worship", "red leather harness", "black latex suit", "guys in gear outdoors",
    "videos of rope bondage", "leather from last month", "sneakers and socks",
    "gas mask", "chastity cage", "handcuffs", "football gear", "skinhead boots and braces", "wrestling singlet",
    "motorcycle leather", "tied up in the woods", "sports gear", "cowboy boots", "neoprene wetsuit", "cuffs and collar",
    "bound and gagged", "uniform fetish", "gym locker", "bear in leather",
]
STOP = {"a", "an", "and", "the", "of", "in", "on", "with", "from", "for", "to", "guys", "videos", "photos", "last", "month", "week", "year", "this", "me", "show", "some"}
WORD = re.compile(r"[a-z0-9]+")


def stem(t):
    for suf in ("ings", "ing", "es", "s"):
        if len(t) > len(suf) + 2 and t.endswith(suf):
            return t[: -len(suf)]
    return t


def toks(text):
    return {stem(t) for t in WORD.findall((text or "").lower()) if t not in STOP and len(t) > 1}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("--json")
    args = ap.parse_args()
    H = {"Authorization": "Bearer " + os.environ["CLOUDFLARE_API_TOKEN"]}
    docs = json.load(open(args.state))["docs"]
    blobs = {i: toks(" ".join([str(d.get("title") or ""), " ".join(map(str, d.get("tags") or [])), str(d.get("category") or ""), str(d.get("ai_caption") or "")[:400]])) for i, d in docs.items()}
    out = {"queries": len(QUERIES), "library": len(docs), "v1": {}, "v2": {}}
    res = {"v1": {"ndcg": [], "p10": [], "n": [], "embed_ms": [], "vec_ms": []}, "v2": {"ndcg": [], "p10": [], "n": [], "embed_ms": [], "vec_ms": []}}
    for q in QUERIES:
        want = toks(q)
        if not want:
            continue
        gains = {i: len(want & b) / len(want) for i, b in blobs.items()}
        ideal = sorted(gains.values(), reverse=True)[:10]
        idcg = sum(g / math.log2(k + 2) for k, g in enumerate(ideal)) or 1.0
        for name, model, index, flt in (("v1", "bge-large-en-v1.5", "kinkvault-ksi-bge-v1", None), ("v2", "bge-m3", "kinkvault-ksi-bge-m3-v2", {"vis": "public", "deleted": 0})):
            t0 = time.perf_counter()
            e = requests.post(f"{API}/ai/run/@cf/baai/{model}", headers=H, json={"text": [q]}, timeout=60).json()
            vec = e["result"]["data"][0]
            t1 = time.perf_counter()
            body = {"vector": vec, "topK": 50, "returnMetadata": "none"}
            if flt:
                body["filter"] = flt
            m = requests.post(f"{API}/vectorize/v2/indexes/{index}/query", headers=H, json=body, timeout=60).json()
            t2 = time.perf_counter()
            best = {}
            for hit in m["result"]["matches"]:
                mid = hit["id"].split("#")[0]
                best[mid] = max(best.get(mid, -1), hit["score"])
            ranked = [mid for mid, _ in sorted(best.items(), key=lambda kv: -kv[1]) if mid in gains][:10]
            dcg = sum(gains[mid] / math.log2(k + 2) for k, mid in enumerate(ranked))
            r = res[name]
            r["ndcg"].append(dcg / idcg)
            r["p10"].append(sum(1 for mid in ranked if gains[mid] > 0) / max(1, len(ranked)) if ranked else 0.0)
            r["n"].append(len(ranked))
            r["embed_ms"].append((t1 - t0) * 1000)
            r["vec_ms"].append((t2 - t1) * 1000)
    for name, r in res.items():
        pc = lambda v, p: sorted(v)[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))]
        out[name] = {"ndcg_at_10": round(statistics.mean(r["ndcg"]), 3), "lexical_precision_at_10": round(statistics.mean(r["p10"]), 3),
                     "median_hits": statistics.median(r["n"]), "embed_ms_p50": int(pc(r["embed_ms"], 50)), "embed_ms_p95": int(pc(r["embed_ms"], 95)),
                     "vector_ms_p50": int(pc(r["vec_ms"], 50)), "vector_ms_p95": int(pc(r["vec_ms"], 95))}
    print(json.dumps(out, indent=1))
    if args.json:
        json.dump(out, open(args.json, "w"))


if __name__ == "__main__":
    main()
