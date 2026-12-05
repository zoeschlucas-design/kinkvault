"""The public file lookup has to be an index search, or the Worker must not use it."""
import importlib
import os
import sqlite3
import unittest

ROOT_SQL = (
    "SELECT document_id AS id, payload FROM recovery_documents "
    "WHERE collection = ? AND json_extract(payload, '$.storage_path') = ? LIMIT 6"
)
PREVIEW_SQL = (
    "SELECT document_id AS id, payload, deleted FROM preview_documents "
    "WHERE collection = ? AND json_extract(payload, '$.storage_path') = ? LIMIT 6"
)
OVERLAY_SQL = (
    "SELECT payload, deleted FROM preview_documents WHERE collection = ? AND document_id = ? LIMIT 1"
)


def plan(db, sql, binds):
    rows = db.execute("EXPLAIN QUERY PLAN " + sql, binds).fetchall()
    return "\n".join(row[-1] for row in rows)


class FileLookupIndexTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute(
            "CREATE TABLE recovery_documents (collection TEXT, document_id TEXT, payload TEXT)"
        )
        self.db.execute(
            "CREATE TABLE preview_documents (collection TEXT, document_id TEXT, payload TEXT, deleted INTEGER, "
            "UNIQUE(collection, document_id))"
        )
        self.db.execute(
            "CREATE INDEX recovery_file_storage_path ON recovery_documents(collection, json_extract(payload, '$.storage_path'))"
        )
        self.db.execute(
            "CREATE INDEX preview_file_storage_path ON preview_documents(collection, json_extract(payload, '$.storage_path'))"
        )
        self.db.execute(
            "CREATE INDEX recovery_file_thumb_path ON recovery_documents(collection, json_extract(payload, '$.thumb_path'))"
        )

    def test_storage_path_uses_index(self):
        recovered = plan(self.db, ROOT_SQL, ("media", "kinkvault/uploads/a.jpg"))
        preview = plan(self.db, PREVIEW_SQL, ("avatars", "kinkvault/avatars/a.png"))
        overlay = plan(self.db, OVERLAY_SQL, ("media", "doc-1"))
        thumb = plan(
            self.db,
            ROOT_SQL.replace("storage_path", "thumb_path"),
            ("media", "kinkvault/thumbs/a.webp"),
        )
        self.assertIn("USING INDEX recovery_file_storage_path", recovered)
        self.assertNotIn("SCAN recovery_documents", recovered)
        self.assertIn("USING INDEX preview_file_storage_path", preview)
        self.assertIn("USING INDEX", overlay)
        self.assertNotIn("SCAN preview_documents", overlay)
        self.assertIn("USING INDEX recovery_file_thumb_path", thumb)

    def test_without_index_the_lookup_scans(self):
        bare = sqlite3.connect(":memory:")
        bare.execute("CREATE TABLE recovery_documents (collection TEXT, document_id TEXT, payload TEXT)")
        scanned = plan(bare, ROOT_SQL, ("media", "kinkvault/uploads/a.jpg"))
        self.assertIn("SCAN recovery_documents", scanned)
        self.assertNotIn("USING INDEX", scanned)

    def test_image_binding_stays_off_by_default(self):
        os.environ.pop("KV_IMAGE_RESIZE", None)
        import cloudflare_build
        importlib.reload(cloudflare_build)
        cfg = cloudflare_build.config("00000000-0000-4000-8000-000000000001")
        self.assertNotIn("images", cfg)
        self.assertEqual(cfg["containers"][0]["max_instances"], 1)
        os.environ["KV_IMAGE_RESIZE"] = "1"
        try:
            enabled = cloudflare_build.config("00000000-0000-4000-8000-000000000001")
            self.assertEqual(enabled["images"], {"binding": "IMAGES"})
        finally:
            os.environ.pop("KV_IMAGE_RESIZE", None)


if __name__ == "__main__":
    unittest.main()
