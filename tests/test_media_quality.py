import ast
import io
import unittest

from cloudflare import media_quality as mq
from cloudflare import super_resolution_runtime as rt


def _photo(size=(1200, 900), seed=7):
    import numpy as np
    from PIL import Image
    rng = np.random.default_rng(seed)
    w, h = size
    base = rng.integers(0, 255, (h // 8, w // 8, 3), dtype=np.uint8)
    img = Image.fromarray(base).resize(size, Image.BICUBIC)
    noise = rng.integers(0, 60, (h, w, 3), dtype=np.uint8)
    arr = np.clip(np.asarray(img, dtype=np.int16) + noise - 30, 0, 255).astype("uint8")
    return Image.fromarray(arr)


def _bytes(img, fmt="JPEG"):
    out = io.BytesIO()
    img.save(out, format=fmt, quality=92)
    return out.getvalue()


class DetectorTests(unittest.TestCase):
    def test_sharp_large_photo_is_skipped(self):
        verdict = mq.assess_image(_bytes(_photo()), use_pixel_scan=False)
        self.assertFalse(verdict["eligible"], verdict)

    def test_blurred_photo_is_enhanced(self):
        from PIL import ImageFilter
        blurred = _photo().filter(ImageFilter.GaussianBlur(6))
        verdict = mq.assess_image(_bytes(blurred), use_pixel_scan=False)
        self.assertTrue(verdict["blurry"], verdict)
        self.assertTrue(verdict["eligible"])

    def test_low_resolution_photo_is_pixelated(self):
        verdict = mq.assess_image(_bytes(_photo((500, 375))), use_pixel_scan=False)
        self.assertTrue(verdict["pixelated"] and verdict["eligible"], verdict)

    def test_nearest_neighbour_blocks_are_pixelated(self):
        from PIL import Image
        blocky = _photo((120, 90)).resize((1200, 900), Image.NEAREST)
        verdict = mq.assess_image(_bytes(blocky, "PNG"), use_pixel_scan=False)
        self.assertTrue(verdict["pixelated"], verdict)
        self.assertTrue(any("blocks" in r for r in verdict["reasons"]))

    def test_tiny_and_huge_files_are_not_enhanced(self):
        self.assertFalse(mq.assess_image(_bytes(_photo((64, 64))), use_pixel_scan=False)["eligible"])
        self.assertFalse(mq.assess_image(_bytes(_photo((2600, 1800))), use_pixel_scan=False)["eligible"])

    def test_thresholds_are_configurable(self):
        cfg = mq.settings({"lowres_long_side": 100, "bogus": 3, "blur_laplacian_var": True})
        self.assertEqual(cfg["lowres_long_side"], 100)
        self.assertNotIn("bogus", cfg)
        self.assertEqual(cfg["blur_laplacian_var"], mq.DEFAULTS["blur_laplacian_var"])
        verdict = mq.assess_image(_bytes(_photo((500, 375))), {"lowres_long_side": 100}, use_pixel_scan=False)
        self.assertFalse(verdict["pixelated"])

    def test_video_rules(self):
        frames = [_photo((480, 360), seed=i) for i in range(3)]
        self.assertTrue(mq.assess_frames(frames, 480, 360, 8)["eligible"])
        self.assertFalse(mq.assess_frames(frames, 480, 360, 40)["eligible"])
        self.assertFalse(mq.assess_frames(frames, 1280, 720, 8)["eligible"])


class RuntimeTests(unittest.TestCase):
    def test_runtime_is_valid_python_and_admin_only(self):
        ast.parse(rt.RUNTIME)
        for route in ('"/admin/enhance-media"', '"/admin/enhance-media/settings"', '"/admin/media/{media_id}/enhance/revert"'):
            self.assertIn(route, rt.RUNTIME)
        self.assertNotIn("require_staff", rt.RUNTIME)
        self.assertEqual(rt.RUNTIME.count("Depends(require_admin)"), 5)

    def test_original_is_kept_and_failure_serves_original(self):
        self.assertIn('"original_path": path', rt.RUNTIME)
        self.assertNotIn("delete_object(path)", rt.RUNTIME)
        self.assertIn('{"_id": oid, "storage_path": path', rt.RUNTIME)
        self.assertIn('"nice", "-n", "19"', rt.RUNTIME)
        self.assertIn("generate_and_store_thumb(media_id", rt.RUNTIME)

    def test_patch_server_hooks_uploads_once(self):
        src = ("def process_video_media():\n    try:\n        pass\n    except Exception as e:\n"
               '        logger.error(f"AI after transcode failed for {media_id}: {e}")\n\n'
               "def process_image_media():\n    try:\n        pass\n    except Exception as e:\n"
               '        logger.error(f"AI failed for {media_id}: {e}")\n\n' + rt.MARKER + "\n")
        out = rt.patch_server(src)
        self.assertEqual(out.count("    _sr_queue_upload(media_id)\n"), 2)
        with self.assertRaises(RuntimeError):
            rt.patch_server(out.replace(rt.MARKER, ""))

    def test_admin_patch(self):
        admin = ('import UntitledBackfill from "../components/UntitledBackfill";\n'
                 'const KIND_MAP = { untitled: "data" };\n      <UntitledBackfill />\n')
        out = rt.patch_admin(admin)
        self.assertIn('enhance: "data"', out)
        self.assertIn("<EnhanceBackfill />", out)


if __name__ == "__main__":
    unittest.main()
