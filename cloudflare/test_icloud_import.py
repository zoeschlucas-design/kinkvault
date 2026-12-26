import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend import icloud_shared as icloud


LINK = "https://www.icloud.com/sharedalbum/#B1Aexample"
MANIFEST = {"streamName": "Sample album", "photos": [
    {"photoGuid": "photo-1", "derivatives": {"small": {"checksum": "small", "width": 200},
                                            "large": {"checksum": "large", "width": 1600, "height": 900}}},
    {"photoGuid": "video-1", "mediaAssetType": "video", "derivatives": {
        "PosterFrame": {"checksum": "poster"}, "720p": {"checksum": "video", "width": 1280, "height": 720},
    }},
]}
ASSETS = {"items": {key: {"url_location": "apple", "url_path": "/" + key}
                    for key in ("small", "large", "poster", "video")},
          "locations": {"apple": {"hosts": ["example.invalid", "cvws.icloud-content.com"]}}}


class SharedAlbumTests(unittest.TestCase):
    def test_apple_public_link_and_partition(self):
        self.assertEqual(icloud.parse_link(LINK + ";photo-1"),
                         ("B1Aexample", "p72-sharedstreams.icloud.com"))
        for url in ("http://www.icloud.com/sharedalbum/#B1Aexample",
                    "https://www.icloud.com.evil.test/sharedalbum/#B1Aexample",
                    "https://www.icloud.com/photos/#B1Aexample",
                    "https://www.icloud.com/sharedalbum/#B1A..%2Fexample"):
            with self.subTest(url=url), self.assertRaises(icloud.AlbumError):
                icloud.parse_link(url)

    def test_modern_album_paginates_and_keeps_signed_downloads_out_of_preview(self):
        link = "https://photos.icloud.com/shared/album/0Synthetic_public-link"
        resolved = {"results": [{"zoneID": {"zoneName": "example"}, "anonymousPublicAccess": {
            "databasePartition": "https://p149-ckdatabasews.icloud.com:443", "token": "example",
        }}]}
        record = {"recordType": "CPLMaster", "recordName": "sample", "fields": {
            "resVidMedRes": {"value": {"downloadURL": "https://cvws.icloud-content.com/video", "size": 12}},
            "resJPEGThumbRes": {"value": {"downloadURL": "https://cvws.icloud-content.com/thumb"}},
        }}
        pages = [{"records": [], "continuationMarker": "next"}, {"records": [record]}]
        with patch.object(icloud, "_cloudkit_json", side_effect=[resolved, *pages]) as request:
            preview = icloud.list_album(link)["items"][0]
            self.assertEqual(request.call_args.args[-1]["continuationMarker"], "next")
        self.assertEqual(preview["media_type"], "video")
        self.assertTrue(preview["thumbnail"].endswith("/thumb"))
        self.assertNotIn("asset_url", preview)
        with patch.object(icloud, "_cloudkit_json", side_effect=[resolved, *pages]):
            selected = icloud.list_album(link, [preview["file_id"]])["items"][0]
        self.assertTrue(selected["asset_url"].endswith("/video"))
        with self.assertRaises(icloud.AlbumError):
            icloud.parse_link(link.replace("photos.icloud.com", "photos.icloud.com.example.org"))

    def test_entire_album_streams_unique_items_and_preserves_refresh_pages(self):
        link = "https://photos.icloud.com/shared/album/0Synthetic_public-link"
        next_page = {"cursor": "next", "offset": 1}
        first = {"file_id": "one", "name": "Photo 1"}
        second = {"file_id": "two", "name": "Photo 2"}
        with patch.object(icloud, "list_album", side_effect=[
            {"source_title": "Album", "items": [first], "next_page": next_page},
            {"source_title": "Album", "items": [first, second], "next_page": None},
        ]) as lookup:
            batches = list(icloud.iter_album_batches(link, lambda: False))
        self.assertEqual(batches, [("Album", {}, [first]), ("Album", next_page, [second])])
        lookup.assert_called_with(link, page=next_page, include_assets=True)
        with patch.object(icloud, "list_album") as lookup:
            self.assertEqual(list(icloud.iter_album_batches(link, lambda: True)), [])
            lookup.assert_not_called()

    def test_cloudkit_binary_photo_formats(self):
        self.assertEqual(icloud._cloudkit_content_type(b"\x89PNG\r\n\x1a\n"), "image/png")
        self.assertEqual(icloud._cloudkit_content_type(b"\x00\x00\x00\x18ftypmif1\x00\x00\x00\x00heicmif1"), "image/heic")
        self.assertEqual(icloud._cloudkit_content_type(b"RIFF\x00\x00\x00\x00WEBP"), "image/webp")
        self.assertEqual(icloud._cloudkit_content_type(b"unknown"), "")

    def test_entire_album_photos_filter_skips_video_only_pages(self):
        photo = {"file_id": "photo", "media_type": "image"}
        video = {"file_id": "video", "media_type": "video"}
        next_page = {"offset": 1, "cursor": "next"}
        with patch.object(icloud, "list_album", side_effect=[
            {"source_title": "Album", "items": [video], "next_page": next_page},
            {"source_title": "Album", "items": [photo, video], "next_page": None},
        ]):
            batches = list(icloud.iter_album_batches(
                "https://photos.icloud.com/shared/album/0Synthetic_public-link", lambda: False, "image"))
        self.assertEqual(batches, [("Album", next_page, [photo])])

    def test_preview_returns_thumbnails_without_download_urls(self):
        with patch.object(icloud, "_apple_json", side_effect=[("host", MANIFEST), ("host", ASSETS)]):
            result = icloud.list_album(LINK)
        self.assertEqual(result["source_title"], "Sample album")
        self.assertEqual([item["thumbnail"].rsplit("/", 1)[1] for item in result["items"]], ["small", "poster"])
        self.assertTrue(all("asset_url" not in item for item in result["items"]))

    def test_import_resolves_only_selected_video_and_uses_video_derivative(self):
        with patch.object(icloud, "_apple_json", side_effect=[("host", MANIFEST), ("host", ASSETS)]) as apple:
            result = icloud.list_album(LINK, ["video-1"])
        self.assertEqual(apple.call_args.args[-1],
                         {"photoGuids": ["video-1"], "derivatives": {"video-1": ["video"]}})
        self.assertEqual(result["items"][0]["asset_url"], "https://cvws.icloud-content.com/video")
        with patch.object(icloud, "_apple_json", return_value=("host", MANIFEST)), self.assertRaises(icloud.AlbumError):
            icloud.list_album(LINK, ["gone"])

    def test_reject_non_apple_asset_and_refresh_expired_url(self):
        with tempfile.TemporaryDirectory() as tmpdir, self.assertRaises(icloud.AlbumError):
            icloud.download_file({"asset_url": "https://icloud-content.com.evil.test/sample"}, tmpdir)
        item = {"asset_url": "https://cvws.icloud-content.com/video", "media_type": "video",
                "file_id": "video-1", "name": "Sample"}
        fresh = {**item, "asset_url": "https://cvws.icloud-content.com/new"}
        expired = Mock(status_code=403)
        valid = Mock(status_code=200, headers={"Content-Type": "video/mp4", "Content-Length": "4"})
        valid.iter_content.return_value = [b"data"]
        from contextlib import nullcontext

        with (tempfile.TemporaryDirectory() as tmpdir,
              patch.object(icloud.requests, "get", side_effect=[nullcontext(expired), nullcontext(valid)]) as get,
              patch.object(icloud, "list_album", return_value={"items": [fresh]}) as lookup):
            result = icloud.download_file(item, tmpdir, album_link=LINK)
            self.assertEqual(Path(result["path"]).read_bytes(), b"data")
        lookup.assert_called_once_with(LINK, ["video-1"])
        self.assertEqual(get.call_args.args[0], fresh["asset_url"])
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
