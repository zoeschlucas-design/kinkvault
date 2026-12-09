"""KV-008 generative detail: Real-ESRGAN + GFPGAN pipeline, FSRCNN fallback and default-on setting."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

try:
    import cv2  # noqa: F401
    import numpy as np
    import onnxruntime  # noqa: F401
    from PIL import Image, ImageDraw
    DEPS = True
except ImportError:
    DEPS = False

from cloudflare import generative_enhance as gen

SAMPLE = Path(__file__).parent / "fixtures" / "astronaut_256.png"  # NASA public-domain portrait


class SettingsTests(unittest.TestCase):
    def test_generative_defaults_on(self):
        self.assertEqual(gen.settings({}), {"generative": True, "strength": 0.8})
        self.assertEqual(gen.settings(None)["generative"], True)

    def test_settings_override_and_clamp(self):
        conf = gen.settings({"generative": False, "generative_strength": 3})
        self.assertEqual(conf, {"generative": False, "strength": 1.0})
        self.assertTrue(gen.settings({"generative": "no"})["generative"])

    def test_runtime_hook_patches_once(self):
        from cloudflare import generative_runtime as rt
        server = ('run = subprocess.run(["nice", "-n", "19", _sr_sys.executable, str(SR_SCRIPT), kind, str(local), str(out)],\n'
                  'record = {"status": "enhanced", "model": SR_MODEL, "at": 1}\n' + rt.MARKER)
        patched = rt.patch_server(server)
        self.assertIn("*_gen_args()]", patched)
        self.assertIn('"model": _gen_model(run)', patched)
        self.assertIn('@api_router.get("/admin/enhance-media/generative")', patched)
        with self.assertRaises(RuntimeError):
            rt.patch_server(patched.replace(rt.MARKER, ""))


@unittest.skipUnless(DEPS, "onnxruntime, OpenCV and Pillow are required")
class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.textures = gen.Enhancer(threads=2, faces=False)

    def test_synthetic_photo_is_2x(self):
        with tempfile.TemporaryDirectory() as d:
            src, dst = Path(d) / "s.png", Path(d) / "o.jpg"
            im = Image.new("RGB", (150, 100), (30, 40, 60))
            ImageDraw.Draw(im).ellipse((30, 20, 110, 90), fill=(220, 120, 40))
            im.save(src)
            before = src.read_bytes()
            gen.enhance_photo(src, dst, enhancer=self.textures)
            with Image.open(dst) as out:
                self.assertEqual(out.size, (300, 200))
            self.assertEqual(src.read_bytes(), before)

    def test_odd_size_and_alpha(self):
        with tempfile.TemporaryDirectory() as d:
            src, dst = Path(d) / "s.png", Path(d) / "o.png"
            im = Image.new("RGBA", (201, 97), (90, 90, 200, 255))
            ImageDraw.Draw(im).rectangle((10, 10, 40, 40), fill=(0, 0, 0, 0))
            im.save(src)
            gen.enhance_photo(src, dst, enhancer=self.textures)
            with Image.open(dst) as out:
                self.assertEqual(out.size, (402, 194))
                self.assertEqual(out.getpixel((50, 50))[3], 0)

    def test_public_sample_faces_detected(self):
        bgr = cv2.imread(str(SAMPLE))
        self.assertEqual(len(self.textures.detect(bgr)), 1)

    @unittest.skipUnless((Path(os.environ.get("KV_MODEL_CACHE", "/tmp/kv-models")) / "gfpgan_1.4.onnx").exists(),
                         "GFPGAN weights not cached (340 MB, fetched on first use)")
    def test_public_sample_with_gfpgan(self):
        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / "o.jpg"
            faces = gen.enhance_photo(SAMPLE, dst, strength=0.8, enhancer=gen.Enhancer(threads=2))
            self.assertEqual(faces, 1)
            with Image.open(dst) as out:
                self.assertEqual(out.size, (512, 512))

    def test_time_budget_raises(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(TimeoutError):
                gen.enhance_photo(SAMPLE, Path(d) / "o.jpg", budget=-1, enhancer=self.textures)


@unittest.skipUnless(DEPS, "onnxruntime, OpenCV and Pillow are required")
class FallbackTests(unittest.TestCase):
    """super_resolution.py imports generative_enhance the way the container does (top-level module)."""

    @staticmethod
    def live():
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cloudflare"))
        import generative_enhance
        return generative_enhance

    def test_model_failure_falls_back_to_fsrcnn(self):
        from scripts import super_resolution as sr
        with tempfile.TemporaryDirectory() as d:
            src, dst = Path(d) / "s.png", Path(d) / "o.png"
            Image.new("RGB", (64, 48), (10, 200, 30)).save(src)
            with patch.object(self.live(), "Enhancer", side_effect=FileNotFoundError("weights missing")), \
                    patch("sys.argv", ["super_resolution.py", "photo", str(src), str(dst), "--generative"]), \
                    patch("builtins.print") as printed:
                sr.main()
            self.assertIn("FSRCNN", " ".join(str(c) for c in printed.call_args_list))
            with Image.open(dst) as out:
                self.assertEqual(out.size, (128, 96))

    def test_generative_success_reports_model(self):
        from scripts import super_resolution as sr
        with tempfile.TemporaryDirectory() as d:
            src, dst = Path(d) / "s.png", Path(d) / "o.png"
            Image.new("RGB", (64, 48), (10, 200, 30)).save(src)
            textures = gen.Enhancer(threads=2, faces=False)
            with patch.object(self.live(), "Enhancer", return_value=textures), \
                    patch("sys.argv", ["super_resolution.py", "photo", str(src), str(dst), "--generative"]), \
                    patch("builtins.print") as printed:
                sr.main()
            self.assertIn(gen.MODEL_LABEL, " ".join(str(c) for c in printed.call_args_list))


if __name__ == "__main__":
    unittest.main()
