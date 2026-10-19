"""KSI — KinkVault Semantic Index (Phase 3a: accuracy-focused, shadow mode).

Turns content into evidence -> arbitrated concepts with confidence, state, roles and a
full "why" breakdown. AI is only ONE evidence source. Runs alongside the existing flat-tag
system; it does NOT touch production tags/search. Providers are pluggable (Gemini-backed
now, swappable for specialist detectors later) and every AI output records its provenance.
"""
import re
import math
import json
import logging
import threading
import time
from datetime import datetime, timezone

import numpy as np

import own_gemini

logger = logging.getLogger(__name__)

ONTOLOGY_VERSION = "4a.1"

# --- Seed ontology (representative, admin-extendable later). kind drives Concept DNA. ---
# key: (label, kind, parents[], synonyms[])
_SEED = {
    # materials (mutually exclusive as PRIMARY material)
    "leather": ("Leather", "material", [], ["leather"]),
    "rubber": ("Rubber", "material", [], ["rubber", "rubberised"]),
    "latex": ("Latex", "material", [], ["latex"]),
    "vinyl": ("Vinyl", "material", [], ["vinyl", "pvc"]),
    "denim": ("Denim", "material", [], ["denim", "jeans"]),
    "spandex": ("Spandex", "material", [], ["spandex", "lycra", "nylon"]),
    "textile": ("Textile", "material", [], ["cotton", "fabric", "cloth"]),
    "neoprene": ("Neoprene", "material", [], ["neoprene", "wetsuit"]),
    # footwear
    "footwear": ("Footwear", "footwear", [], ["footwear", "shoes"]),
    "boots": ("Boots", "footwear", ["footwear"], ["boots", "boot"]),
    "work_boots": ("Work Boots", "footwear", ["boots"], ["work boots", "workboots"]),
    "combat_boots": ("Combat Boots", "footwear", ["boots"], ["combat boots", "tactical boots"]),
    "engineer_boots": ("Engineer Boots", "footwear", ["boots"], ["engineer boots"]),
    "rubber_boots": ("Rubber Boots", "footwear", ["boots"], ["rubber boots", "wellies", "waders"]),
    "sneakers": ("Sneakers", "footwear", ["footwear"], ["sneakers", "trainers", "kicks"]),
    # attire / gear
    "attire": ("Attire", "attire", [], []),
    "harness": ("Harness", "attire", ["attire"], ["harness"]),
    "jockstrap": ("Jockstrap", "attire", ["attire"], ["jockstrap", "jock"]),
    "uniform": ("Uniform", "attire", ["attire"], ["uniform"]),
    "military_uniform": ("Military Uniform", "attire", ["uniform"], ["military", "camo", "camouflage"]),
    "sportswear": ("Sportswear", "attire", ["attire"], ["sportswear", "gym gear", "shorts"]),
    "suit": ("Suit", "attire", ["attire"], ["suit", "dress shirt", "necktie", "tie"]),
    "mask": ("Mask", "headwear", [], ["mask", "hood", "balaclava", "gas mask"]),
    "cap": ("Cap", "headwear", [], ["cap", "leather cap", "muir cap"]),
    "gloves": ("Gloves", "attire", ["attire"], ["gloves"]),
    # body / presentation
    "muscular": ("Muscular", "body", [], ["muscle", "muscular", "jacked", "beefy"]),
    "twink": ("Twink", "body", [], ["twink", "lean", "slim"]),
    "bear": ("Bear", "body", [], ["bear", "hairy", "burly"]),
    "tattooed": ("Tattooed", "body", [], ["tattoo", "tattooed", "inked"]),
    "solo": ("Solo", "presentation", [], ["solo", "single"]),
    "couple": ("Couple", "presentation", [], ["couple", "duo", "two men"]),
    "group": ("Group", "presentation", [], ["group", "orgy", "threesome"]),
    "full_body": ("Full Body", "presentation", [], ["full body", "full-length"]),
    # environment
    "industrial": ("Industrial", "environment", [], ["industrial", "warehouse", "factory"]),
    "dungeon": ("Dungeon", "environment", [], ["dungeon", "playroom"]),
    "gym": ("Gym", "environment", [], ["gym", "locker room"]),
    "outdoor": ("Outdoor", "environment", [], ["outdoor", "outside", "forest", "street"]),
    "bedroom": ("Bedroom", "environment", [], ["bedroom", "bed"]),
    "office": ("Office", "environment", [], ["office", "corporate"]),
    # actions
    "bondage": ("Bondage", "action", [], ["bondage", "tied", "restrained", "rope"]),
    "domination": ("Domination", "action", [], ["domination", "dominant", "power exchange"]),
    "wrestling": ("Wrestling", "action", [], ["wrestling", "grappling"]),
    # --- expanded seed (common gay kink/fetish vocabulary) ---
    # attire / gear
    "chaps": ("Chaps", "attire", ["attire"], ["chaps", "assless chaps"]),
    "collar": ("Collar", "attire", ["attire"], ["collar", "posture collar"]),
    "leash": ("Leash", "attire", ["attire"], ["leash", "lead"]),
    "cockring": ("Cock Ring", "attire", ["attire"], ["cock ring", "cockring"]),
    "chastity": ("Chastity", "attire", ["attire"], ["chastity", "chastity cage", "cage"]),
    "singlet": ("Singlet", "attire", ["sportswear"], ["singlet", "wrestling singlet"]),
    "underwear": ("Underwear", "attire", ["attire"], ["underwear", "briefs", "boxers", "undies"]),
    "socks": ("Socks", "attire", ["attire"], ["socks", "sports socks", "tube socks"]),
    "codpiece": ("Codpiece", "attire", ["attire"], ["codpiece"]),
    "puppy_hood": ("Puppy Hood", "headwear", [], ["puppy hood", "pup hood", "dog hood"]),
    # body / presentation
    "daddy": ("Daddy", "body", [], ["daddy", "older man", "dilf"]),
    "otter": ("Otter", "body", [], ["otter"]),
    "cub": ("Cub", "body", [], ["cub"]),
    "chub": ("Chub", "body", [], ["chub", "chubby", "chaser"]),
    "smooth": ("Smooth", "body", [], ["smooth", "shaved", "hairless"]),
    "uncut": ("Uncut", "body", [], ["uncut", "uncircumcised"]),
    "feet": ("Feet", "body", [], ["feet", "foot", "foot fetish", "soles"]),
    "pov": ("POV", "presentation", [], ["pov", "point of view", "selfie"]),
    "closeup": ("Close-up", "presentation", [], ["close-up", "closeup", "detail shot"]),
    # environment
    "locker_room": ("Locker Room", "environment", [], ["locker room", "changing room"]),
    "shower": ("Shower", "environment", [], ["shower", "showers"]),
    "public": ("Public", "environment", [], ["public", "cruising", "glory hole"]),
    "prison": ("Prison", "environment", [], ["prison", "jail", "cell"]),
    "medical": ("Medical", "environment", [], ["medical", "clinic", "exam room"]),
    # objects / furniture
    "sling": ("Sling", "object", [], ["sling", "sex sling"]),
    "restraints": ("Restraints", "object", [], ["restraints", "cuffs", "handcuffs", "shackles"]),
    # actions / play
    "puppy_play": ("Puppy Play", "action", [], ["puppy play", "pup play", "petplay"]),
    "watersports": ("Watersports", "action", [], ["watersports", "piss", "golden shower"]),
    "spanking": ("Spanking", "action", [], ["spanking", "paddling"]),
    "flogging": ("Flogging", "action", [], ["flogging", "whipping"]),
    "electro": ("Electro", "action", [], ["electro", "estim", "e-stim"]),
    "fisting": ("Fisting", "action", [], ["fisting", "fist"]),
    "edging": ("Edging", "action", [], ["edging", "tease and denial"]),
    "cbt": ("CBT", "action", [], ["cbt", "ball busting"]),
    "cigar": ("Cigar", "action", [], ["cigar", "smoking", "cigarette"]),
    "gagged": ("Gagged", "action", [], ["gagged", "gag", "ball gag", "muzzle"]),
}
# concepts within these kinds are treated as mutually-exclusive PRIMARY choices
_EXCLUSIVE_KINDS = {"material"}
# source reliability (configurable; behavior intentionally 0 for FACTUAL classification)
SOURCE_WEIGHTS = {
    "region": 1.15, "material": 1.10, "vision": 1.00, "ocr": 0.85,
    "filename": 0.70, "title": 0.70, "description": 0.60, "existing_tag": 0.40, "behavior": 0.0,
}
# state thresholds (configurable)
TH_CONFIRMED, TH_PROBABLE, TH_POSSIBLE = 0.80, 0.55, 0.35
# concept discovery: auto-approve a newly-seen concept once it has been observed on at
# least N distinct media with peak confidence >= threshold; otherwise it waits in review.
DISCOVERY_AUTO_MIN_COUNT = 3
DISCOVERY_AUTO_MIN_CONF = 0.82


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")
    return s[:40] or "concept"


def ensure_ontology(sync_db):
    """Idempotently seed/refresh the ontology collection."""
    col = sync_db.ksi_concepts
    for key, (label, kind, parents, syns) in _SEED.items():
        col.update_one({"_id": key}, {"$set": {
            "_id": key, "label": label, "kind": kind, "parents": parents,
            "synonyms": sorted(set([label.lower(), key.replace("_", " "), *syns])),
            "active": True, "ontology_version": ONTOLOGY_VERSION,
        }}, upsert=True)
    return col.count_documents({})


def _vocab(sync_db):
    """Return (syn->key map, concepts dict) from the ontology."""
    concepts, syn2key = {}, {}
    for c in sync_db.ksi_concepts.find({"active": True}):
        concepts[c["_id"]] = c
        for s in c.get("synonyms", []):
            syn2key[s.lower()] = c["_id"]
    return syn2key, concepts


# ---------------- Providers (pluggable; Gemini-backed now) ----------------
def _observe_with_gemini(pil_image, hint: str) -> dict:
    """VisionProvider: ONE structured pass returning grounded observations constrained
    to the ontology. Returns {} on refusal/parse-failure (=> UNKNOWN, not a fake tag)."""
    if not own_gemini.enabled() or pil_image is None:
        return {}
    vocab = ", ".join(sorted(k for k in _SEED))
    system = (
        "You are a precise visual evidence extractor for an adult gay men's kink/fetish "
        "archive (18+). Report ONLY what is clearly visible. Distinguish materials, worn vs "
        "held vs background, and the primary subject. Never invent attributes; if unsure, omit. "
        "Always return the requested JSON only."
    )
    prompt = (
        "Identify concepts visible in this media, choosing keys ONLY from this list: "
        f"[{vocab}].\n"
        f"Uploader hint (may be wrong): {hint[:200]}\n"
        "Return ONLY minified JSON: {\"observations\":[{\"key\":\"<one key>\",\"confidence\":0-1,"
        "\"role\":\"present|worn|held|attached|primary_subject|background|environment|action\","
        "\"kind\":\"material|footwear|attire|headwear|body|presentation|environment|action|object\","
        "\"region\":\"full|upper|lower|left|right\",\"contradicts\":[\"<key>\"]}],"
        "\"discovered\":[{\"label\":\"<short concept name, 1-3 words>\","
        "\"kind\":\"material|footwear|attire|headwear|body|presentation|environment|action|object\","
        "\"confidence\":0-1,\"role\":\"present|worn|held|background|environment|action\"}],"
        "\"notes\":\"one short line\"}\n"
        "In 'observations' use ONLY keys from the list above. In 'discovered' report clearly-visible "
        "kink/fetish concepts that are NOT already in that list (new gear, materials, play types, "
        "objects) so the archive can learn them — never duplicate a listed concept. "
        "Only include a concept if genuinely visible. Prefer fewer, correct items."
    )
    try:
        raw = own_gemini.generate_vision(system, prompt, [pil_image], True, "tagging")
        s = raw.strip()
        a, b = s.find("{"), s.rfind("}")
        return json.loads(s[a:b + 1]) if a >= 0 else {}
    except Exception as e:
        logger.warning(f"KSI observe failed: {e}")
        return {}


# ---------------- Evidence gathering ----------------
def _text_evidence(media, syn2key):
    """Cheap textual evidence from filename/title/description/existing tags."""
    ev = []
    blob_sources = [
        ("filename", (media.get("original_filename") or media.get("storage_path", "").split("/")[-1] or "")),
        ("title", media.get("title", "")),
        ("description", media.get("description", "")),
    ]
    for src, text in blob_sources:
        low = " " + re.sub(r"[_\-.]+", " ", (text or "").lower()) + " "
        for syn, key in syn2key.items():
            if f" {syn} " in low:
                ev.append({"concept_key": key, "source": src, "value": syn, "confidence": 0.6 if src != "filename" else 0.5})
    for t in (media.get("tags") or []):
        key = syn2key.get(str(t).lower())
        if key:
            ev.append({"concept_key": key, "source": "existing_tag", "value": t, "confidence": 0.45})
    return ev


def _vision_evidence(observations, concepts):
    ev = []
    for o in (observations.get("observations") or []):
        key = o.get("key")
        if key not in concepts:
            continue
        conf = float(o.get("confidence") or 0)
        src = "material" if o.get("kind") == "material" else ("region" if o.get("region") not in (None, "full") else "vision")
        ev.append({"concept_key": key, "source": src, "value": o.get("kind"), "confidence": max(0.0, min(conf, 1.0)),
                   "role": o.get("role") or "present", "region": o.get("region") or "full",
                   "contradicts": [c for c in (o.get("contradicts") or []) if c in concepts]})
    return ev


# ---------------- Arbitration ----------------
def _logistic(x):
    return 1.0 / (1.0 + math.exp(-x))


def arbitrate(evidence, concepts):
    """Combine evidence per concept -> {concept: {confidence, state, role, breakdown}}."""
    by_key = {}
    for e in evidence:
        by_key.setdefault(e["concept_key"], []).append(e)
    # contradiction map from vision + ontology exclusivity
    contradicted = {}
    for e in evidence:
        for c in e.get("contradicts", []) or []:
            contradicted.setdefault(c, 0.0)
            contradicted[c] += SOURCE_WEIGHTS.get(e["source"], 0.5) * e["confidence"]

    results = {}
    # ontology exclusivity within a kind: strongest wins, others get a contradiction penalty
    kind_best = {}
    for key, evs in by_key.items():
        kind = concepts[key]["kind"]
        if kind in _EXCLUSIVE_KINDS:
            strength = sum(SOURCE_WEIGHTS.get(e["source"], 0.5) * e["confidence"] for e in evs)
            if strength > kind_best.get(kind, (None, -1))[1]:
                kind_best[kind] = (key, strength)

    for key, evs in by_key.items():
        support = sum(SOURCE_WEIGHTS.get(e["source"], 0.5) * e["confidence"] for e in evs)
        sources = sorted(set(e["source"] for e in evs))
        agreement = len(sources)
        neg = contradicted.get(key, 0.0)
        kind = concepts[key]["kind"]
        if kind in _EXCLUSIVE_KINDS and kind_best.get(kind, (None,))[0] not in (None, key):
            neg += 0.6  # a stronger sibling material contradicts this one
        raw = support + 0.18 * agreement - 0.9 * neg - 0.8
        conf = round(_logistic(raw), 3)
        if neg > support and neg > 0.4:
            state = "CONTRADICTED"
        elif conf >= TH_CONFIRMED:
            state = "CONFIRMED"
        elif conf >= TH_PROBABLE:
            state = "PROBABLE"
        elif conf >= TH_POSSIBLE:
            state = "POSSIBLE"
        else:
            state = "UNKNOWN"
        role = next((e.get("role") for e in evs if e.get("role")), "present")
        results[key] = {
            "confidence": conf, "state": state, "role": role,
            "breakdown": {"support": round(support, 2), "contradiction": round(neg, 2),
                          "agreement": f"{agreement} source(s): {', '.join(sources)}",
                          "evidence": [{"source": e["source"], "confidence": e["confidence"],
                                        "value": e.get("value")} for e in evs]},
        }
    return results


def _concept_dna(results, concepts):
    dna = {}
    for key, r in results.items():
        if r["state"] in ("CONFIRMED", "PROBABLE", "POSSIBLE"):
            kind = concepts[key]["kind"]
            dna.setdefault(kind, {})[key] = r["confidence"]
    return dna


# ---------------- Concept discovery (the index learns new concepts) ----------------
def _rearbitrate(sync_db, media_id):
    """Recompute a media item's arbitrated concepts + Concept DNA from its ALREADY-STORED
    evidence (no new AI call). Used after a discovered concept is approved & promoted."""
    syn2key, concepts = _vocab(sync_db)
    evs = [e for e in sync_db.ksi_evidence.find({"media_id": media_id}) if e.get("concept_key") in concepts]
    results = arbitrate(evs, concepts)
    dna = _concept_dna(results, concepts)
    now = datetime.now(timezone.utc).isoformat()
    sync_db.ksi_content_concept.delete_many({"media_id": media_id})
    if results:
        sync_db.ksi_content_concept.insert_many([{
            "media_id": media_id, "concept_key": k, **v, "ontology_version": ONTOLOGY_VERSION,
            "updated_at": now} for k, v in results.items()])
    sync_db.ksi_content.update_one({"media_id": media_id}, {"$set": {
        "concept_dna": dna, "n_concepts": len(results),
        "n_confident": sum(1 for v in results.values() if v["state"] in ("CONFIRMED", "PROBABLE")),
        "updated_at": now}})


def approve_suggestion(sync_db, key, actor="auto"):
    """Promote a discovered concept into the live ontology and back-fill every media it was
    already seen on (from pending evidence) — then re-arbitrate those items. No AI re-run."""
    sug = sync_db.ksi_concept_suggestions.find_one({"_id": key})
    now = datetime.now(timezone.utc).isoformat()
    label = (sug or {}).get("label") or key.replace("_", " ").title()
    kind = (sug or {}).get("kind") or "other"
    sync_db.ksi_concepts.update_one({"_id": key}, {"$set": {
        "_id": key, "label": label, "kind": kind, "parents": [],
        "synonyms": sorted(set([label.lower(), key.replace("_", " ")] + (sug or {}).get("synonyms", []))),
        "active": True, "ontology_version": ONTOLOGY_VERSION,
        "discovered": True, "approved_by": actor, "approved_at": now}}, upsert=True)
    if sug:
        sync_db.ksi_concept_suggestions.update_one({"_id": key}, {"$set": {
            "status": "approved", "approved_by": actor, "approved_at": now}})
    media_ids = set()
    for p in sync_db.ksi_pending_evidence.find({"concept_key": key}):
        sync_db.ksi_evidence.update_one(
            {"media_id": p["media_id"], "concept_key": key, "source": "vision"},
            {"$set": {"media_id": p["media_id"], "concept_key": key, "source": "vision",
                      "value": p.get("kind"), "confidence": p.get("confidence", 0.6),
                      "role": p.get("role", "present"), "created_at": now,
                      "model": {"provider": "gemini", "name": "discovered", "version": ONTOLOGY_VERSION}}},
            upsert=True)
        media_ids.add(p["media_id"])
    sync_db.ksi_pending_evidence.delete_many({"concept_key": key})
    for mid in media_ids:
        try:
            _rearbitrate(sync_db, mid)
        except Exception as e:
            logger.warning(f"KSI re-arbitrate failed for {mid}: {e}")
    return {"key": key, "label": label, "kind": kind, "media_updated": len(media_ids), "actor": actor}


def reject_suggestion(sync_db, key, actor="admin"):
    """Dismiss a discovered concept and drop its pending evidence."""
    now = datetime.now(timezone.utc).isoformat()
    sync_db.ksi_concept_suggestions.update_one({"_id": key}, {"$set": {
        "status": "rejected", "rejected_by": actor, "rejected_at": now}})
    n = sync_db.ksi_pending_evidence.delete_many({"concept_key": key}).deleted_count
    return {"key": key, "dropped_evidence": n}


def _record_discovery(sync_db, media_id, discovered, concepts, syn2key):
    """Turn Gemini's 'discovered' (out-of-ontology) observations into pending evidence +
    concept suggestions. Auto-approves ones seen often & confidently; else queues for review."""
    auto = []
    now = datetime.now(timezone.utc).isoformat()
    for d in (discovered or []):
        label = (d.get("label") or "").strip()
        if not label:
            continue
        key = _slug(label)
        kind = (d.get("kind") or "other").strip().lower()
        conf = max(0.0, min(float(d.get("confidence") or 0), 1.0))
        role = d.get("role") or "present"
        # already known (or a synonym of a known concept)? skip — real reindex will map it.
        if key in concepts or label.lower() in syn2key:
            continue
        sync_db.ksi_pending_evidence.update_one(
            {"media_id": media_id, "concept_key": key},
            {"$set": {"media_id": media_id, "concept_key": key, "label": label,
                      "kind": kind, "confidence": conf, "role": role, "created_at": now}}, upsert=True)
        sug = sync_db.ksi_concept_suggestions.find_one({"_id": key})
        if sug and sug.get("status") == "rejected":
            continue  # respect an admin's earlier rejection
        samples = set((sug or {}).get("sample_media_ids", []))
        samples.add(media_id)
        maxc = max((sug or {}).get("max_confidence", 0), conf)
        status = (sug or {}).get("status", "pending")
        sync_db.ksi_concept_suggestions.update_one({"_id": key}, {
            "$set": {"label": label, "kind": kind, "count": len(samples),
                     "max_confidence": round(maxc, 3), "sample_media_ids": list(samples)[:50],
                     "status": status, "updated_at": now},
            "$setOnInsert": {"created_at": now}}, upsert=True)
        if status == "pending" and len(samples) >= DISCOVERY_AUTO_MIN_COUNT and maxc >= DISCOVERY_AUTO_MIN_CONF:
            approve_suggestion(sync_db, key, actor="auto")
            auto.append(key)
    return auto


# ---------------- Public: index one media item ----------------
def index_media(sync_db, media, pil_image):
    """Full Phase-3a index for one media doc. Writes ksi_content, ksi_evidence,
    ksi_content_concept (shadow; never edits the media doc's own tags)."""
    syn2key, concepts = _vocab(sync_db)
    media_id = str(media["_id"])
    now = datetime.now(timezone.utc).isoformat()

    evidence = _text_evidence(media, syn2key)
    hint = " ".join([media.get("title", ""), " ".join(media.get("tags") or [])])[:200]
    obs = _observe_with_gemini(pil_image, hint)
    evidence += _vision_evidence(obs, concepts)

    results = arbitrate(evidence, concepts)
    dna = _concept_dna(results, concepts)

    # persist evidence (replace prior for idempotent reindex)
    sync_db.ksi_evidence.delete_many({"media_id": media_id})
    if evidence:
        sync_db.ksi_evidence.insert_many([{**e, "media_id": media_id, "created_at": now,
                                           "model": {"provider": "gemini", "name": own_gemini.model_for("tagging"),
                                                     "version": ONTOLOGY_VERSION}} for e in evidence])
    sync_db.ksi_content_concept.delete_many({"media_id": media_id})
    if results:
        sync_db.ksi_content_concept.insert_many([{
            "media_id": media_id, "concept_key": k, **v, "ontology_version": ONTOLOGY_VERSION,
            "updated_at": now} for k, v in results.items()])

    # review triggers: refusal (no vision), contradictions, or nothing confident
    reasons = []
    if not obs:
        reasons.append("vision produced no observations (refusal/unsupported)")
    if any(v["state"] == "CONTRADICTED" for v in results.values()):
        reasons.append("evidence contradiction on one or more concepts")
    if not any(v["state"] in ("CONFIRMED", "PROBABLE") for v in results.values()):
        reasons.append("no concept reached PROBABLE confidence")
    status = "needs_review" if reasons else "indexed"

    sync_db.ksi_content.update_one({"media_id": media_id}, {"$set": {
        "media_id": media_id, "status": status, "concept_dna": dna,
        "notes": obs.get("notes", ""), "n_concepts": len(results),
        "n_confident": sum(1 for v in results.values() if v["state"] in ("CONFIRMED", "PROBABLE")),
        "model_versions": {"vision": own_gemini.model_for("tagging"), "ontology": ONTOLOGY_VERSION},
        "indexed_at": now}}, upsert=True)
    if reasons:
        sync_db.ksi_review_queue.update_one({"media_id": media_id}, {"$set": {
            "media_id": media_id, "reasons": reasons, "created_at": now, "resolved": False}}, upsert=True)
    else:
        sync_db.ksi_review_queue.delete_one({"media_id": media_id})

    # Concept discovery: record clearly-visible concepts that are NOT yet in the ontology
    # so the index keeps learning. High-frequency + high-confidence ones auto-approve.
    discovered = _record_discovery(sync_db, media_id, obs.get("discovered"), concepts, syn2key)

    # Phase 3b: store a semantic text embedding of the item for vector search.
    confident = [concepts[k]["label"] for k, v in results.items()
                 if v["state"] in ("CONFIRMED", "PROBABLE", "POSSIBLE")]
    semantic = " ".join([media.get("title", ""), media.get("description", ""),
                         obs.get("notes", ""), " ".join(confident),
                         " ".join(media.get("tags") or [])]).strip()
    vec = own_gemini.embed_text(semantic)
    if vec:
        sync_db.ksi_embeddings.update_one({"media_id": media_id, "scope": "content"}, {"$set": {
            "media_id": media_id, "scope": "content", "vector": vec, "dim": len(vec),
            "text": semantic[:600], "model": own_gemini.EMBED_MODEL, "created_at": now}}, upsert=True)
        VECTORS.upsert(media_id, vec)
    return {"status": status, "concepts": len(results), "dna": dna, "reasons": reasons,
            "discovered": discovered}


class _VectorIndex:
    """In-process cache of all content embeddings as one normalized float32 matrix.
    Full load once, then cheap delta refreshes (only vectors written since last sync)."""
    REFRESH_SECS = 60

    def __init__(self):
        self.lock = threading.Lock()
        self.ids, self.pos, self.mat = [], {}, None
        self.last_ts, self.synced_at = "", 0.0

    @staticmethod
    def _norm(v):
        a = np.asarray(v, dtype=np.float32)
        n = float(np.linalg.norm(a))
        return a / n if n else a

    def _ingest(self, docs):
        new_ids, new_rows = [], []
        for e in docs:
            vec = e.get("vector")
            if not vec:
                continue
            self.last_ts = max(self.last_ts, e.get("created_at") or "")
            row = self._norm(vec)
            mid = e["media_id"]
            if self.mat is not None and mid in self.pos and self.mat.shape[1] == row.shape[0]:
                self.mat[self.pos[mid]] = row
            elif self.mat is None or self.mat.shape[1] == row.shape[0]:
                new_ids.append(mid)
                new_rows.append(row)
        if new_rows:
            block = np.vstack(new_rows)
            self.mat = block if self.mat is None else np.vstack([self.mat, block])
            for mid in new_ids:
                self.pos[mid] = len(self.ids)
                self.ids.append(mid)

    def sync(self, sync_db, force=False):
        if not force and time.time() - self.synced_at < self.REFRESH_SECS:
            return
        with self.lock:
            if not force and time.time() - self.synced_at < self.REFRESH_SECS:
                return
            q = {"scope": "content"}
            if self.last_ts:
                q["created_at"] = {"$gte": self.last_ts}
            self._ingest(sync_db.ksi_embeddings.find(q, {"media_id": 1, "vector": 1, "created_at": 1}))
            self.synced_at = time.time()

    def upsert(self, media_id, vec):
        with self.lock:
            self._ingest([{"media_id": media_id, "vector": vec}])

    def similarities(self, sync_db, qvec):
        """-> {media_id: cosine} for every indexed item (one matrix-vector multiply)."""
        self.sync(sync_db)
        if self.mat is None or not qvec or len(qvec) != self.mat.shape[1]:
            return {}
        sims = self.mat @ self._norm(qvec)
        return dict(zip(self.ids, sims.tolist()))

    def vectors(self, sync_db, media_ids):
        self.sync(sync_db)
        return [self.mat[self.pos[m]] for m in media_ids if m in self.pos]


VECTORS = _VectorIndex()


def search(sync_db, query, limit=20):
    """Hybrid shadow search: semantic vector (in-Mongo cosine) + ontology-concept lexical
    boost. Returns ranked media_ids with an explainable 'why'. Read-only, shadow."""
    syn2key, concepts = _vocab(sync_db)
    qlow = " " + re.sub(r"[_\-.]+", " ", (query or "").lower()) + " "
    matched = sorted({key for syn, key in syn2key.items() if f" {syn} " in qlow})
    qvec = own_gemini.embed_text(query)

    # candidate concept-hit map
    concept_hits = {}
    if matched:
        for cc in sync_db.ksi_content_concept.find({"concept_key": {"$in": matched},
                                                     "state": {"$in": ["CONFIRMED", "PROBABLE", "POSSIBLE"]}}):
            concept_hits.setdefault(cc["media_id"], []).append((cc["concept_key"], cc.get("confidence", 0)))

    scored = {}
    if qvec:
        for mid, sim in VECTORS.similarities(sync_db, qvec).items():
            if sim > 0.15:
                scored[mid] = {"semantic": round(sim, 3), "concepts": []}
    for mid, hits in concept_hits.items():
        rec = scored.setdefault(mid, {"semantic": 0.0, "concepts": []})
        rec["concepts"] = [{"key": k, "confidence": c} for k, c in hits]

    ranked = []
    for mid, rec in scored.items():
        concept_boost = sum(0.25 * c["confidence"] for c in rec["concepts"])
        final = 0.7 * rec["semantic"] + concept_boost
        ranked.append((final, mid, rec))
    ranked.sort(reverse=True)
    return [{"media_id": mid, "score": round(f, 3), "semantic": rec["semantic"],
             "matched_concepts": rec["concepts"]} for f, mid, rec in ranked[:limit]], matched


def apply_correction(sync_db, media_id, concept_key, action, reason, actor):
    """Human correction: confirm/add -> CONFIRMED@1.0 (human evidence); remove -> CONTRADICTED.
    Appends to ksi_corrections (append-only history / future training data)."""
    now = datetime.now(timezone.utc).isoformat()
    prev = sync_db.ksi_content_concept.find_one({"media_id": media_id, "concept_key": concept_key})
    if action == "remove":
        new_state, new_conf = "CONTRADICTED", 0.0
    else:
        new_state, new_conf = "CONFIRMED", 1.0
    sync_db.ksi_content_concept.update_one(
        {"media_id": media_id, "concept_key": concept_key},
        {"$set": {"media_id": media_id, "concept_key": concept_key, "state": new_state,
                  "confidence": new_conf, "role": (prev or {}).get("role", "present"),
                  "human_verified": action != "remove", "updated_at": now,
                  "breakdown": {**((prev or {}).get("breakdown") or {}), "human": f"{action} by {actor}"}}},
        upsert=True)
    sync_db.ksi_evidence.update_one(
        {"media_id": media_id, "concept_key": concept_key, "source": "human"},
        {"$set": {"media_id": media_id, "concept_key": concept_key, "source": "human",
                  "value": action, "confidence": 1.0, "created_at": now,
                  "model": {"provider": "human", "name": actor, "version": ONTOLOGY_VERSION}}}, upsert=True)
    sync_db.ksi_corrections.insert_one({
        "media_id": media_id, "concept_key": concept_key,
        "from": {"state": (prev or {}).get("state"), "confidence": (prev or {}).get("confidence")},
        "to": {"state": new_state, "confidence": new_conf}, "action": action,
        "reason": reason, "source": actor, "ontology_version": ONTOLOGY_VERSION, "ts": now})
    return {"ok": True, "state": new_state}


def recommend(sync_db, liked_ids, saved_ids, seen_ids, limit=30):
    """User-interest vector (from KSI concepts of liked/saved media) + embedding
    centroid -> scored, diversified 'For You' with per-item reasons. Explainable."""
    weights = {}
    for mid in liked_ids:
        weights[mid] = 2.0
    for mid in saved_ids:
        weights[mid] = weights.get(mid, 0) + 3.0
    src_ids = list(weights)
    interest = {}
    for cc in sync_db.ksi_content_concept.find(
            {"media_id": {"$in": src_ids}, "state": {"$in": ["CONFIRMED", "PROBABLE", "POSSIBLE"]}}):
        w = weights.get(cc["media_id"], 1.0)
        interest[cc["concept_key"]] = interest.get(cc["concept_key"], 0) + w * cc.get("confidence", 0)
    mx = max(interest.values()) if interest else 1.0
    interest = {k: v / mx for k, v in interest.items()}
    vecs = VECTORS.vectors(sync_db, src_ids)
    sims = VECTORS.similarities(sync_db, np.mean(vecs, axis=0).tolist()) if vecs else {}
    exclude = set(map(str, src_ids)) | set(map(str, seen_ids))
    scored = []
    for c in sync_db.ksi_content.find({"status": {"$in": ["indexed", "needs_review"]}},
                                      {"media_id": 1, "concept_dna": 1}):
        mid = c["media_id"]
        if mid in exclude:
            continue
        cm, matched = 0.0, []
        for kind, concepts in (c.get("concept_dna") or {}).items():
            for ck, conf in concepts.items():
                if ck in interest:
                    cm += interest[ck] * conf
                    matched.append(ck)
        sem = float(sims.get(mid, 0.0))
        final = 0.55 * min(cm, 3) / 3 + 0.4 * sem + 0.05
        scored.append((final, mid, {"concept": round(cm, 2), "semantic": round(sem, 3),
                                    "matched": sorted(set(matched))[:5]}))
    scored.sort(reverse=True)
    out, cluster = [], {}
    for f, mid, rec in scored:
        top = rec["matched"][0] if rec["matched"] else "_"
        if cluster.get(top, 0) >= 3:  # diversity: cap per dominant concept
            continue
        cluster[top] = cluster.get(top, 0) + 1
        out.append({"media_id": mid, "score": round(f, 3), **rec})
        if len(out) >= limit:
            break
    top_interest = sorted(interest, key=interest.get, reverse=True)[:12]
    return out, top_interest

