"""Offline KSI evaluation: relevance metrics and a local copy of the lexical + concept legs.

Pure Python. No database, no Workers AI, no Vectorize. The search path below calls the same
ksi_rank (and ksi_nl, when present) functions the production run_search uses, so a tuning
change in those modules moves these numbers. The vector leg and the reranker need Workers AI
and are measured live by scripts/ksi_live_probe.py (latency) instead.
"""
import math
import time

import ksi_rank

try:
    import ksi_nl
except Exception:  # older checkouts have no parser
    ksi_nl = None


def dcg(gains):
    return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(gains))


def ndcg_at_k(ranked, rel, k=10):
    gains = [rel.get(item, 0) for item in ranked[:k]]
    ideal = sorted((g for g in rel.values() if g > 0), reverse=True)[:k]
    best = dcg(ideal)
    return dcg(gains) / best if best else 0.0


def recall_at_k(ranked, rel, k=20):
    wanted = {item for item, g in rel.items() if g > 0}
    if not wanted:
        return 0.0
    return len(wanted & set(ranked[:k])) / len(wanted)


def mrr(ranked, rel):
    for i, item in enumerate(ranked):
        if rel.get(item, 0) >= 2:
            return 1.0 / (i + 1)
    return 0.0


def percentile(values, p):
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(p / 100.0 * (len(ordered) - 1)))))
    return ordered[idx]


class OfflineIndex:
    """Mirrors ksi_query._KeywordIndex and the concept leg over an in-memory corpus."""

    def __init__(self, corpus):
        self.records = {}
        self.docs = {}
        self.tokens = {}
        self.syn2key = {}
        self.concept_rows = {}
        for key, syns in (corpus.get("ontology") or {}).items():
            for syn in syns:
                self.syn2key[syn.lower()] = key
        for raw in corpus.get("docs") or []:
            rec = dict(raw)
            rec["_id"] = rec["id"]
            rec.setdefault("author_id", "a-" + rec["id"])
            rec["ai_caption"] = rec.get("caption", "")
            self.records[rec["id"]] = rec
            for key, conf in rec.get("concepts") or []:
                self.concept_rows.setdefault(key, []).append({"media_id": rec["id"], "concept_key": key, "confidence": conf})
            if not ksi_rank.content_visible(rec, (), ()):
                continue
            doc = {"id": rec["id"], "title": rec.get("title", ""), "tags": list(rec.get("tags") or []),
                   "category": rec.get("category", ""), "caption": rec.get("caption", "")[:240],
                   "author_id": rec["author_id"]}
            self.docs[rec["id"]] = doc
            blob = " ".join([doc["title"], doc["category"], doc["caption"], " ".join(doc["tags"])])
            for tok in ksi_rank.keyword_tokens(blob):
                bucket = self.tokens.setdefault(tok, [])
                if len(bucket) < 500:
                    bucket.append(rec["id"])

    def keyword_leg(self, query, limit=80):
        seen, known = [], set()
        lookup = ksi_rank.query_tokens(query) if hasattr(ksi_rank, "query_tokens") else ksi_rank.keyword_tokens(query)
        for tok in sorted(lookup) if hasattr(ksi_rank, "query_tokens") else lookup:
            for media_id in self.tokens.get(tok, ()):
                if media_id in known:
                    continue
                known.add(media_id)
                seen.append(media_id)
                if len(seen) >= 400:
                    break
        docs = [self.docs[m] for m in seen if m in self.docs]
        return ksi_rank.keyword_rank(query, docs)[:limit]

    def concept_leg(self, query):
        if hasattr(ksi_rank, "match_concepts"):
            matched = ksi_rank.match_concepts(self.syn2key, query)
        else:
            import re
            qlow = " " + re.sub(r"[_\-.]+", " ", (query or "").lower()) + " "
            matched = sorted({key for syn, key in self.syn2key.items() if syn and f" {syn} " in qlow})
        hits = {}
        for key in matched:
            for row in self.concept_rows.get(key, []):
                hits.setdefault(row["media_id"], []).append({"key": key, "confidence": row["confidence"]})
        if hasattr(ksi_rank, "concept_order"):
            return ksi_rank.concept_order(hits)
        return sorted(hits, key=lambda m: -max((i.get("confidence") or 0) for i in hits[m]))

    def search(self, query, now=None, limit=20):
        filters = None
        text = query
        if ksi_nl is not None:
            parsed = ksi_nl.parse(query, now)
            text, filters = parsed["query"], parsed["filters"]
        keyword_ids = self.keyword_leg(text) if text else []
        concept_ids = self.concept_leg(text) if text else []
        if not text and filters:
            keyword_ids = sorted((m for m in self.docs), key=lambda m: str(self.records[m].get("created_at") or ""), reverse=True)
        kwargs = {"limit": limit, "rerank": False}
        if filters:
            kwargs["filters"] = filters
        kept, _mode, _scores = ksi_rank.assemble_results([], keyword_ids, concept_ids, self.records, (), (), **kwargs)
        return kept


def evaluate(corpus, repeat=1):
    index = OfflineIndex(corpus)
    rows, lat, leaks = [], [], 0
    hidden = {d["id"] for d in corpus.get("docs") or [] if d.get("is_private") or d.get("hidden") or d.get("is_deleted")}
    for _ in range(max(1, repeat)):
        for case in corpus.get("queries") or []:
            start = time.perf_counter()
            ranked = index.search(case["q"], case.get("now"))
            lat.append((time.perf_counter() - start) * 1000)
            leaks += len(hidden & set(ranked))
            if _ == 0:
                rows.append({"q": case["q"], "nl": bool(case.get("now")),
                             "ndcg10": ndcg_at_k(ranked, case["rel"]), "recall20": recall_at_k(ranked, case["rel"]),
                             "mrr": mrr(ranked, case["rel"])})

    def agg(sel):
        if not sel:
            return {}
        return {k: round(sum(r[k] for r in sel) / len(sel), 3) for k in ("ndcg10", "recall20", "mrr")} | {"queries": len(sel)}
    return {
        "core": agg([r for r in rows if not r["nl"]]),
        "natural_language": agg([r for r in rows if r["nl"]]),
        "all": agg(rows),
        "privacy_leaks": leaks,
        "p50_ms": round(percentile(lat, 50), 3), "p95_ms": round(percentile(lat, 95), 3),
        "per_query": rows,
    }


def scaled_corpus(corpus, copies):
    """Repeat the corpus with new ids to time the lexical legs near production size."""
    docs = []
    for n in range(copies):
        for d in corpus["docs"]:
            c = dict(d)
            c["id"] = f"{d['id']}x{n}"
            docs.append(c)
    return {"ontology": corpus["ontology"], "docs": docs, "queries": [{"q": q["q"], "now": q.get("now"), "rel": {}} for q in corpus["queries"]]}
