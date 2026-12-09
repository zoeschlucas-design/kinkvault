"""Offline, bounded 2× FSRCNN inference for photos and short clips."""

import argparse
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

MODEL_PATH = Path(__file__).parent / "models/fsrcnn/FSRCNN_x2.pb"
MODEL_SHA256 = "366b33f0084c7b3f2bf6724f0a2c77bca94fcec9d7b6d72389d330073b380d5c"
MAX_EDGE = 2048
MAX_VIDEO_PIXELS = 1280 * 720
MAX_VIDEO_SECONDS = 15
MAX_VIDEO_FRAMES = 450


def load_model():
    import cv2

    if hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest() != MODEL_SHA256:
        raise ValueError("FSRCNN model checksum mismatch")
    cv2.setNumThreads(2)
    model = cv2.dnn_superres.DnnSuperResImpl_create()
    model.readModel(str(MODEL_PATH))
    model.setModel("fsrcnn", 2)
    return model


def upscale_photo(source, destination, model):
    import cv2
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(source) as image:
        if max(image.size) > MAX_EDGE or getattr(image, "is_animated", False):
            raise ValueError("Use a still photo with a long edge of 2048 pixels or less")
        image = ImageOps.exif_transpose(image)
        rgba = image.convert("RGBA")
        profile = image.info.get("icc_profile") if image.mode in ("RGB", "RGBA") else None
        channels = cv2.cvtColor(np.asarray(rgba), cv2.COLOR_RGBA2BGR)
        enhanced = Image.fromarray(cv2.cvtColor(model.upsample(channels), cv2.COLOR_BGR2RGB))
        expected_size = (image.width * 2, image.height * 2)
        if enhanced.size != expected_size:
            raise ValueError("Model did not return a 2× photo")
        alpha = rgba.getchannel("A")
        if alpha.getextrema() != (255, 255):
            enhanced.putalpha(alpha.resize(enhanced.size, Image.Resampling.BICUBIC))
        if Path(destination).suffix.lower() in (".jpg", ".jpeg"):
            enhanced.convert("RGB").save(destination, format="JPEG", quality=95, subsampling=0, icc_profile=profile)
        else:
            enhanced.save(destination, format="PNG", icc_profile=profile)


def probe_video(path, frames=False):
    command = ["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-show_streams", "-of", "json"]
    if frames:
        command += ["-select_streams", "v:0", "-show_frames"]
    return json.loads(subprocess.check_output([*command, str(path)], timeout=30))


def video_spec(source):
    metadata = probe_video(source)
    streams = [row for row in metadata["streams"] if row["codec_type"] == "video"]
    if len(streams) != 1:
        raise ValueError("Use a clip with a single video track")
    stream = streams[0]
    w, h = stream["width"], stream["height"]
    if (w * h > MAX_VIDEO_PIXELS or max(w, h) > MAX_EDGE or
            stream.get("sample_aspect_ratio", "1:1") not in ("1:1", "0:1", "N/A") or
            any(row.get("rotation") for row in stream.get("side_data_list", [])) or
            stream.get("disposition", {}).get("attached_pic") or
            stream.get("color_transfer") in ("smpte2084", "arib-std-b67")):
        raise ValueError("Use a non-rotated SDR clip with square pixels and at most 921,600 pixels per frame")
    rate = Fraction(stream["avg_frame_rate"])
    duration = float(stream["duration"])
    if not (0 < rate <= 30 and 0 < duration <= MAX_VIDEO_SECONDS):
        raise ValueError("Use a clip no longer than 15 seconds at up to 30 frames per second")
    frames = probe_video(source, frames=True)["frames"]
    stamps = [int(frame["best_effort_timestamp"]) for frame in frames]
    time_base = Fraction(stream["time_base"])
    if not stamps or len(stamps) > MAX_VIDEO_FRAMES or any(
        right <= left or abs((right - left) * time_base - 1 / rate) > time_base
        for left, right in zip(stamps, stamps[1:])
    ):
        raise ValueError("This pass requires constant-frame-rate video")
    audio = [row for row in metadata["streams"] if row["codec_type"] == "audio"]
    return w, h, rate, len(stamps), float(stream.get("start_time", 0)), audio


def upscale_video(source, destination, model):
    import numpy as np

    w, h, rate, frame_count, video_start, audio = video_spec(source)
    base = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error"]
    decode = [*base, "-protocol_whitelist", "file,pipe", "-i", str(source), "-map", "0:v:0", "-fps_mode", "passthrough",
              "-threads", "1", "-pix_fmt", "bgr24", "-f", "rawvideo", "pipe:1"]
    encode = [*base, "-f", "rawvideo", "-pixel_format", "bgr24",
              "-video_size", f"{w * 2}x{h * 2}", "-framerate", str(rate), "-i", "pipe:0",
              "-protocol_whitelist", "file,pipe", "-i", str(source), "-map", "0:v:0", "-map", "1:a?", "-map_metadata", "-1",
              "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", "-crf", "17",
              "-c:a", "copy", "-movflags", "+faststart", str(destination)]
    with subprocess.Popen(decode, stdout=subprocess.PIPE) as reader:
        with subprocess.Popen(encode, stdin=subprocess.PIPE) as writer:
            try:
                for _ in range(frame_count):
                    raw = reader.stdout.read(w * h * 3)
                    if len(raw) != w * h * 3:
                        raise ValueError("Decoder returned an incomplete frame")
                    frame = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3)
                    output = model.upsample(frame)
                    if output.shape != (h * 2, w * 2, 3):
                        raise ValueError("Model did not return a 2× video frame")
                    writer.stdin.write(output.tobytes())
                writer.stdin.close()
                if reader.stdout.read(1) or reader.wait(timeout=30) or writer.wait(timeout=30):
                    raise ValueError("FFmpeg failed or decoded an unexpected number of frames")
            finally:
                for process in (reader, writer):
                    if process.poll() is None:
                        process.kill()
    metadata = probe_video(destination)
    video = next(row for row in metadata["streams"] if row["codec_type"] == "video")
    output_audio = [row for row in metadata["streams"] if row["codec_type"] == "audio"]
    if len(output_audio) != len(audio) or any(
        before["codec_name"] != after["codec_name"] or
        abs(float(before["start_time"]) - video_start - float(after["start_time"]) +
            float(video.get("start_time", 0))) > 1 / rate or
        abs(float(before["duration"]) - float(after["duration"])) > 1 / rate
        for before, after in zip(audio, output_audio)
    ):
        raise ValueError("Enhanced clip did not preserve audio timing or stream format")
    if ((video["width"], video["height"]) != (w * 2, h * 2) or
            Fraction(video["avg_frame_rate"]) != rate or int(video["nb_frames"]) != frame_count):
        raise ValueError("Enhanced clip did not preserve frame rate, frame count, or audio tracks")


def generative_photo(source, enhanced, strength):
    """KV-008 generative detail (Real-ESRGAN + GFPGAN). Video stays on FSRCNN: about 9 s per
    640x480 frame on one vCPU, over an hour for a 15 s clip. Any failure (models missing,
    download or checksum error, time budget) leaves no output so FSRCNN runs instead."""
    import sys

    try:
        try:
            import generative_enhance
        except ImportError:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cloudflare"))
            import generative_enhance
        faces = generative_enhance.enhance_photo(source, enhanced, max(0.0, min(1.0, strength)))
        return f"{generative_enhance.MODEL_LABEL} ({faces} faces)"
    except Exception as exc:  # noqa: BLE001 - every failure falls back to FSRCNN
        Path(enhanced).unlink(missing_ok=True)
        print(f"Generative pass unavailable, using FSRCNN: {exc}", file=sys.stderr)
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=["photo", "video"])
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--generative", action="store_true",
                        help="Real-ESRGAN + GFPGAN for photos; falls back to FSRCNN if the models fail")
    parser.add_argument("--strength", type=float, default=0.8, help="GFPGAN face blend, 0 to 1")
    args = parser.parse_args()
    destination = args.destination
    allowed = (".png", ".jpg") if args.kind == "photo" else (".mp4",)
    extension = destination.suffix.lower()
    if extension not in allowed or destination.exists():
        parser.error(f"Choose a new output path ending in {' or '.join(allowed)}")
    label = "FSRCNN 2×"
    try:
        with TemporaryDirectory(prefix=".kv-sr-", dir=destination.parent) as directory:
            enhanced = Path(directory) / f"enhanced{extension}"
            if args.kind == "photo" and args.generative:
                label = generative_photo(args.source, enhanced, args.strength) or label
            if not enhanced.exists():
                enhance = upscale_photo if args.kind == "photo" else upscale_video
                enhance(args.source, enhanced, load_model())
            os.link(enhanced, destination)  # Atomic publish without overwriting a concurrent output.
    except (OSError, RuntimeError, ValueError, KeyError, ImportError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Super-resolution failed: {exc}\n")
    print(f"Enhanced with {label}: {destination}")


if __name__ == "__main__":
    main()
