"""Generic detector for pixelated, tiny or blown-up-from-a-small-grid images.

Nothing here compares against a known image. A file is scored from its own pixels:
native size, how few real pixels it carries once the blur or blocks are removed, and
how few colours it uses. Titles and AI tags are only reported as a hint and never
change the score.
"""
import io

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
HIGH = 0.85
MEDIUM = 0.60
MIN_REPORTED = 0.50
MAX_ANALYSIS_SIDE = 768
# Grid sizes (long side) tried when looking for the real resolution of an upscaled image.
GRID_SIZES = (12, 16, 24, 32, 48, 64, 96, 128)
RECON_MAE = 3.0
RECON_P99 = 48
MAX_PIXELS = 36_000_000
HINT_WORDS = ("pixelated", "pixel art", "low resolution", "low-resolution", "emoji", "icon",
              "emoticon", "pixelart", "blocky", "8-bit", "sprite")


def is_png_candidate(storage_path, content_type, head=b""):
    """PNG by extension, content type or magic bytes."""
    return (str(storage_path or "").lower().endswith(".png")
            or str(content_type or "").lower() == "image/png"
            or bytes(head[:8]) == PNG_MAGIC)


def title_hint(title, tags=(), caption=""):
    """Words a human would use for this kind of junk. Informational only."""
    text = " ".join([str(title or ""), str(caption or "")] + [str(t) for t in (tags or [])]).lower()
    return sorted({w for w in HINT_WORDS if w in text})


def confidence_label(score):
    return "high" if score >= HIGH else "medium" if score >= MEDIUM else "low"


def _flatten(im):
    from PIL import Image
    if im.mode in ("RGBA", "LA", "P"):
        rgba = im.convert("RGBA")
        base = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        base.alpha_composite(rgba)
        return base.convert("RGB")
    return im.convert("RGB")


def _cell_detail(small):
    """Share of neighbouring cells that really differ, per axis. Flat graphics, solid fills
    and one-direction gradients have little of it; an enlarged photo or sprite has plenty."""
    import numpy as np
    lum = np.asarray(small, dtype=np.float32) @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    if lum.shape[0] < 3 or lum.shape[1] < 3:
        return 0.0, 0.0
    fx = float((np.abs(np.diff(lum, axis=1)) > 6).mean())
    fy = float((np.abs(np.diff(lum, axis=0)) > 6).mean())
    return fx, fy


def _has_detail(small):
    fx, fy = _cell_detail(small)
    return fx >= 0.3 and fy >= 0.3


def hard_block_size(img):
    """Largest block size b (>= 4 px) where the picture is made of flat b x b squares, as in
    a nearest-neighbour enlargement. Returns None when it is not."""
    import numpy as np
    # The top-left corner keeps the grid aligned and keeps big files cheap to test.
    arr = np.asarray(img.crop((0, 0, min(img.size[0], 640), min(img.size[1], 640))), dtype=np.int16)
    h, w = arr.shape[:2]
    for b in range(min(64, min(h, w) // 8), 3, -1):
        hh, ww = h // b * b, w // b * b
        small = arr[:hh:b, :ww:b]
        back = np.repeat(np.repeat(small, b, axis=0), b, axis=1)
        mae = float(np.abs(arr[:hh, :ww] - back).mean())
        if mae <= 1.5 and _has_detail(small):
            return b
    return None


def _recon_error(img, k):
    """Error after shrinking the long side to k and enlarging it again with smooth
    interpolation. Returns (mean error, 99th percentile error, shrunken image)."""
    import numpy as np
    from PIL import Image
    w, h = img.size
    scale = k / max(w, h)
    small = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.BOX)
    ref = np.asarray(img, dtype=np.int16)
    best = None
    for up in (Image.BICUBIC, Image.BILINEAR):
        back = np.asarray(small.resize((w, h), up), dtype=np.int16)
        diff = np.abs(ref - back).mean(axis=2)
        mae, p99 = float(diff.mean()), float(np.percentile(diff, 99))
        if best is None or mae < best[0]:
            best = (mae, p99)
    return best[0], best[1], small


def effective_grid(img):
    """Smallest long-side resolution that reproduces the image through smooth enlargement,
    or None when the picture has real detail (or is flat, solid or a plain gradient)."""
    w, h = img.size
    usable = [k for k in GRID_SIZES if k * 2 <= max(w, h)]
    if not usable:
        return None
    # Real detail fails at the largest grid, so most photos cost a single comparison.
    if _recon_error(img, usable[-1])[0] > RECON_MAE * 4:
        return None
    for k in usable:
        mae, p99, small = _recon_error(img, k)
        if mae <= RECON_MAE and p99 <= RECON_P99:
            return k if _has_detail(small) else None
    return None


def score_image(raw):
    """Score raw image bytes. Returns a dict with score 0-1, confidence, reasons and facts."""
    import numpy as np
    from PIL import Image
    im = Image.open(io.BytesIO(raw))
    fmt = im.format
    im.seek(0)
    width, height = im.size
    short, long_side = min(width, height), max(width, height)
    if width * height > MAX_PIXELS:
        # Far too large to be a tiny enlarged image, and too heavy to decode here.
        return {"score": 0.0, "confidence": "none", "reasons": [], "width": width, "height": height,
                "format": fmt, "grid": None, "colors": None}
    img = _flatten(im)
    if width * height <= 4_000_000:
        px = np.asarray(img, dtype=np.uint32).reshape(-1, 3)
        colors = int(np.unique((px[:, 0] << 16) | (px[:, 1] << 8) | px[:, 2]).size)
    else:
        colors = None
    reasons = []

    # 1. Tiny native size.
    native = 0.0
    if short <= 64:
        native = 0.98
        reasons.append(f"tiny: {width}x{height}")
    elif short <= 128:
        native = 0.75
        reasons.append(f"very small: {width}x{height}")
    elif short <= 256:
        native = 0.5
        reasons.append(f"small: {width}x{height}")

    # 2. Blown up from a small grid. Large originals are shrunk first with an area average,
    #    which keeps hard blocks intact.
    upscaled, grid = 0.0, None
    block = hard_block_size(img) if long_side <= 2048 else None
    if block:
        grid = round(long_side / block)
        upscaled = 0.97 if block >= 4 else 0.0
        reasons.append(f"hard pixel blocks of {block}px (about a {grid}px grid)")
    else:
        work = img
        if long_side > MAX_ANALYSIS_SIDE:
            f = MAX_ANALYSIS_SIDE / long_side
            work = img.resize((max(1, round(width * f)), max(1, round(height * f))), Image.BOX)
        k = effective_grid(work) if min(work.size) >= 24 else None
        if k:
            factor = long_side / k
            grid = k
            if factor >= 5 and k <= 64:
                upscaled = 0.9
            elif factor >= 3:
                upscaled = 0.65 if k <= 64 else 0.6
            if upscaled:
                reasons.append(f"smoothly enlarged about {factor:.0f}x from a roughly {k}px grid")

    # 3. Few colours for the number of pixels (supporting signal only).
    few_colors = bool(colors) and colors / float(width * height) < 0.004 and colors < 400 and long_side >= 128
    score = max(native, upscaled)
    if score and few_colors:
        score = min(1.0, score + 0.04)
        reasons.append(f"only {colors} colours")
    score = round(score, 3)
    return {"score": score, "confidence": confidence_label(score) if score >= MIN_REPORTED else "none",
            "reasons": reasons, "width": width, "height": height, "format": fmt,
            "grid": grid, "colors": colors}





