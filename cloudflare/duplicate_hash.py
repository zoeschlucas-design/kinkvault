"""Duplicate detection helpers (KV-013): exact and perceptual hashes, grouping, keeper choice.

Pure functions with no database or storage access, so they are easy to test. Nothing here
deletes anything. Exact copies share a SHA-256 of the file bytes. Near copies share a
perceptual hash within a small Hamming distance. Two hashes are stored per image:
pHash (DCT, survives recompression and resizing) and dHash (gradients, a cheap cross-check).
Videos store the pHash of three sampled frames.
"""
import io
from datetime import datetime

VERSION = 1
HASH_BITS = 64
DEFAULT_THRESHOLD = 6        # max Hamming distance on pHash (about 90% similar)
MAX_THRESHOLD = 12
DHASH_SLACK = 6              # dHash may differ by this much more than pHash and still confirm
VIDEO_FRAMES = (0.2, 0.5, 0.8)
DURATION_TOLERANCE = 0.15    # videos whose lengths differ by more than 15% are not copies
MAX_PIXELS = 100_000_000
MAX_BUCKET = 400             # this many posts with one identical hash are blank or flat frames; skip them


def hex_to_int(value):
    return int(value, 16)


def int_to_hex(value):
    return format(value, "016x")


def hamming(a, b):
    return bin(a ^ b).count("1")


def similarity(distance):
    return round(100.0 * (1 - distance / HASH_BITS), 1)


def _flatten(im):
    from PIL import Image
    if im.mode in ("RGBA", "LA", "P"):
        rgba = im.convert("RGBA")
        base = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        base.alpha_composite(rgba)
        return base.convert("L")
    return im.convert("L")


def _dct_matrix(n=32):
    import numpy as np
    k = np.arange(n)[:, None]
    i = np.arange(n)[None, :]
    m = np.cos(np.pi * (2 * i + 1) * k / (2 * n))
    m[0] *= 1 / np.sqrt(2)
    return m * np.sqrt(2 / n)


_DCT = None


def image_hashes(im):
    """(phash, dhash) as 16-character hex strings for a PIL image."""
    import numpy as np
    from PIL import Image, ImageOps
    global _DCT
    try:
        im = ImageOps.exif_transpose(im)
    except Exception:
        pass
    gray = _flatten(im)
    if _DCT is None:
        _DCT = _dct_matrix(32)
    small = np.asarray(gray.resize((32, 32), Image.LANCZOS), dtype=np.float64)
    freq = _DCT @ small @ _DCT.T
    low = freq[:8, :8].flatten()
    median = float(np.median(low[1:]))      # the DC term would skew the median
    bits = low > median
    phash = 0
    for bit in bits:
        phash = (phash << 1) | int(bit)
    row = np.asarray(gray.resize((9, 8), Image.LANCZOS), dtype=np.float64)
    diff = row[:, 1:] > row[:, :-1]
    dhash = 0
    for bit in diff.flatten():
        dhash = (dhash << 1) | int(bit)
    return int_to_hex(phash), int_to_hex(dhash)


def hash_image_bytes(raw):
    """Hash raw image bytes. Returns {"phash", "dhash", "w", "h"} or None when unreadable."""
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(raw))
        w, h = im.size
        if w * h > MAX_PIXELS:
            return None
        try:
            im.draft("L", (256, 256))      # JPEG: decode at reduced size
        except Exception:
            pass
        im.load()
        phash, dhash = image_hashes(im)
        return {"phash": phash, "dhash": dhash, "w": w, "h": h}
    except Exception:
        return None


def video_record(frame_hashes, width, height, duration):
    """Stored shape for a video: three frame pHashes plus size and length."""
    return {"v": VERSION, "kind": "video", "frames": [f[0] for f in frame_hashes], "dframes": [f[1] for f in frame_hashes],
            "w": width, "h": height, "dur": round(float(duration or 0), 2)}


def image_record(h):
    return {"v": VERSION, "kind": "image", "phash": h["phash"], "dhash": h["dhash"], "w": h["w"], "h": h["h"]}


def _ts(value):
    """Sortable text for created_at, which may be a datetime or an ISO string."""
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value or "")


def pair_distance(a, b):
    """Distance between two items, or None when they cannot be copies of each other.
    Each item: {"kind", "phash"/"frames", "dhash"/"dframes", "dur"}."""
    if a.get("kind") != b.get("kind"):
        return None
    if a["kind"] == "image":
        d = hamming(hex_to_int(a["phash"]), hex_to_int(b["phash"]))
        dd = hamming(hex_to_int(a["dhash"]), hex_to_int(b["dhash"]))
        return d, dd
    fa, fb = a.get("frames") or [], b.get("frames") or []
    if not fa or len(fa) != len(fb):
        return None
    da, db = float(a.get("dur") or 0), float(b.get("dur") or 0)
    if da and db and abs(da - db) / max(da, db) > DURATION_TOLERANCE:
        return None
    ds = [hamming(hex_to_int(x), hex_to_int(y)) for x, y in zip(fa, fb)]
    dd = [hamming(hex_to_int(x), hex_to_int(y)) for x, y in zip(a.get("dframes") or fa, b.get("dframes") or fb)]
    return sum(ds) / len(ds), sum(dd) / len(dd)


def near_match(a, b, threshold=DEFAULT_THRESHOLD):
    """(is_match, distance). The pHash distance decides; dHash must roughly agree."""
    dist = pair_distance(a, b)
    if dist is None:
        return False, None
    d, dd = dist
    return (d <= threshold and dd <= threshold + DHASH_SLACK), d


def _key_hash(item):
    """The hash used to find candidates: pHash of an image, middle-frame pHash of a video."""
    if item["kind"] == "image":
        return hex_to_int(item["phash"]) if item.get("phash") else None
    frames = item.get("frames") or []
    return hex_to_int(frames[len(frames) // 2]) if frames else None


_POP = None


def _popcount_rows(x):
    """Bits set in each uint64 of a numpy array."""
    import numpy as np
    global _POP
    if _POP is None:
        _POP = np.array([bin(i).count("1") for i in range(256)], dtype=np.uint8)
    return _POP[x.view(np.uint8).reshape(-1, 8)].sum(axis=1)


class _Union:
    def __init__(self):
        self.parent = {}

    def find(self, x):
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def group_items(items, threshold=DEFAULT_THRESHOLD, include_exact=True):
    """Group items into duplicate sets.

    items: dicts with id, kind, file_hash (optional) and the perceptual fields.
    Returns a list of {"ids": [...], "exact": bool, "edges": {(a, b): distance}} where items are
    linked by an identical file hash or a near match. Threshold is clamped to 0..MAX_THRESHOLD.
    """
    threshold = max(0, min(int(threshold), MAX_THRESHOLD))
    by_id = {i["id"]: i for i in items}
    uf = _Union()
    edges = {}
    exact_pairs = set()
    if include_exact:
        seen = {}
        for it in items:
            fh = it.get("file_hash")
            if fh:
                if fh in seen:
                    a, b = seen[fh], it["id"]
                    uf.union(a, b)
                    edges[(a, b)] = 0
                    exact_pairs.add((a, b))
                else:
                    seen[fh] = it["id"]
    import numpy as np
    for kind in ("image", "video"):
        rows = [(it["id"], _key_hash(it)) for it in items if it.get("kind") == kind]
        rows = [(i, k) for i, k in rows if k is not None]
        # Many posts sharing one hash (blank or flat frames) say nothing about each other.
        common = {}
        for _, k in rows:
            common[k] = common.get(k, 0) + 1
        rows = [(i, k) for i, k in rows if common[k] <= MAX_BUCKET]
        if len(rows) < 2:
            continue
        ids = [i for i, _ in rows]
        keys = np.array([k for _, k in rows], dtype=np.uint64)
        for x in range(len(ids) - 1):
            dist = _popcount_rows(keys[x + 1:] ^ keys[x])
            for y in np.nonzero(dist <= threshold)[0]:
                a, b = ids[x], ids[x + 1 + int(y)]
                ok, d = near_match(by_id[a], by_id[b], threshold)
                if ok:
                    uf.union(a, b)
                    edges.setdefault((a, b) if a < b else (b, a), d)
    comps = {}
    for it in items:
        if it["id"] in uf.parent:
            comps.setdefault(uf.find(it["id"]), []).append(it["id"])
    groups = []
    for ids in comps.values():
        if len(ids) < 2:
            continue
        members = set(ids)
        e = {p: d for p, d in edges.items() if p[0] in members and p[1] in members}
        hashes = {by_id[i].get("file_hash") for i in ids}
        exact = len(hashes) == 1 and None not in hashes
        groups.append({"ids": sorted(ids), "exact": exact, "edges": e})
    groups.sort(key=lambda g: (-len(g["ids"]), g["ids"][0]))
    return groups


def pick_keeper(members):
    """Suggest which copy to keep: the highest resolution, ties go to the oldest copy.
    members: dicts with id, w, h, created_at. Returns (id, reason)."""
    def pixels(m):
        return int(m.get("w") or 0) * int(m.get("h") or 0)
    best = max(pixels(m) for m in members)
    pool = [m for m in members if pixels(m) == best]
    reason = "Highest resolution" if best and len(pool) < len(members) else "Oldest copy"
    pool.sort(key=lambda m: (_ts(m.get("created_at")), m["id"]))
    return pool[0]["id"], reason


def member_similarity(by_id, group, keeper_id, member_id):
    """Similarity percent of a member to the suggested keeper: 100 for identical files,
    otherwise from the direct hash distance. None when the two are only linked through a third copy."""
    if member_id == keeper_id:
        return 100.0
    a, b = by_id[keeper_id], by_id[member_id]
    if a.get("file_hash") and a.get("file_hash") == b.get("file_hash"):
        return 100.0
    dist = pair_distance(a, b)
    if dist is None:
        return None
    return similarity(dist[0])


def validate_removal(group_ids, keep_id, remove_ids):
    """Check one removal request against a freshly computed group.
    Returns (ok, message). The keeper must stay, and everything removed must be in the group."""
    group = set(group_ids or [])
    if not keep_id or keep_id not in group:
        return False, "The copy to keep is not part of this duplicate group."
    remove = list(dict.fromkeys(remove_ids or []))
    if not remove:
        return False, "Nothing selected to remove."
    if keep_id in remove:
        return False, "The copy you keep cannot also be removed."
    if any(r not in group for r in remove):
        return False, "Some selected posts are no longer in this duplicate group. Find duplicates again."
    return True, ""
