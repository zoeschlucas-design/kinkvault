"""Per-member KSI recommendation controls: pause personalization and "show less like this".

Pure helpers. The document lives in the ksi_prefs collection keyed by the member id and is
only ever read for that member, so it never reaches another account or a shared cache.
"""
from datetime import datetime, timezone

MAX_HIDDEN = 500
MAX_LESS = 50
DROP_AT = 2.0  # a concept the member said "less" to twice is left out of For You


def normalize(doc):
    doc = doc if isinstance(doc, dict) else {}
    less = {}
    for key, weight in (doc.get("less") or {}).items():
        try:
            w = float(weight)
        except (TypeError, ValueError):
            continue
        if isinstance(key, str) and key and w > 0:
            less[key[:80]] = min(w, 10.0)
    hidden = [str(h)[:64] for h in (doc.get("hidden") or []) if h][-MAX_HIDDEN:]
    return {"paused": bool(doc.get("paused")), "less": less, "hidden": hidden,
            "updated_at": str(doc.get("updated_at") or "")}


def _stamp(prefs):
    prefs["updated_at"] = datetime.now(timezone.utc).isoformat()
    return prefs


def update(doc, paused=None, reset=False):
    prefs = normalize(doc)
    if reset:
        prefs["less"], prefs["hidden"] = {}, []
    if paused is not None:
        prefs["paused"] = bool(paused)
    return _stamp(prefs)


def add_less(doc, media_id, concept_keys):
    prefs = normalize(doc)
    media_id = str(media_id or "")[:64]
    if media_id and media_id not in prefs["hidden"]:
        prefs["hidden"] = (prefs["hidden"] + [media_id])[-MAX_HIDDEN:]
    for key in list(dict.fromkeys(k for k in (concept_keys or []) if isinstance(k, str) and k))[:3]:
        prefs["less"][key[:80]] = min(prefs["less"].get(key[:80], 0.0) + 1.0, 10.0)
    if len(prefs["less"]) > MAX_LESS:
        keep = sorted(prefs["less"].items(), key=lambda kv: -kv[1])[:MAX_LESS]
        prefs["less"] = dict(keep)
    return _stamp(prefs)


def version(prefs):
    return prefs.get("updated_at") or "0"


def apply(recs, prefs):
    """Drop hidden items and concepts said "less" to twice; demote single "less" matches."""
    hidden = set(prefs.get("hidden") or ())
    less = prefs.get("less") or {}
    keep, demoted = [], []
    for rec in recs or []:
        if not isinstance(rec, dict) or str(rec.get("media_id")) in hidden:
            continue
        penalty = sum(less.get(k, 0.0) for k in (rec.get("matched") or []))
        if penalty >= DROP_AT:
            continue
        (demoted if penalty > 0 else keep).append(rec)
    return keep + demoted


def interest(keys, prefs):
    less = prefs.get("less") or {}
    return [k for k in (keys or []) if not (isinstance(k, str) and less.get(k, 0.0) >= DROP_AT)]


def public_view(doc):
    prefs = normalize(doc)
    return {"paused": prefs["paused"], "less_concepts": sorted(prefs["less"], key=lambda k: -prefs["less"][k])[:20],
            "hidden_count": len(prefs["hidden"])}
