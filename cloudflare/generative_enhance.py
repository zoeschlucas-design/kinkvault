"""KV-008 generative detail: Real-ESRGAN textures plus GFPGAN v1.4 face restoration.

Runs on ONNX Runtime CPU inside the existing backend container (1 vCPU, no GPU).
Per photo: detect faces with YuNet on the source, upscale the whole picture with
Real-ESRGAN (realesr-general-x4v3, tiled, every tile reduced to 2x straight away
so memory stays small), restore each face with GFPGAN v1.4 on a 512x512 aligned
crop of the upscaled picture, and paste it back with a feathered mask.

The models invent plausible detail, faces included. That is intended (KV-008
"full send"): no label, on by default. The original file is always kept by the
super-resolution runtime and admin revert is unchanged.

Weights:
- Real-ESRGAN realesr-general-x4v3 (BSD-3-Clause): ONNX export of the official
  v0.2.5.0 release file, committed (4.9 MB); see models/realesrgan/convert_realesrgan.py.
- YuNet 2023mar face detector (MIT, OpenCV Zoo), committed (0.2 MB).
- GFPGAN v1.4 (Apache-2.0, TencentARC): 340 MB ONNX export of the official
  GFPGANv1.4 weights, fetched on first use from a GitHub release and pinned by SHA-256.
CodeFormer is deliberately not used (non-commercial license).
"""
import hashlib
import os
import sys
import time
import urllib.request
from pathlib import Path

DEFAULTS = {"generative": True, "strength": 0.8}
MODEL_LABEL = "Real-ESRGAN + GFPGAN 2x"
GFPGAN_URL = "https://github.com/facefusion/facefusion-assets/releases/download/models-3.0.0/gfpgan_1.4.onnx"
GFPGAN_SHA256 = "accc4757b26bdb89b32b4d3500d4f79c9dff97c1dd7c7104bf9dcb95e3311385"
ESRGAN_FILE = "realesrgan/realesr-general-x4v3.onnx"
ESRGAN_SHA256 = "41bc536cbf3ed84ce5612ee1708a25c27c3a48e90d48d7fe33f061f8602570a2"
YUNET_FILE = "yunet/face_detection_yunet_2023mar.onnx"
YUNET_SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
MAX_EDGE = 2048                  # same input cap as FSRCNN: 2x output stays at or under 4096 px
TILE = 192                       # input tile edge; with 16 px overlap peak RAM stays well under 1 GB
TILE_PAD = 16
MAX_FACES = 8
MIN_EYE_GAP = 6                  # input pixels between the eyes; smaller faces are left to Real-ESRGAN
FACE_SCORE = 0.75
FFHQ_512 = [[192.98138, 239.94708], [318.90277, 240.1936], [256.63416, 314.01935],
            [201.26117, 371.41043], [313.08905, 371.15118]]


def settings(doc=None):
    """Generative mode and GFPGAN strength from the sr_settings document. Default on."""
    doc = doc or {}
    out = dict(DEFAULTS)
    if isinstance(doc.get("generative"), bool):
        out["generative"] = doc["generative"]
    strength = doc.get("generative_strength")
    if isinstance(strength, (int, float)) and not isinstance(strength, bool):
        out["strength"] = min(1.0, max(0.0, float(strength)))
    return out


def _models_dir():
    here = Path(__file__).resolve().parent
    for candidate in (here / "models", here.parent / "scripts" / "models"):
        if (candidate / ESRGAN_FILE).exists():
            return candidate
    raise FileNotFoundError("Real-ESRGAN model files are missing")


def _cache_dir():
    path = Path(os.environ.get("KV_MODEL_CACHE", "/tmp/kv-models"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _checked(path, digest):
    if _sha256(path) != digest:
        raise ValueError(f"checksum mismatch for {Path(path).name}")
    return str(path)


def fetch_gfpgan(timeout=120):
    """Download GFPGAN v1.4 once (pinned SHA-256) into the model cache; returns its path."""
    target = _cache_dir() / "gfpgan_1.4.onnx"
    if target.exists() and target.stat().st_size > 300_000_000:
        return target
    part = target.with_suffix(f".part{os.getpid()}")
    h = hashlib.sha256()
    try:
        with urllib.request.urlopen(GFPGAN_URL, timeout=60) as resp, open(part, "wb") as out:
            deadline = time.monotonic() + timeout
            for chunk in iter(lambda: resp.read(1 << 20), b""):
                h.update(chunk)
                out.write(chunk)
                if time.monotonic() > deadline:
                    raise TimeoutError("GFPGAN download took too long")
        if h.hexdigest() != GFPGAN_SHA256:
            raise ValueError("GFPGAN checksum mismatch")
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    return target


def _session(path, threads):
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = threads
    opts.inter_op_num_threads = 1
    opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(path, opts, providers=["CPUExecutionProvider"])


_MASK = {}


def _face_mask():
    """Feathered oval over the face in FFHQ 512 space, so no square seam shows on the background."""
    if "m" not in _MASK:
        import cv2
        import numpy as np
        m = np.zeros((512, 512), np.float32)
        cv2.ellipse(m, (256, 290), (170, 215), 0, 0, 360, 1.0, -1)
        _MASK["m"] = cv2.GaussianBlur(m, (0, 0), 24)
    return _MASK["m"]


class Enhancer:
    """Loads all three models; any failure raises so the caller can fall back to FSRCNN."""

    def __init__(self, threads=None, faces=True):
        import cv2
        threads = int(threads or os.environ.get("KV_GEN_THREADS", "1"))
        cv2.setNumThreads(threads)
        base = _models_dir()
        self.esrgan = _session(_checked(base / ESRGAN_FILE, ESRGAN_SHA256), threads)
        self.yunet_path = _checked(base / YUNET_FILE, YUNET_SHA256)
        self.gfpgan = None
        if faces:
            path = fetch_gfpgan()
            self.gfpgan = _session(str(path), threads)

    # -- faces ---------------------------------------------------------------------
    def detect(self, bgr):
        import cv2
        import numpy as np
        h, w = bgr.shape[:2]
        scale = min(1.0, 1024 / max(h, w))
        img = cv2.resize(bgr, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA) if scale < 1 else bgr
        det = cv2.FaceDetectorYN.create(self.yunet_path, "", (img.shape[1], img.shape[0]), FACE_SCORE, 0.3, 5000)
        _, faces = det.detect(img)
        out = []
        for f in (faces if faces is not None else []):
            pts = np.array(f[4:14], dtype=np.float32).reshape(5, 2) / scale
            if np.linalg.norm(pts[0] - pts[1]) >= MIN_EYE_GAP:
                out.append((float(f[2] * f[3]) / scale / scale, pts))
        out.sort(key=lambda t: -t[0])
        return [pts for _, pts in out[:MAX_FACES]]

    def restore_faces(self, out_bgr, faces, factor, strength):
        import cv2
        import numpy as np
        if not faces or self.gfpgan is None or strength <= 0:
            return out_bgr
        template = np.array(FFHQ_512, dtype=np.float32)
        result = out_bgr.astype(np.float32)
        H, W = out_bgr.shape[:2]
        for pts in faces:
            m, _ = cv2.estimateAffinePartial2D(pts * factor, template, method=cv2.LMEDS)
            if m is None:
                continue
            crop = cv2.warpAffine(out_bgr, m, (512, 512), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT101)
            x = crop[:, :, ::-1].astype(np.float32) / 127.5 - 1.0
            y = self.gfpgan.run(None, {"input": x.transpose(2, 0, 1)[None]})[0][0]
            face = ((np.clip(y, -1, 1).transpose(1, 2, 0)[:, :, ::-1] + 1.0) * 127.5)
            face = strength * face + (1.0 - strength) * crop.astype(np.float32)
            inv = cv2.invertAffineTransform(m)
            back = cv2.warpAffine(face, inv, (W, H), flags=cv2.INTER_LINEAR)
            mask = cv2.warpAffine(_face_mask(), inv, (W, H), flags=cv2.INTER_LINEAR)[:, :, None]
            result = mask * back + (1.0 - mask) * result
        return np.clip(result + 0.5, 0, 255).astype(np.uint8)

    # -- textures --------------------------------------------------------------------
    def upscale(self, bgr, factor=2, deadline=None):
        """Tiled Real-ESRGAN x4, each tile resized to factor x at once."""
        import cv2
        import numpy as np
        h, w = bgr.shape[:2]
        out = np.zeros((h * factor, w * factor, 3), np.uint8)
        rgb = bgr[:, :, ::-1]
        for y0 in range(0, h, TILE):
            for x0 in range(0, w, TILE):
                if deadline and time.monotonic() > deadline:
                    raise TimeoutError("generative pass over its time budget")
                y1, x1 = min(h, y0 + TILE), min(w, x0 + TILE)
                py0, px0 = max(0, y0 - TILE_PAD), max(0, x0 - TILE_PAD)
                py1, px1 = min(h, y1 + TILE_PAD), min(w, x1 + TILE_PAD)
                tile = rgb[py0:py1, px0:px1].astype(np.float32).transpose(2, 0, 1)[None] / 255.0
                y = self.esrgan.run(None, {"input": np.ascontiguousarray(tile)})[0][0]
                y = (np.clip(y, 0, 1).transpose(1, 2, 0)[:, :, ::-1] * 255.0 + 0.5).astype(np.uint8)
                th, tw = (py1 - py0) * factor, (px1 - px0) * factor
                y = cv2.resize(y, (tw, th), interpolation=cv2.INTER_AREA)
                oy, ox = (y0 - py0) * factor, (x0 - px0) * factor
                out[y0 * factor:y1 * factor, x0 * factor:x1 * factor] = y[oy:oy + (y1 - y0) * factor, ox:ox + (x1 - x0) * factor]
        return out

    def enhance_bgr(self, bgr, strength=DEFAULTS["strength"], factor=2, deadline=None):
        faces = self.detect(bgr) if self.gfpgan is not None else []
        out = self.upscale(bgr, factor, deadline)
        return self.restore_faces(out, faces, factor, strength), len(faces)


def enhance_photo(source, destination, strength=DEFAULTS["strength"], budget=210, enhancer=None):
    """2x generative enhance of one still photo; same input rules and output format as FSRCNN.
    Returns the number of faces restored."""
    import cv2
    import numpy as np
    from PIL import Image, ImageOps
    deadline = time.monotonic() + budget
    enhancer = enhancer or Enhancer()
    with Image.open(source) as image:
        if max(image.size) > MAX_EDGE or getattr(image, "is_animated", False):
            raise ValueError("Use a still photo with a long edge of 2048 pixels or less")
        image = ImageOps.exif_transpose(image)
        rgba = image.convert("RGBA")
        profile = image.info.get("icc_profile") if image.mode in ("RGB", "RGBA") else None
        bgr = cv2.cvtColor(np.asarray(rgba), cv2.COLOR_RGBA2BGR)
        out, faces = enhancer.enhance_bgr(bgr, strength, 2, deadline)
        enhanced = Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))
        if enhanced.size != (image.width * 2, image.height * 2):
            raise ValueError("Generative pass did not return a 2x photo")
        alpha = rgba.getchannel("A")
        if alpha.getextrema() != (255, 255):
            enhanced.putalpha(alpha.resize(enhanced.size, Image.Resampling.BICUBIC))
        if Path(destination).suffix.lower() in (".jpg", ".jpeg"):
            enhanced.convert("RGB").save(destination, format="JPEG", quality=95, subsampling=0, icc_profile=profile)
        else:
            enhanced.save(destination, format="PNG", icc_profile=profile)
    return faces


if __name__ == "__main__":
    if sys.argv[1:2] == ["fetch"]:
        print(fetch_gfpgan())
    else:
        print("usage: generative_enhance.py fetch", file=sys.stderr)
        sys.exit(2)
