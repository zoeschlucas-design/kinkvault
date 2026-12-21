import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from cloudflare import match_frames as mf


def font(size=60):
    try:
        return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size)
    except OSError:
        return ImageFont.load_default()


def title_card(bg, fg, text="CAP MARINE\nPart 1"):
    im = Image.new("RGB", (480, 360), bg)
    ImageDraw.Draw(im).multiline_text((60, 120), text, font=font(), fill=fg)
    return im


def scene(seed=1):
    rng = np.random.default_rng(seed)
    base = rng.integers(0, 255, (12, 16, 3), dtype=np.uint8)
    im = Image.fromarray(base).resize((480, 360), Image.BICUBIC)
    d = ImageDraw.Draw(im)
    for k in range(6):
        x, y = rng.integers(0, 380), rng.integers(0, 260)
        d.ellipse([x, y, x + 90, y + 90], fill=tuple(int(v) for v in rng.integers(0, 255, 3)))
    return im


class FrameCheckTests(unittest.TestCase):
    def test_title_cards_are_rejected(self):
        for bg, fg in (((0, 0, 0), (255, 255, 255)), ((255, 255, 255), (0, 0, 0)), ((10, 20, 90), (250, 220, 40))):
            self.assertIsNotNone(mf.reject_reason(title_card(bg, fg)), (bg, fg))

    def test_blank_frames_are_rejected(self):
        self.assertEqual(mf.reject_reason(Image.new("RGB", (480, 360), (3, 3, 3))), "near-black")
        self.assertEqual(mf.reject_reason(Image.new("RGB", (480, 360), (250, 250, 250))), "near-white")
        self.assertEqual(mf.reject_reason(Image.new("RGB", (480, 360), (120, 110, 100))), "low-variance")

    def test_real_looking_scenes_are_kept(self):
        for seed in range(4):
            self.assertIsNone(mf.reject_reason(scene(seed)), seed)

    def test_sampling_window_skips_intros_and_outros(self):
        start, end = mf.sample_window(600)
        self.assertGreaterEqual(start, 60)
        self.assertLessEqual(end, 540)
        start, end = mf.sample_window(120)
        self.assertGreaterEqual(start, 15)
        self.assertLessEqual(end, 105)
        for slot in mf.slot_candidates(600):
            for ts in slot:
                self.assertTrue(60 <= ts <= 540, ts)
        self.assertEqual(len(mf.slot_candidates(600)), mf.TARGET)

    def test_rejected_candidate_moves_to_next_offset_and_duplicates_are_skipped(self):
        good = {1: scene(1), 2: scene(2), 3: scene(3), 4: scene(4), 5: scene(5), 6: scene(6)}
        slots = mf.slot_candidates(600)
        frames = {}
        for i, slot in enumerate(slots, 1):
            frames[slot[0]] = title_card((0, 0, 0), (255, 255, 255))
            frames[slot[1]] = good[i]
        chosen, rejected = mf.choose_frames(600, lambda ts: frames.get(ts))
        self.assertEqual(len(chosen), 6)
        self.assertGreaterEqual(rejected.get("title-card", 0) + rejected.get("low-variance", 0), 6)
        same = scene(9)
        chosen, rejected = mf.choose_frames(600, lambda ts: same)
        self.assertEqual(len(chosen), 1)
        self.assertGreater(rejected.get("duplicate", 0), 0)

    def test_webp_is_small_and_480_wide(self):
        import io
        data = mf.to_webp(scene(3).resize((1280, 720)))
        with Image.open(io.BytesIO(data)) as im:
            self.assertEqual((im.format, im.width), ("WEBP", 480))


class AutoLinkRuleTests(unittest.TestCase):
    def unit(self, key, name, colour):
        f = np.zeros(24, dtype=np.float32)
        f[colour] = 1.0
        return {"key": key, "name": name, "feats": [f]}

    def test_high_requires_name_and_picture_agreement(self):
        sets = [self.unit("s1", "Captured Marine", 0), self.unit("s2", "Office Fuck", 5), self.unit("s3", "Lover Boy", 9)]
        units = [self.unit("u1", "Cap Marine", 0), self.unit("u2", "random clip", 5)]
        links = {l["unit"]: l for l in mf.rank_links(units, sets)}
        self.assertEqual(links["u1"]["set"], "s1")
        self.assertFalse(links["u2"]["high"])  # picture only, no name overlap


class HostBindingTests(unittest.TestCase):
    def test_runtime_helpers_are_taken_from_the_server_module(self):
        import sys
        import types
        saved = {k: sys.modules.get(k) for k in ("server",)}
        fake = types.ModuleType("server")
        fake.sync_db = lambda: "db"
        sys.modules["server"] = fake
        before = {k: mf.__dict__.pop(k) for k in mf._HOST_NAMES if k in mf.__dict__}
        try:
            self.assertTrue(mf._bind_host())
            self.assertEqual(mf.sync_db(), "db")
        finally:
            for k in mf._HOST_NAMES:
                mf.__dict__.pop(k, None)
            mf.__dict__.update(before)
            if saved["server"] is None:
                sys.modules.pop("server", None)
            else:
                sys.modules["server"] = saved["server"]


class AutoLinkFlagTests(unittest.TestCase):
    def test_auto_link_is_off_by_default_and_guarded(self):
        import inspect
        self.assertFalse(mf.AUTO_LINK_ENABLED)
        source = inspect.getsource(mf.install_hooks)
        self.assertIn("if AUTO_LINK_ENABLED:", source)
        self.assertLess(source.index("if AUTO_LINK_ENABLED:"), source.index("_kv_autolink_item(item"))


if __name__ == "__main__":
    unittest.main()
