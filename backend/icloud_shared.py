"""Public Apple Shared Album client. Album links and signed URLs stay out of media records."""
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.parse import unquote, urlsplit

import requests

BASE62 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
MAX_ITEMS = 5000
PAGE_SIZE = 100
MAX_FILE_BYTES = 1024 ** 3
TOKEN = re.compile(r"[A-D][A-Za-z0-9]{7,127}")
STREAM_HOST = re.compile(r"p[0-9]{2,4}-sharedstreams\.icloud\.com")
ASSET_HOST = re.compile(r"(?:[a-z0-9-]+\.)+icloud-content\.com")
CLOUDKIT_HOST = "ckdatabasews.icloud.com"
CLOUDKIT_PARTITION = re.compile(r"https://p[0-9]{1,4}-ckdatabasews\.icloud\.com(?::443)?")
CLOUDKIT_LINK = re.compile(r"/shared/album/([A-Za-z0-9_-]{10,128})/?")
MIME_EXT = {
    "image/jpeg": "jpg", "image/png": "png", "image/gif": "gif",
    "image/heic": "heic", "image/heif": "heif", "image/webp": "webp", "image/avif": "avif",
    "video/mp4": "mp4", "video/quicktime": "mov",
}


class AlbumError(ValueError):
    pass


def parse_link(value):
    try:
        url = urlsplit(value.strip())
        modern = CLOUDKIT_LINK.fullmatch(url.path)
        if url.scheme == "https" and url.netloc == "photos.icloud.com" and modern:
            return modern.group(1), CLOUDKIT_HOST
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


def _cloudkit_json(client, base, route, params, body):
    endpoint = f"{base}/database/1/com.apple.photos.cloud/production/{route}"
    headers = {"Content-Type": "text/plain", "Origin": "https://photos.icloud.com"}
    with client.post(endpoint, json=body, params=params, headers=headers, timeout=(5, 15),
                     allow_redirects=False, stream=True) as response:
        if response.status_code != 200:
            raise AlbumError("Apple could not open this album through its public link.")
        data = bytearray()
        started = time.monotonic()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > 8 * 1024 * 1024 or time.monotonic() - started > 25:
                raise AlbumError("Apple’s Shared Album response exceeded the import limits.")
    return json.loads(data)


def _cloudkit_resource(fields, *names):
    for name in names:
        resource = fields.get(name, {}).get("value") or {}
        url = urlsplit(resource.get("downloadURL", ""))
        if url.scheme == "https" and ASSET_HOST.fullmatch(url.netloc):
            size = _positive_int(resource.get("size") or fields.get(name[:-3] + "FileSize", {}).get("value"))
            return url.geturl(), size or None
    return None, None


def _enumerate_cloudkit_album(client, token, selected, page_state):
    params = {"sharing_url_key": token, "remapEnums": "true"}
    resolved = _cloudkit_json(client, f"https://{CLOUDKIT_HOST}", "public/records/resolve",
                              params, {"shortGUIDs": [{"value": token}]})
    results = resolved.get("results") or []
    share = results[0] if results else {}
    anonymous = share.get("anonymousPublicAccess") or {}
    partition = anonymous.get("databasePartition", "")
    if (share.get("requireAppleLogin") or not CLOUDKIT_PARTITION.fullmatch(partition)
            or not anonymous.get("token") or not share.get("zoneID")):
        raise AlbumError("Apple did not grant anonymous access to this Shared Album.")

    params = {**params, "publicAccessAuthToken": anonymous["token"]}
    body = {"query": {"recordType": "CPLAssetAndMasterByAssetDateWithoutHiddenOrDeleted",
                      "filterBy": [{"fieldName": "direction", "comparator": "EQUALS",
                                    "fieldValue": {"value": "DESCENDING", "type": "STRING"}}]},
            "zoneID": share["zoneID"], "resultsLimit": 100,
            "desiredKeys": ["resVidMedRes", "resVidSmallRes", "resOriginalRes", "videoFrameRate",
                            "resJPEGMedRes", "resJPEGThumbRes"]}
    wanted = set(selected) if selected is not None else None
    include_assets = wanted is not None or bool((page_state or {}).get("include_assets"))
    marker = page_state.get("cursor") if page_state is not None else None
    offset = page_state.get("offset", 0) if page_state is not None else 0
    if marker:
        body["continuationMarker"] = marker
    items = []
    seen = set()
    for _ in range(1 if page_state is not None else 110):
        page = _cloudkit_json(client, partition, "shared/records/query", params, body)
        if not isinstance(page.get("records"), list):
            raise AlbumError("Apple did not return the public album’s media.")
        for record in page["records"]:
            name = record.get("recordName")
            if record.get("recordType") != "CPLMaster" or record.get("deleted") or not name:
                continue
            file_id = hashlib.sha256(name.encode()).hexdigest()
            if file_id in seen:
                continue
            fields = record.get("fields") or {}
            video_url, video_size = _cloudkit_resource(fields, "resVidMedRes", "resVidSmallRes")
            video = bool(video_url) or bool(fields.get("videoFrameRate", {}).get("value"))
            asset, size = (video_url, video_size) if video else _cloudkit_resource(
                fields, "resJPEGMedRes", "resOriginalRes")
            if not asset:
                continue
            seen.add(file_id)
            if wanted is None or file_id in wanted:
                label = "Video" if video else "Photo"
                item = {"file_id": file_id, "name": f"{label} {offset + len(seen)}",
                        "media_type": "video" if video else "image", "size": size}
                if include_assets:
                    item.update(asset_url=asset, cloudkit=True)
                elif len(items) < 50:
                    item["thumbnail"] = _cloudkit_resource(fields, "resJPEGThumbRes", "resJPEGMedRes")[0]
                items.append(item)
            if offset + len(seen) >= MAX_ITEMS:
                break
        marker = page.get("continuationMarker")
        if not marker or marker == body.get("continuationMarker") or len(seen) >= MAX_ITEMS or (
                wanted is not None and wanted <= seen):
            break
        body["continuationMarker"] = marker
    if wanted is not None and wanted != {item["file_id"] for item in items}:
        raise AlbumError("Some selected items are no longer in the Shared Album. Preview it again.")
    if page_state is not None and marker and marker != page_state.get("cursor") and offset + len(seen) < MAX_ITEMS:
        page_state["next"] = {"cursor": marker, "offset": offset + len(seen)}
    fields = share.get("share", {}).get("fields", {})
    title = fields.get("cloudkit.title", {}).get("value")
    return str(title or "iCloud Shared Album")[:200], items


def _enumerate_album(client, link, selected=None, page_state=None):
    token, host = parse_link(link)
    if host == CLOUDKIT_HOST:
        return _enumerate_cloudkit_album(client, token, selected, page_state)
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
    if page_state is not None and wanted is None:
        offset = page_state.get("offset", 0)
        end = offset + PAGE_SIZE
        if end < len(output):
            page_state["next"] = {"offset": end}
        output = output[offset:end]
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


def list_album(link, selected=None, page=None, *, include_assets=False):
    page_state = dict(page) if page is not None else None
    if include_assets and page_state is not None:
        page_state["include_assets"] = True
    try:
        with requests.Session() as client:
            title, media = _enumerate_album(client, link, selected, page_state)
    except (requests.RequestException, TypeError, KeyError, AttributeError, ValueError) as error:
        if isinstance(error, AlbumError):
            raise
        raise AlbumError("Apple’s Shared Album service did not respond as expected.") from None
    return {"status": "ok", "source_title": title, "next_page": (page_state or {}).get("next"), "items": [
        {key: value for key, value in item.items() if key not in {"variants", "poster"}} for item in media
    ]}


def iter_album_batches(link, cancelled, media_type=None):
    """Yield each unique page with the cursor needed to refresh expired URLs."""
    modern = parse_link(link)[1] == CLOUDKIT_HOST
    page = {}
    seen = set()
    for _ in range(200):
        if cancelled():
            return
        album = list_album(link, page=page, include_assets=modern)
        if cancelled():
            return
        preview_next = album.get("next_page")
        ids = [item["file_id"] for item in album["items"] if item["file_id"] not in seen]
        if ids:
            if not modern:
                album = list_album(link, ids, page=page)
            batch = [item for item in album["items"] if item["file_id"] not in seen]
            batch = batch[:MAX_ITEMS - len(seen)]
            seen.update(item["file_id"] for item in batch)
            matching = [item for item in batch if media_type is None or item["media_type"] == media_type]
            if matching:
                yield album["source_title"], page, matching
        next_page = preview_next
        if not next_page or next_page == page or len(seen) >= MAX_ITEMS:
            return
        page = next_page



def download_file(item, tmpdir, progress=None, *, album_link=None, page=None):
    try:
        return _download_file(item, tmpdir, progress)
    except ExpiredAsset:
        if not album_link:
            raise AlbumError("The iCloud media link expired.") from None
        args = (album_link, [item["file_id"]])
        refreshed = (list_album(*args, page=page) if page is not None else list_album(*args))["items"][0]
        try:
            return _download_file(refreshed, tmpdir, progress)
        except ExpiredAsset:
            raise AlbumError("The iCloud media link expired.") from None


class ExpiredAsset(Exception):
    pass


def _cloudkit_content_type(header):
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "image/webp"
    if header[4:8] != b"ftyp":
        return ""
    size = int.from_bytes(header[:4], "big")
    brands = {header[8:12]} | {header[i:i+4] for i in range(16, min(size, len(header), 128), 4)}
    if brands & {b"avif", b"avis"}:
        return "image/avif"
    if brands & {b"heic", b"heix", b"hevc", b"hevx"}:
        return "image/heic"
    if brands & {b"mif1", b"msf1"}:
        return "image/heif"
    if b"qt  " in brands:
        return "video/quicktime"
    if brands & {b"isom", b"iso2", b"mp41", b"mp42", b"avc1", b"M4V ", b"dash"}:
        return "video/mp4"
    return ""



def _download_file(item, tmpdir, progress):
    try:
        url = urlsplit(item["asset_url"])
        if url.scheme != "https" or not ASSET_HOST.fullmatch(url.netloc):
            raise AlbumError("Unrecognized Apple media host.")
        with requests.get(url.geturl(), timeout=(5, 30), stream=True, allow_redirects=False) as response:
            if response.status_code in (401, 403, 404):
                raise ExpiredAsset
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
            chunks = response.iter_content(1024 * 1024)
            first_chunk = b""
            if response.status_code == 200 and item.get("cloudkit") and content_type == "application/octet-stream":
                first_chunk = next(chunks, b"")
                content_type = _cloudkit_content_type(first_chunk)
            ext = MIME_EXT.get(content_type)
            if response.status_code != 200 or not ext or not content_type.startswith(item["media_type"] + "/"):
                raise AlbumError("Apple did not return a supported media file.")
            size = _positive_int(response.headers.get("Content-Length"))
            if size > MAX_FILE_BYTES:
                raise AlbumError("This iCloud file exceeds the 1 GiB import limit.")
            path = Path(tmpdir) / f"icloud.{ext}"
            total = len(first_chunk)
            started = last_report = time.monotonic()
            with path.open("wb") as handle:
                handle.write(first_chunk)
                for chunk in chunks:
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
