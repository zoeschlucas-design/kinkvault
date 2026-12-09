import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.super_resolution import load_model, main, probe_video, upscale_video


class SuperResolutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.model = load_model()
        except ImportError as exc:
            raise unittest.SkipTest("Optional super-resolution dependencies are absent") from exc

    def test_neural_photo_keeps_transparency_and_original(self):
        from unittest.mock import patch

        from PIL import Image, ImageDraw
        import numpy as np

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "photo.png"
            output = source.with_stem("enhanced")
            photo = Image.new("RGBA", (72, 48), (25, 30, 40, 255))
            draw = ImageDraw.Draw(photo)
            draw.line((3, 3, 62, 43), fill=(235, 172, 146, 255), width=2)
            draw.rectangle((39, 5, 60, 10), fill=(0, 0, 0, 0))
            photo.save(source)
            original = source.read_bytes()
            with patch("sys.argv", ["super_resolution.py", "photo", str(source), str(output)]):
                main()
                with self.assertRaises(SystemExit):
                    main()
            with Image.open(output) as result:
                self.assertEqual(result.size, (144, 96))
                self.assertEqual(result.getpixel((100, 14))[3], 0)
                baseline = photo.convert("RGB").resize(result.size, Image.Resampling.LANCZOS)
                self.assertFalse(np.array_equal(np.asarray(result.convert("RGB")), np.asarray(baseline)))
            self.assertEqual(source.read_bytes(), original)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is required")
    def test_neural_video_preserves_frames_rate_and_audio_packets(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "clip.mp4"
            output = source.with_stem("enhanced")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=96x64:rate=12", "-f", "lavfi", "-i", "sine=frequency=440",
                            "-t", "1", "-c:v", "libx264", "-c:a", "aac", str(source)], check=True)
            original_hash = hashlib.sha256(source.read_bytes()).digest()
            upscale_video(source, output, self.model)
            video = probe_video(output)["streams"][0]
            self.assertEqual((video["width"], video["height"]), (192, 128))
            self.assertEqual(video["avg_frame_rate"], "12/1")
            self.assertEqual(video["nb_frames"], "12")
            audio_hashes = [subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path),
                                                     "-map", "0:a:0", "-c:a", "copy", "-f", "hash", "-"])
                            for path in (source, output)]
            self.assertEqual(*audio_hashes)
            self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), original_hash)
