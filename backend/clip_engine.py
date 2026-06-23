"""Local CLIP engine: image/text embeddings, zero-shot tagging & categorization.
Works on explicit content (no provider moderation). Lazy-loaded singleton."""
import threading
import logging
import numpy as np

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_state = {"model": None, "preprocess": None, "tokenizer": None,
          "tag_emb": None, "cat_emb": None}

# Curated kink/fetish + visual-attribute vocabulary (CLIP scores images against these).
TAG_VOCAB = [
    "leather", "latex", "rubber", "denim", "uniform", "military uniform", "sportswear",
    "gym", "locker room", "shower", "jockstrap", "underwear", "harness", "leather harness",
    "chains", "collar", "leather boots", "sneakers", "socks", "feet", "gloves", "mask",
    "leather hood", "bondage", "restraints", "rope bondage", "bdsm", "sling", "muscular man",
    "bear", "twink", "jock", "daddy", "beard", "hairy chest", "smooth body", "tattoos",
    "couple", "group", "solo", "kissing", "outdoor", "public", "bedroom", "leather pants",
    "cigar", "cap", "spanking", "flogging", "piercing",
]

CATEGORIES = [
    "Leather & Gear", "Latex & Rubber", "BDSM & Bondage", "Uniforms",
    "Sportswear & Gym", "Underwear & Jockstraps", "Outdoor & Public",
    "Bears & Daddies", "Twinks & Jocks", "Group", "Solo", "Feet & Socks",
]

# CLIP prompt templates improve zero-shot accuracy.
def _tag_prompt(t): return f"a photo of {t}"
def _cat_prompt(c): return f"a photo in the category of {c}"


def _ensure_loaded():
    if _state["model"] is not None:
        return
    with _lock:
        if _state["model"] is not None:
            return
        import torch
        import open_clip
        logger.info("Loading CLIP model (ViT-B-32)...")
        model, _, preprocess = open_clip.create_model_and_transforms(
            "ViT-B-32", pretrained="laion2b_s34b_b79k")
        model.eval()
        tokenizer = open_clip.get_tokenizer("ViT-B-32")
        with torch.no_grad():
            tag_tok = tokenizer([_tag_prompt(t) for t in TAG_VOCAB])
            tag_emb = model.encode_text(tag_tok)
            tag_emb /= tag_emb.norm(dim=-1, keepdim=True)
            cat_tok = tokenizer([_cat_prompt(c) for c in CATEGORIES])
            cat_emb = model.encode_text(cat_tok)
            cat_emb /= cat_emb.norm(dim=-1, keepdim=True)
        _state.update({"model": model, "preprocess": preprocess, "tokenizer": tokenizer,
                       "tag_emb": tag_emb.cpu().numpy(), "cat_emb": cat_emb.cpu().numpy()})
        logger.info("CLIP model ready.")


def embed_image(pil_image):
    _ensure_loaded()
    import torch
    img = pil_image.convert("RGB")
    with torch.no_grad():
        t = _state["preprocess"](img).unsqueeze(0)
        e = _state["model"].encode_image(t)
        e /= e.norm(dim=-1, keepdim=True)
    return e.cpu().numpy()[0].astype(np.float32)


def embed_text(text):
    _ensure_loaded()
    import torch
    with torch.no_grad():
        tok = _state["tokenizer"]([text])
        e = _state["model"].encode_text(tok)
        e /= e.norm(dim=-1, keepdim=True)
    return e.cpu().numpy()[0].astype(np.float32)


def analyze_image(pil_image, top_tags=6, tag_floor=0.20):
    """Return {embedding: list[float], tags: list[str], category: str}."""
    _ensure_loaded()
    emb = embed_image(pil_image)
    tag_sims = _state["tag_emb"] @ emb           # (N,)
    order = np.argsort(-tag_sims)
    best = float(tag_sims[order[0]]) if len(order) else 0.0
    tags = []
    for i in order[:top_tags]:
        s = float(tag_sims[i])
        if s >= tag_floor and s >= best - 0.06:
            tags.append(TAG_VOCAB[i])
    cat_sims = _state["cat_emb"] @ emb
    category = CATEGORIES[int(np.argmax(cat_sims))] if len(cat_sims) else None
    return {"embedding": emb.tolist(), "tags": tags, "category": category}


def cosine(qvec, matrix):
    """qvec: (D,) normalized; matrix: (N,D) normalized rows -> (N,) similarities."""
    return matrix @ qvec
