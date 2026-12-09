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
    # Pixelated: low native resolution or a blocky/smooth enlargement of a small grid.
    "lowres_long_side": 640,    # long edge at or under this counts as low resolution
    "pixel_score": 0.60,        # pixel_scan.score_image threshold (medium confidence)
    # Blurry: measured on a greyscale copy scaled to analysis_side on the long edge.
    "analysis_side": 512,
    "blur_laplacian_var": 120.0, # variance of the 4-neighbour Laplacian below this ...
    "blur_edge_density": 0.03,  # ... and share of strong-gradient pixels below this
    "edge_gradient": 24.0,      # gradient magnitude (0-255 scale) that counts as an edge
    # Video: short clips only at first.
    "video_max_seconds": 15.0,
    "video_max_pixels": 640 * 480,
    "video_lowres_height": 360,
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


def _hard_blocks(img):
    """Block size (>= 4 px) of a nearest-neighbour enlargement, else None."""
    import numpy as np
    arr = np.asarray(img.convert("RGB").crop((0, 0, min(img.size[0], 512), min(img.size[1], 512))), dtype=np.int16)
    h, w = arr.shape[:2]
    for b in range(min(32, min(h, w) // 8), 3, -1):
        hh, ww = h // b * b, w // b * b
        small = arr[:hh:b, :ww:b]
        back = np.repeat(np.repeat(small, b, axis=0), b, axis=1)
        if float(np.abs(arr[:hh, :ww] - back).mean()) <= 1.5 and small.std() > 8:
            return b
    return None


def _pixel_scan_score(raw):
    try:
        try:
            from pixel_scan import score_image
        except ImportError:
            from cloudflare.pixel_scan import score_image
    except ImportError:
        return None
    try:
        return float(score_image(raw)["score"])
    except Exception:
        return None


def assess_image(raw, cfg=None, use_pixel_scan=True):
    """Return {"eligible", "pixelated", "blurry", "reasons", "metrics"} for image bytes."""
    from PIL import Image, ImageOps
    cfg = settings(cfg)
    im = Image.open(io.BytesIO(raw))
    if getattr(im, "is_animated", False):
        return {"eligible": False, "pixelated": False, "blurry": False, "reasons": ["animated"], "metrics": {}}
    im = ImageOps.exif_transpose(im)
    w, h = im.size
    metrics = {"width": w, "height": h}
    metrics.update(sharpness(im, cfg))
    reasons = []
    if min(w, h) < cfg["min_short_side"]:
        return {"eligible": False, "pixelated": True, "blurry": False, "reasons": ["too small to enhance"], "metrics": metrics}
    if max(w, h) > cfg["max_long_side"]:
        return {"eligible": False, "pixelated": False, "blurry": False, "reasons": ["already large"], "metrics": metrics}
    pixelated = False
    if max(w, h) <= cfg["lowres_long_side"]:
        pixelated = True
        reasons.append(f"low resolution {w}x{h}")
    block = _hard_blocks(im)
    if block:
        pixelated = True
        metrics["block"] = block
        reasons.append(f"pixel blocks of {block}px")
    if use_pixel_scan and not pixelated:
        score = _pixel_scan_score(raw)
        if score is not None:
            metrics["pixel_score"] = score
            if score >= cfg["pixel_score"]:
                pixelated = True
                reasons.append(f"pixel scan {score:.2f}")
    blurry = (metrics["laplacian_var"] < cfg["blur_laplacian_var"] and
              metrics["edge_density"] < cfg["blur_edge_density"])
    if blurry:
        reasons.append("blurry: lap {laplacian_var} edges {edge_density}".format(**metrics))
    return {"eligible": pixelated or blurry, "pixelated": pixelated, "blurry": blurry,
            "reasons": reasons, "metrics": metrics}


def assess_frames(frames, width, height, duration, cfg=None):
    """Video decision from sampled PIL frames plus stream facts."""
    import statistics
    cfg = settings(cfg)
    metrics = {"width": width, "height": height, "duration": round(float(duration or 0), 2)}
    if not duration or duration > cfg["video_max_seconds"]:
        return {"eligible": False, "pixelated": False, "blurry": False, "reasons": ["longer than the clip cap"], "metrics": metrics}
    if not width or not height or width * height > cfg["video_max_pixels"]:
        return {"eligible": False, "pixelated": False, "blurry": False, "reasons": ["frame size over the cap"], "metrics": metrics}
    if min(width, height) < cfg["min_short_side"]:
        return {"eligible": False, "pixelated": True, "blurry": False, "reasons": ["too small to enhance"], "metrics": metrics}
    scores = [sharpness(f, cfg) for f in frames if f is not None]
    if scores:
        metrics["laplacian_var"] = round(statistics.median(s["laplacian_var"] for s in scores), 2)
        metrics["edge_density"] = round(statistics.median(s["edge_density"] for s in scores), 4)
    reasons = []
    pixelated = min(width, height) <= cfg["video_lowres_height"]
    if pixelated:
        reasons.append(f"low resolution {width}x{height}")
    blurry = bool(scores) and metrics["laplacian_var"] < cfg["blur_laplacian_var"] and metrics["edge_density"] < cfg["blur_edge_density"]
    if blurry:
        reasons.append("blurry frames")
    return {"eligible": pixelated or blurry, "pixelated": pixelated, "blurry": blurry,
            "reasons": reasons, "metrics": metrics}
