"""Decide which photos and videos are worth 2x super-resolution.

Only media that looks pixelated (low native resolution or blown up from a small grid)
or blurry (little fine detail for its size) is enhanced. Sharp media is skipped.
Every threshold lives in DEFAULTS and can be overridden from the admin settings
document without a release. Pure Pillow + NumPy so it runs in the existing backend
container; the pixel_scan module from the Tumblr cleanup tool is used when present.
"""
import io

DEFAULTS = {
    # Size limits for the 2x pass (input). Bigger files are skipped, never shrunk.
    "min_short_side": 96,       # icons, emoji and placeholder junk are not enhanced
    "max_long_side": 2048,      # 2x output stays at or under 4096 px
    # Small: long side at or under the threshold looks pixelated when blown up on screen.
    "small_long_side": 640,
    "video_small_long_side": 640,
    # Blocky: nearest-neighbour pixel blocks, or a high-confidence pixel_scan verdict.
    "block_ratio": 3.0,         # block-boundary energy vs inside-block energy, both axes
    "block_energy": 2.0,        # minimum mean step (0-255) across block boundaries
    "pixel_score": 0.85,        # pixel_scan score for real enlargement (see _pixel_scan_blocky)
    # Blurry: measured on a greyscale copy scaled to analysis_side on the long edge.
    "analysis_side": 512,
    "blur_laplacian_var": 120.0, # variance of the 4-neighbour Laplacian below this ...
    "blur_edge_density": 0.03,  # ... and share of strong-gradient pixels below this
    "edge_gradient": 24.0,      # gradient magnitude (0-255 scale) that counts as an edge
    # Video: short clips only at first.
    "video_max_seconds": 15.0,
    "video_max_pixels": 640 * 480,
    "video_sample_frames": 5,
}


def settings(overrides=None):
    merged = dict(DEFAULTS)
    for key, value in (overrides or {}).items():
        if key in DEFAULTS and isinstance(value, (int, float)) and not isinstance(value, bool):
            merged[key] = type(DEFAULTS[key])(value)
    return merged


def _grey(img, side):
    from PIL import Image
    import numpy as np
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        base = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        base.alpha_composite(rgba)
        img = base
    g = img.convert("L")
    w, h = g.size
    if max(w, h) > side:
        f = side / max(w, h)
        g = g.resize((max(1, round(w * f)), max(1, round(h * f))), Image.BOX)
    return np.asarray(g, dtype=np.float32)


def sharpness(img, cfg=None):
    """Size-normalised blur measures: Laplacian variance and strong-edge density."""
    import numpy as np
    cfg = settings(cfg)
    a = _grey(img, cfg["analysis_side"])
    if a.shape[0] < 8 or a.shape[1] < 8:
        return {"laplacian_var": 0.0, "edge_density": 0.0, "contrast": 0.0}
    lap = (a[1:-1, :-2] + a[1:-1, 2:] + a[:-2, 1:-1] + a[2:, 1:-1] - 4 * a[1:-1, 1:-1])
    gx = a[1:-1, 2:] - a[1:-1, :-2]
    gy = a[2:, 1:-1] - a[:-2, 1:-1]
    mag = np.sqrt(gx * gx + gy * gy) / 2.0
    return {"laplacian_var": round(float(lap.var()), 2),
            "edge_density": round(float((mag > cfg["edge_gradient"]).mean()), 4),
            "contrast": round(float(a.std()), 2)}


def nn_block_size(img, cfg=None):
    """Block size b (4-32 px) when the picture is made of flat b x b squares on a regular
    grid, as in a nearest-neighbour enlargement. Compares the average step across pixel
    boundaries that fall on the grid with the step inside blocks, on both axes, over the
    whole frame. Returns None when there is no such grid."""
    import numpy as np
    from PIL import Image
    cfg = settings(cfg)
    rgb = img.convert("RGB")
    if max(rgb.size) > 1600:
        f = 1600 / max(rgb.size)
        rgb = rgb.resize((max(1, round(rgb.width * f)), max(1, round(rgb.height * f))), Image.NEAREST)
    a = np.asarray(rgb, dtype=np.float32)
    if min(a.shape[:2]) < 32:
        return None
    dx = np.abs(np.diff(a, axis=1)).mean(axis=2)
    dy = np.abs(np.diff(a, axis=0)).mean(axis=2)

    def profile(dd, axis, b):
        n = dd.shape[axis]
        on_grid = (np.arange(n) + 1) % b == 0
        per_line = dd.mean(axis=1 - axis)
        on = per_line[on_grid].mean()
        off = per_line[~on_grid].mean() if (~on_grid).any() else 0.0
        return on / max(off, 1e-3), on

    for b in range(32, 3, -1):
        if min(a.shape[:2]) < 8 * b:
            continue
        rx, ex = profile(dx, 1, b)
        ry, ey = profile(dy, 0, b)
        if min(rx, ry) >= cfg["block_ratio"] and min(ex, ey) >= cfg["block_energy"]:
            return b
    return None


def _pixel_scan_blocky(raw, cfg):
    """pixel_scan verdict counting only real enlargement (hard blocks or a small grid it was
    blown up from). pixel_scan also scores small native size, which never qualifies here."""
    try:
        try:
            import pixel_scan
        except ImportError:
            from cloudflare import pixel_scan
    except ImportError:
        return None, None
    try:
        result = pixel_scan.score_image(raw)
    except Exception:
        return None, None
    enlarged = [r for r in result.get("reasons", []) if "block" in r or "enlarged" in r]
    score = float(result.get("score") or 0)
    return (score if enlarged and score >= cfg["pixel_score"] else None), score


def assess_image(raw, cfg=None, use_pixel_scan=True):
    """Return {"eligible", "pixelated", "blurry", "reasons", "metrics"} for image bytes."""
    from PIL import Image, ImageOps
    cfg = settings(cfg)
    im = Image.open(io.BytesIO(raw))
    if getattr(im, "is_animated", False):
        return {"eligible": False, "pixelated": False, "blurry": False, "reasons": ["animated"], "labels": [], "metrics": {}}
    im = ImageOps.exif_transpose(im)
    w, h = im.size
    metrics = {"width": w, "height": h}
    metrics.update(sharpness(im, cfg))
    reasons = []
    if min(w, h) < cfg["min_short_side"]:
        return {"eligible": False, "pixelated": False, "blurry": False, "reasons": ["too small to enhance"],
                "labels": [], "metrics": metrics}
    if max(w, h) > cfg["max_long_side"]:
        return {"eligible": False, "pixelated": False, "blurry": False, "reasons": ["already large"], "labels": [], "metrics": metrics}
    pixelated = False
    block = nn_block_size(im, cfg)
    if block:
        pixelated = True
        metrics["block"] = block
        reasons.append(f"pixel blocks of {block}px")
    if use_pixel_scan and not pixelated:
        hit, score = _pixel_scan_blocky(raw, cfg)
        if score is not None:
            metrics["pixel_score"] = score
        if hit is not None:
            pixelated = True
            reasons.append(f"pixel scan enlargement {hit:.2f}")
    blurry = (metrics["laplacian_var"] < cfg["blur_laplacian_var"] and
              metrics["edge_density"] < cfg["blur_edge_density"])
    if blurry:
        reasons.append("blurry: lap {laplacian_var} edges {edge_density}".format(**metrics))
    small = max(w, h) <= cfg["small_long_side"]
    labels = [n for n, on in (("small", small), ("pixelated", pixelated), ("blurry", blurry)) if on]
    if small:
        reasons.insert(0, f"small: {w}x{h}")
    return {"eligible": bool(labels), "small": small, "pixelated": pixelated, "blurry": blurry,
            "labels": labels, "reasons": reasons, "metrics": metrics}


def assess_frames(frames, width, height, duration, cfg=None):
    """Video decision from sampled PIL frames plus stream facts: small frame size, pixel
    blocks or blur in the sampled frames."""
    import statistics
    cfg = settings(cfg)
    metrics = {"width": width, "height": height, "duration": round(float(duration or 0), 2)}
    if not duration or duration > cfg["video_max_seconds"]:
        return {"eligible": False, "pixelated": False, "blurry": False, "reasons": ["longer than the clip cap"], "labels": [], "metrics": metrics}
    if not width or not height or width * height > cfg["video_max_pixels"]:
        return {"eligible": False, "pixelated": False, "blurry": False, "reasons": ["frame size over the cap"], "labels": [], "metrics": metrics}
    if min(width, height) < cfg["min_short_side"]:
        return {"eligible": False, "pixelated": False, "blurry": False, "reasons": ["too small to enhance"],
                "labels": [], "metrics": metrics}
    scores = [sharpness(f, cfg) for f in frames if f is not None]
    if scores:
        metrics["laplacian_var"] = round(statistics.median(s["laplacian_var"] for s in scores), 2)
        metrics["edge_density"] = round(statistics.median(s["edge_density"] for s in scores), 4)
    reasons = []
    frames = [f for f in frames if f is not None]
    blocks = [b for b in (nn_block_size(f, cfg) for f in frames) if b]
    pixelated = bool(frames) and len(blocks) * 2 >= len(frames)
    if pixelated:
        reasons.append(f"pixel blocks of {max(blocks)}px in {len(blocks)} of {len(frames)} frames")
    blurry = bool(scores) and metrics["laplacian_var"] < cfg["blur_laplacian_var"] and metrics["edge_density"] < cfg["blur_edge_density"]
    if blurry:
        reasons.append("blurry frames")
    small = max(width, height) <= cfg["video_small_long_side"]
    labels = [n for n, on in (("small", small), ("pixelated", pixelated), ("blurry", blurry)) if on]
    if small:
        reasons.insert(0, f"small: {width}x{height}")
    return {"eligible": bool(labels), "small": small, "pixelated": pixelated, "blurry": blurry,
            "labels": labels, "reasons": reasons, "metrics": metrics}
