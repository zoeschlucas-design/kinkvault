"""Public Apple Shared Album client. Album links and signed URLs stay out of media records."""
import json
from pathlib import Path
import re
import time
from urllib.parse import unquote, urlsplit

import requests

BASE62 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
MAX_ITEMS = 500
MAX_FILE_BYTES = 1024 ** 3
TOKEN = re.compile(r"[A-D][A-Za-z0-9]{7,127}")
STREAM_HOST = re.compile(r"p[0-9]{2,4}-sharedstreams\.icloud\.com")
ASSET_HOST = re.compile(r"(?:[a-z0-9-]+\.)+icloud-content\.com")
MIME_EXT = {
    "image/jpeg": "jpg", "image/png": "png", "image/gif": "gif",
    "image/heic": "heic", "image/heif": "heif", "image/webp": "webp",
    "video/mp4": "mp4", "video/quicktime": "mov",
}


class AlbumError(ValueError):
    pass


def parse_link(value):
    try:
        url = urlsplit(value.strip())
        token = unquote(url.fragment).split(";", 1)[0]
        if (url.scheme == "https" and url.netloc in ("www.icloud.com", "icloud.com")
                and url.path.rstrip("/") in ("/sharedalbum", "/sharedstreams")
                and not url.query and TOKEN.fullmatch(token)):
            digits = token[1:2] if token.startswith("A") else token[1:3]
            partition = 0
            for digit in digits:
                partition = partition * 62 + BASE62.index(digit)
            return token, f"p{partition:02}-sharedstreams.icloud.com"
    except (AttributeError, ValueError):
        pass
    raise AlbumError("Paste a public iCloud Shared Album website link from Photos.")


def _apple_json(client, host, token, action, payload):
    for _ in range(2):
        with client.post(f"https://{host}/{token}/sharedstreams/{action}", json=payload,
                         timeout=(5, 15), allow_redirects=False, stream=True) as response:
            if response.status_code not in (200, 330):
                raise AlbumError("Apple could not open this album. Check that Public Website is enabled.")
            data = bytearray()
            started = time.monotonic()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > 8 * 1024 * 1024 or time.monotonic() - started > 25:
                    raise AlbumError("Apple’s Shared Album response exceeded the import limits.")
            result = json.loads(data)
            if not isinstance(result, dict):
                raise AlbumError("Apple returned an unexpected Shared Album response.")
            if response.status_code == 200:
                return host, result
            host = result.get("X-Apple-MMe-Host") or ""
            if not isinstance(host, str) or not STREAM_HOST.fullmatch(host):
                break
    raise AlbumError("Apple could not route this Shared Album link.")


def _positive_int(value):
    try:
        return max(0, int(value))
    except (ValueError, TypeError):
        return 0


def _variants(derivatives):
    if not isinstance(derivatives, dict):
        return []
    variants = [(entry["checksum"], _positive_int(entry.get("width")) * _positive_int(entry.get("height")),
                 _positive_int(entry.get("fileSize")))
                for name, entry in derivatives.items()
                if name.lower() != "posterframe" and isinstance(entry, dict)
                and isinstance(entry.get("checksum"), str) and entry["checksum"]]
    return sorted(variants, key=lambda item: (item[1], item[2]))


def _asset_url(response, checksum):
    asset = response.get("items", {}).get(checksum) or {}
    location = response.get("locations", {}).get(asset.get("url_location")) or {}
    path = asset.get("url_path")
    if not isinstance(path, str) or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return None
    for host in location.get("hosts") or []:
        if isinstance(host, str) and ASSET_HOST.fullmatch(host):
            return f"https://{host}{path}"
    return None


def _enumerate_album(client, link, selected=None):
    token, host = parse_link(link)
    host, manifest = _apple_json(client, host, token, "webstream", {"streamCtag": None})
    photos = manifest.get("photos")
    if not isinstance(photos, list):
        raise AlbumError("Apple did not return any Shared Album media.")
    wanted = set(selected) if selected is not None else None
    output = []
    seen = set()
    for position, photo in enumerate(photos, start=1):
        if not isinstance(photo, dict):
            continue
        guid = photo.get("photoGuid")
        if not isinstance(guid, str) or not re.fullmatch(r"[A-Za-z0-9-]{1,128}", guid) or photo.get("deleted"):
            continue
        video = photo.get("mediaAssetType") == "video"
        derivatives = photo.get("derivatives") or {}
        variants = _variants(derivatives)
        if not variants or guid in seen or (wanted is not None and guid not in wanted):
            continue
        preview = variants[0][0]
        if video and isinstance(derivatives, dict):
            preview = (derivatives.get("PosterFrame") or {}).get("checksum")
        label = "Video" if video else "Photo"
        title = photo.get("caption") or f"{label} {position}"
        seen.add(guid)
        output.append({"file_id": guid, "name": str(title)[:200], "media_type": "video" if video else "image",
                       "size": variants[-1][2] or None, "variants": variants, "poster": preview})
        if len(output) >= MAX_ITEMS:
            break
    if wanted is not None and wanted != {item["file_id"] for item in output}:
        raise AlbumError("Some selected items are no longer in the Shared Album. Preview it again.")

    # Preview the first 50 thumbnails. When importing, resolve fresh URLs only for the chosen items.
    lookup = output if wanted is not None else output[:50]
    for offset in range(0, len(lookup), 25):
        batch = lookup[offset:offset + 25]
        payload = {"photoGuids": [item["file_id"] for item in batch]}
        if wanted is not None:
            payload["derivatives"] = {item["file_id"]: [variant[0] for variant in item["variants"][-3:]]
                                      for item in batch}
        host, result = _apple_json(client, host, token, "webasseturls", payload)
        for item in batch:
            if wanted is None:
                item["thumbnail"] = _asset_url(result, item["poster"])
            else:
                for checksum, _, size in reversed(item["variants"][-3:]):
                    url = _asset_url(result, checksum)
                    if url:
                        item["asset_url"] = url
                        item["size"] = size or None
                        break
                if "asset_url" not in item:
                    raise AlbumError("Apple could not provide all selected files. Preview the album again.")
    title = manifest.get("streamName")
    return str(title or "iCloud Shared Album")[:200], output


def list_album(link, selected=None):
    try:
        with requests.Session() as client:
            title, media = _enumerate_album(client, link, selected)
    except (requests.RequestException, TypeError, KeyError, AttributeError, ValueError) as error:
        if isinstance(error, AlbumError):
            raise
        raise AlbumError("Apple’s Shared Album service did not respond as expected.") from None
    return {"status": "ok", "source_title": title, "items": [
        {key: value for key, value in item.items() if key not in {"variants", "poster"}} for item in media
    ]}


def download_file(item, tmpdir, progress=None, *, album_link=None):
    try:
        return _download_file(item, tmpdir, progress)
    except ExpiredAsset:
        if not album_link:
            raise AlbumError("The iCloud media link expired.") from None
        refreshed = list_album(album_link, [item["file_id"]])["items"][0]
        try:
            return _download_file(refreshed, tmpdir, progress)
        except ExpiredAsset:
            raise AlbumError("The iCloud media link expired.") from None


class ExpiredAsset(Exception):
    pass


def _download_file(item, tmpdir, progress):
    try:
        url = urlsplit(item["asset_url"])
        if url.scheme != "https" or not ASSET_HOST.fullmatch(url.netloc):
            raise AlbumError("Unrecognized Apple media host.")
        with requests.get(url.geturl(), timeout=(5, 30), stream=True, allow_redirects=False) as response:
            if response.status_code in (401, 403, 404):
                raise ExpiredAsset
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
            ext = MIME_EXT.get(content_type)
            if response.status_code != 200 or not ext or not content_type.startswith(item["media_type"] + "/"):
                raise AlbumError("Apple did not return a supported media file.")
            size = _positive_int(response.headers.get("Content-Length"))
            if size > MAX_FILE_BYTES:
                raise AlbumError("This iCloud file exceeds the 1 GiB import limit.")
            path = Path(tmpdir) / f"icloud.{ext}"
            total = 0
            started = last_report = time.monotonic()
            with path.open("wb") as handle:
                for chunk in response.iter_content(1024 * 1024):
                    total += len(chunk)
                    now = time.monotonic()
                    if total > MAX_FILE_BYTES or now - started > 600:
                        raise AlbumError("This iCloud file exceeded the import limits.")
                    handle.write(chunk)
                    if progress and now - last_report >= 1:
                        progress(total, size)
                        last_report = now
            if not total or (size and total != size):
                raise AlbumError("Apple returned an incomplete media file.")
            return {"path": str(path), "ext": ext, "media_type": item["media_type"],
                    "content_type": content_type, "title": item["name"]}
    except (requests.RequestException, OSError, KeyError, ValueError) as error:
        if isinstance(error, AlbumError):
            raise
        raise AlbumError("Could not download the iCloud media file.") from None
