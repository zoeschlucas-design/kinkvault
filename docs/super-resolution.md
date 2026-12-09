# KinkVault 2× super-resolution pilot

The offline processor runs a trained FSRCNN network locally on CPU. It creates a separate file, verifies the output, and refuses to overwrite any destination. It needs no account, model API key, or production database. Install the optional Python dependencies in an isolated environment and use FFmpeg 7 with FFprobe and libx264 for video.

```sh
python -m pip install -r scripts/requirements-super-resolution.txt
python scripts/super_resolution.py photo input.jpg enhanced.png
python scripts/super_resolution.py video input.mp4 enhanced.mp4
```

- Photos accept still images up to 2048 pixels on the long edge. Output is PNG with 2× the oriented dimensions. An alpha channel is preserved.
- Videos accept up to 15 seconds of constant-frame-rate SDR video, 30 fps, and 921,600 pixels per frame. Output is H.264 MP4. Audio must be supported by the MP4 container and retains its codec and timing within one source frame. Rotation, unusual pixel aspect ratios, and variable frame rates need separate handling.
- The video network runs per frame. Test representative motion for flicker and compare against the original at the same apparent size before enabling automatic playback of an enhanced version. The model can reconstruct plausible detail that was absent from the source.
- Production now runs this script inside the backend container for media cloudflare/media_quality.py flags as pixelated or blurry. See KV-008 in PROJECT_STATE.md. The older live photo upscaler replaces files and deletes the originals. To connect the new pipeline, first add durable job and variant records to MongoDB, preserve original and enhanced storage keys through deletion and rollback, and run bounded inference on a separate worker so uploads and feed requests keep their CPU. Verify thumbnail regeneration, private-media delivery, and selection of the original before enabling automatic upload jobs. Benchmark 4× separately.

The first synthetic 320 × 180 sample took 0.33 seconds for a photo and 2.28 seconds for a two-second clip on the development CPU, including process startup. Output was 640 × 360. The clip kept 48 frames at 24 fps, the compressed audio payload matched byte-for-byte, and both originals retained their source checksums. These timings do not predict production throughput.
