"""Run after --prepare-mongo-only with the pinned model, ONNX Runtime and FFmpeg."""
import asyncio
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch, Mock

import numpy as np
from bson import ObjectId
from mongomock_motor import AsyncMongoMockClient
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/".cloud-native"/"backend"))
import mobile
import mobile_scan as scan


async def check():
    db = AsyncMongoMockClient().test
    api = Mock(db=db)
    doc = dict(_id=ObjectId(), storage_path="test.png", media_type="image", title="Original",
               tags=["explicit"], author_id=str(ObjectId()))
    await db.media.insert_one(doc)
    await db.media.insert_one({**doc, "_id": ObjectId(), "is_private": True})
    await scan.enqueue_page(db, True)
    assert await db.mobile_scans.count_documents({}) == 1
    assert "path" not in mobile.project(doc)
    with patch.object(scan, "scan", return_value="clear"):
        assert await scan.process(api, False)
        assert scan.recently_processed()
        assert not await scan.process(api, False)
    states = await scan.decisions(db, [doc])
    assert mobile.project(doc, decisions=states)["path"] == "/api/files/test.png"
    assert "path" not in mobile.project({**doc, "assets": [{"storage_path": "2.png"}]}, decisions=states)
    assert "path" not in mobile.project({**doc, "hidden": True}, decisions=states)
    assert "path" not in mobile.project({**doc, "ios_restricted_revision": mobile.digest(doc)}, decisions=states)
    await db.media.update_one({"_id":doc["_id"]}, {"$set":{"storage_path":"another.png"}})
    doc["storage_path"]="another.png"
    assert "path" not in mobile.project(doc, decisions=states)
    await scan.decisions(db, [doc])
    with patch.object(scan, "scan", return_value="explicit"):
        assert await scan.process(api, False)
    states = await scan.decisions(db, [doc])
    doc["ios_revision"] = mobile.digest(doc)
    projected = mobile.project(doc, decisions=states)
    assert projected["ios_state"] == "restricted"
    assert not {"path","tags","explicit","body"} & projected.keys()
    assert projected["title"] != doc["title"]
    assert (await db.media.find_one({"_id":doc["_id"]}))["tags"] == ["explicit"]
    doc.pop("ios_revision")
    doc["storage_path"] = "failed.jpg"
    await db.media.update_one({"_id": doc["_id"]}, {"$set": {"storage_path":doc["storage_path"]}})
    await scan.decisions(db, [doc])
    with patch.object(scan, "scan", side_effect=ValueError):
        assert await scan.process(api, False)
    assert mobile.project(doc, decisions=await scan.decisions(db, [doc]))["ios_state"] == "pending"
    print("PASS queue, private posts, revision changes, manual blocks, AI restrictions, error handling")


def inference():
    with tempfile.TemporaryDirectory() as tmp:
        image = Path(tmp)/"blank.png"
        Image.new("RGB", (480, 360), "blue").save(image)
        assert scan.classify(image, False) == "clear"
        video = Path(tmp)/"clip.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=blue:s=320x240:r=4:d=1",
                        "-c:v", "mpeg4", str(video)], check=True)
        assert scan.classify(video, True) == "clear"
        with patch.object(scan, "score", side_effect=[0, 0, 0, .8]) as score:
            assert scan.classify(video, True) == "explicit" and score.call_count == 4
        with patch.object(scan, "score", return_value=.22):
            assert scan.classify(image, False) == "review"
        with patch.object(scan, "detector") as fake:
            result = np.zeros((1,22,1))
            fake.return_value.run.return_value = [result]
            for label in range(18):
                result.fill(0)
                result[0, 4+label, 0] = .95
                assert (scan.classify(image, False) == "explicit") == (label in (4,14))
        api = Mock()
        api._norm_key = lambda x: x
        client = api.init_storage()
        client.head_object.return_value = {"ContentLength": 1, "ETag": "abc"}
        client.download_file.side_effect = lambda bucket,key,path: Path(path).write_bytes(b"x")
        with patch.dict(os.environ, R2_BUCKET_NAME="mock"), patch.object(scan, "classify", side_effect=["clear","explicit"]):
            assert scan.scan(api, {"storage_path":"a", "assets":[{"storage_path":"a"},{"storage_path":"b"}]}) == "explicit"
        print("PASS real model on neutral image and video, simulated class scores, final-frame match, multi-asset restriction")


if __name__ == "__main__":
    inference()
    asyncio.run(check())
