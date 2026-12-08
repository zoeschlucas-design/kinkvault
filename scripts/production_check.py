"""Check KinkVault production without credentials, writes, or logging content."""
import argparse
import http.client
import json
import time
from urllib.parse import urlsplit

HOST = "kinkvault.online"
CHECKS = (
    ("/", 200),
    ("/api/health", 200),
    ("/api/feed?limit=8", 200),
    ("/api/media?limit=8", 200),
    ("/api/conversations", 401),
    ("/api/auth/google/start", 302),
)


def probe(path, expected_status, expected_revision):
    start = time.monotonic()
    connection = http.client.HTTPSConnection(HOST, timeout=20)
    result = {"path": path}
    try:
        connection.request("GET", path, headers={"User-Agent": "KinkVault-Production-Check/1.0"})
        response = connection.getresponse()
        revision = response.getheader("X-KinkVault-Revision")
        result.update(status=response.status, revision=revision)
        problems = []
        if response.status != expected_status:
            problems.append("unexpected-status")
        if not revision or (expected_revision and revision != expected_revision):
            problems.append("revision-mismatch")
        if path == "/api/health" and response.status == 200:
            database = response.getheader("X-KinkVault-Database")
            if database != "mongo" or json.loads(response.read(4096)).get("ok") is not True:
                problems.append("mongo-health-unverified")
        if path.startswith(("/api/feed?", "/api/media?")) and response.status == 200:
            payload = json.loads(response.read(2 * 1024 * 1024))
            items = payload if isinstance(payload, list) else payload.get("items")
            if not isinstance(items, list) or not items:
                problems.append("empty-or-invalid-list")
            else:
                result["items"] = len(items)
        if path == "/api/auth/google/start" and response.status == 302:
            destination = urlsplit(response.getheader("Location", ""))
            if destination.scheme != "https" or destination.hostname != "accounts.google.com":
                problems.append("unexpected-oauth-destination")
        result["problems"] = problems
    except (OSError, ValueError, AttributeError, http.client.HTTPException) as error:
        result["problems"] = [type(error).__name__]
    finally:
        connection.close()
    result["elapsed_ms"] = round((time.monotonic() - start) * 1000)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", help="Expected full production commit SHA")
    revision = parser.parse_args().revision
    results = [probe(path, status, revision) for path, status in CHECKS]
    if len({result.get("revision") for result in results}) > 1:
        for result in results:
            result["problems"].append("mixed-revisions")
    for result in results:
        print(json.dumps(result, sort_keys=True))
    return int(any(result["problems"] for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
