#!/usr/bin/env python3
"""Resumable, rate-limited fill of the KSI bge-m3 v2 Vectorize index from the box.

Reads PUBLIC media from the site's own /api/media listing, builds the same passages the
backend uses (ksi_rank.prepare_passages), embeds them with Workers AI bge-m3 and upserts
"{media_id}#{n}" vectors with the small vis/deleted/author metadata.
Needs CLOUDFLARE_API_TOKEN in the environment (never printed). Spend is counted from the
neurons the API reports and the run stops before the hard cap.

  python3 scripts/ksi_v2_fill.py --state /workspace/kinkvault-notes/ksi/v2_fill_state.json
"""
import argparse, json, os, sys, time
import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cloudflare"))
import ksi_rank  # noqa: E402

ACCOUNT = os.environ.get("CLOUDFLARE_ACCOUNT_ID") or "dfc9fcc2fd8feb14fe36496681b97198"
API = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}"
USD_PER_NEURON = 0.011 / 1000.0
SITE = "https://kinkvault.online"


def load(path):
    try:
        with open(path) as fh:
            return json.load(fh)
    except Exception:
        return {"docs": {}, "crawl_skip": 0, "crawl_done": False, "done": [], "neurons": 0.0, "vectors": 0, "failed": {}}


def save(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(state, fh)
    os.replace(tmp, path)


def crawl(state, session, path, pause):
    while not state["crawl_done"]:
        skip = state["crawl_skip"]
        r = session.get(f"{SITE}/api/media", params={"limit": 100, "skip": skip, "sort": "recent"}, timeout=60)
        if r.status_code == 429:
            time.sleep(20); continue
        r.raise_for_status()
        rows = r.json()
        for m in rows:
            if m.get("id") and not m.get("is_private") and not m.get("hidden"):
                state["docs"][m["id"]] = {k: m.get(k) for k in ("title", "description", "ai_caption", "tags", "category", "author_id", "media_type", "is_private", "hidden")}
        state["crawl_skip"] = skip + len(rows)
        if len(rows) < 100:
            state["crawl_done"] = True
        save(path, state)
        print(f"crawl skip={state['crawl_skip']} docs={len(state['docs'])}", flush=True)
        time.sleep(pause)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("--cap-usd", type=float, default=1.0)
    ap.add_argument("--batch", type=int, default=16, help="documents per embed call")
    ap.add_argument("--pause", type=float, default=0.3)
    ap.add_argument("--limit", type=int, default=0, help="stop after this many documents (0 = all)")
    ap.add_argument("--crawl-only", action="store_true")
    args = ap.parse_args()
    token = os.environ["CLOUDFLARE_API_TOKEN"]
    state = load(args.state)
    web = requests.Session()
    web.headers["User-Agent"] = "kinkvault-ksi-v2-fill"
    crawl(state, web, args.state, args.pause)
    if args.crawl_only:
        return
    api = requests.Session()
    api.headers["Authorization"] = "Bearer " + token
    done = set(state["done"])
    todo = [i for i in sorted(state["docs"]) if i not in done]
    if args.limit:
        todo = todo[: args.limit]
    print(f"todo={len(todo)} done={len(done)} spent=${state['neurons'] * USD_PER_NEURON:.4f}", flush=True)
    for start in range(0, len(todo), args.batch):
        if state["neurons"] * USD_PER_NEURON >= args.cap_usd * 0.9:
            print("STOP: spend nearing hard cap", flush=True); break
        ids = todo[start:start + args.batch]
        flat, owner = [], []
        for mid in ids:
            doc = dict(state["docs"][mid])
            for n, passage in enumerate(ksi_rank.prepare_passages(doc, [], "")):
                flat.append(passage[:8000]); owner.append((mid, n))
        if not flat:
            state["done"].extend(ids); continue
        for attempt in range(5):
            r = api.post(f"{API}/ai/run/@cf/baai/bge-m3", json={"text": flat}, timeout=120)
            if r.status_code in (429, 500, 502, 503):
                time.sleep(5 * (attempt + 1)); continue
            break
        body = r.json() if r.content else {}
        if not r.ok or not body.get("success"):
            print("embed error", r.status_code, str(body.get("errors"))[:200], flush=True); break
        res = body["result"]
        vecs = res["data"]
        state["neurons"] += float((res.get("meta") or {}).get("neurons") or 0)
        if len(vecs) != len(flat) or any(len(v) != ksi_rank.V2_DIMENSIONS for v in vecs):
            print("bad embed shape", flush=True); break
        lines = []
        for (mid, n), vec in zip(owner, vecs):
            meta = ksi_rank.vector_metadata(state["docs"][mid])
            lines.append(json.dumps({"id": f"{mid}#{n}", "values": vec, "metadata": meta}))
        for attempt in range(5):
            u = api.post(f"{API}/vectorize/v2/indexes/{ksi_rank.V2_INDEX}/upsert", data=("\n".join(lines) + "\n").encode(),
                         headers={"Content-Type": "application/x-ndjson"}, timeout=120)
            if u.status_code in (429, 500, 502, 503):
                time.sleep(5 * (attempt + 1)); continue
            break
        if not u.ok:
            print("upsert error", u.status_code, u.text[:200], flush=True); break
        state["vectors"] += len(lines)
        state["done"].extend(ids)
        save(args.state, state)
        if (start // args.batch) % 10 == 0:
            print(f"docs={len(state['done'])}/{len(state['docs'])} vectors={state['vectors']} neurons={state['neurons']:.1f} spent=${state['neurons'] * USD_PER_NEURON:.4f}", flush=True)
        time.sleep(args.pause)
    save(args.state, state)
    print(f"FINAL docs={len(state['done'])}/{len(state['docs'])} vectors={state['vectors']} neurons={state['neurons']:.1f} spent=${state['neurons'] * USD_PER_NEURON:.4f}", flush=True)


if __name__ == "__main__":
    main()
