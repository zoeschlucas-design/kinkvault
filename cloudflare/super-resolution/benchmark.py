"""Run fixed synthetic FSRCNN workloads and print only aggregate metrics."""

import hashlib
import json
from pathlib import Path
import resource
import subprocess
import sys
import time

from PIL import Image, ImageDraw

from super_resolution import load_model, probe_video, upscale_photo, upscale_video


def timed(operation, *args):
    start = time.perf_counter()
    operation(*args)
    return round(time.perf_counter() - start, 3)


def audio_hash(path):
    return subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", str(path),
        "-map", "0:a:0", "-c:a", "copy", "-f", "hash", "-",
    ], timeout=10)


def run(directory):
    source_photo = directory / "photo.png"
    output_photo = directory / "photo-2x.png"
    source_video = directory / "clip.mp4"
    output_video = directory / "clip-2x.mp4"
    image = Image.new("RGB", (640, 360), (40, 29, 31))
    draw = ImageDraw.Draw(image)
    for y in range(12, 325, 9):
        draw.line((12, y, 618, y + 16), fill=(232, 173, 146), width=2)
    image.save(source_photo)
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "2",
        "-c:v", "libx264", "-threads", "2", "-c:a", "aac", str(source_video),
    ], check=True, timeout=12)
    originals = [hashlib.sha256(path.read_bytes()).digest() for path in (source_photo, source_video)]
    started = time.perf_counter()
    model = load_model()
    model_seconds = round(time.perf_counter() - started, 3)
    photo_seconds = timed(upscale_photo, source_photo, output_photo, model)
    video_seconds = timed(upscale_video, source_video, output_video, model)
    if originals != [hashlib.sha256(path.read_bytes()).digest() for path in (source_photo, source_video)]:
        raise ValueError("The original changed")
    if audio_hash(source_video) != audio_hash(output_video):
        raise ValueError("The audio payload changed")
    stream = next(row for row in probe_video(output_video)["streams"] if row["codec_type"] == "video")
    with Image.open(output_photo) as result:
        photo_size = list(result.size)
    return {
        "model": "FSRCNN 2x",
        "model_load_seconds": model_seconds,
        "photo": {"seconds": photo_seconds, "input": [640, 360], "output": photo_size},
        "video": {"seconds": video_seconds, "input": [320, 180], "output": [stream["width"], stream["height"]],
                  "frame_rate": stream["avg_frame_rate"], "frames": int(stream["nb_frames"]),
                  "audio_payload_identical": True},
        "inference_process_peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
        "originals_unchanged": True,
    }


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1]))))
