from http.server import BaseHTTPRequestHandler, HTTPServer
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


class BenchmarkHandler(BaseHTTPRequestHandler):
    def reply(self, status, payload, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path == "/health":
            self.reply(200, b'{"ok":true}')
        else:
            self.reply(404, b'{"error":"not found"}')

    def do_POST(self):
        if self.path == "/infer-photo":
            self.infer_photo()
            return
        if self.path != "/run":
            self.reply(404, b'{"error":"not found"}')
            return
        try:
            with TemporaryDirectory() as directory:
                result = subprocess.run(
                    [sys.executable, "benchmark.py", directory], check=True,
                    capture_output=True, timeout=45,
                )
        except (OSError, subprocess.SubprocessError) as error:
            print(f"Benchmark failed: {type(error).__name__}", flush=True)
            self.reply(500, b'{"error":"benchmark failed"}')
            return
        self.reply(200, result.stdout)


    def infer_photo(self):
        size = self.headers.get("Content-Length", "")
        if not size.isascii() or not size.isdecimal() or len(size) > 8 or not 0 < int(size) <= 5 * 1024 * 1024:
            self.reply(413, b'{"error":"expected a photo of up to 5 MiB"}')
            return
        self.connection.settimeout(10)
        try:
            with TemporaryDirectory() as directory:
                source = Path(directory) / "source"
                enhanced = Path(directory) / "enhanced.png"
                data = self.rfile.read(int(size))
                if len(data) != int(size):
                    self.reply(400, b'{"error":"incomplete photo"}')
                    return
                # Decode only the intended still-image formats. The subprocess
                # imposes the size limit and runs neural inference in isolation.
                if not (data.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")) or
                        (data.startswith(b"RIFF") and data[8:12] == b"WEBP")):
                    self.reply(415, b'{"error":"expected JPEG, PNG or WebP"}')
                    return
                source.write_bytes(data)
                subprocess.run([sys.executable, "super_resolution.py", "photo", str(source), str(enhanced)],
                               check=True, capture_output=True, timeout=30)
                if enhanced.stat().st_size > 24 * 1024 * 1024:
                    self.reply(413, b'{"error":"enhanced photo exceeds response limit"}')
                    return
                result = enhanced.read_bytes()
        except subprocess.TimeoutExpired:
            self.reply(504, b'{"error":"photo inference timed out"}')
            return
        except subprocess.CalledProcessError:
            self.reply(422, b'{"error":"photo could not be enhanced"}')
            return
        except OSError:
            self.reply(503, b'{"error":"photo inference unavailable"}')
            return
        self.reply(200, result, "image/png")


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8080), BenchmarkHandler).serve_forever()
