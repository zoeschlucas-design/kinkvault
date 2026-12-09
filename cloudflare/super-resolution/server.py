from http.server import BaseHTTPRequestHandler, HTTPServer
import subprocess
import sys
from tempfile import TemporaryDirectory


class BenchmarkHandler(BaseHTTPRequestHandler):
    def reply(self, status, payload):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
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


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8080), BenchmarkHandler).serve_forever()
