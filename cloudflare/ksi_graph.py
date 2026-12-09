"""KSI concept relationships: broader, narrower and co-occurring concepts for concept pages.

Pure helper. Co-occurrence counts come from media the concept page already shows (public,
not hidden, not deleted, no banned authors), so a private post never shapes the links.
"""
import math

MIN_SHARED = 2


def related_concepts(key, co_counts, totals, meta, parents=(), children=(), limit=8):
    """-> [{key, label, kind, relation, shared}] ordered broader, narrower, then related.

    Related concepts are ranked by shared items over the square root of the other
    concept's size, so a huge generic concept does not crowd out a specific one.
    """
    out, used = [], {key}
    for relation, keys in (("broader", parents), ("narrower", children)):
        for k in keys or ():
            if k in used or k not in meta:
                continue
            used.add(k)
            label, kind = meta[k]
            out.append({"key": k, "label": label, "kind": kind, "relation": relation, "shared": int(co_counts.get(k, 0))})
    scored = []
    for k, n in (co_counts or {}).items():
        if k in used or k not in meta or n < MIN_SHARED:
            continue
        total = max(int((totals or {}).get(k, n) or n), n, 1)
        scored.append((n / math.sqrt(total), n, k))
    scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
    for _score, n, k in scored:
        if len(out) >= limit:
            break
        label, kind = meta[k]
        out.append({"key": k, "label": label, "kind": kind, "relation": "related", "shared": int(n)})
        used.add(k)
    return out[:limit]
