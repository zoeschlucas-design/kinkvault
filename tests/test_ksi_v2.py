"""KSI v2 (bge-m3) routing: index choice, model-matched query embeddings, filters, new-upload writes."""
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "cloudflare"))
import ksi_query
import ksi_rank


class FakeAI:
    V2_EMBED_MODEL = "@cf/baai/bge-m3"

    def __init__(self):
        self.calls = []

    def enabled(self):
        return True

    def embed_text(self, text):
        self.calls.append(("v1", text))
        return [0.1] * 1024

    def embed_model(self, text, model=None):
        self.calls.append(("v2", text))
        return [0.2] * 1024


class FakeVectors:
    def __init__(self, result=None):
        self.result = result if result is not None else {"m1": 0.7}
        self.queries = []
        self.upserts = []

    def similarities(self, sync_db, qvec, top_k=100, metadata_filter=None, index=None):
        self.queries.append((top_k, metadata_filter, index))
        return self.result

    def upsert(self, media_id, vec, metadata=None, index=None):
        self.upserts.append((media_id, metadata, index))


def _with_ksi(vectors):
    module = types.ModuleType("ksi")
    module.VECTORS = vectors
    return mock.patch.dict(sys.modules, {"ksi": module})


class V2RoutingTests(unittest.TestCase):
    def test_index_choice_is_exact(self):
        for value, want in (("v2", "v2"), ("V2", "v2"), ("v1", "v1"), ("1", "v1"), ("", "v1")):
            with mock.patch.dict(os.environ, {"KSI_INDEX": value}):
                self.assertEqual(ksi_query._index_choice(), want)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KSI_INDEX", None)
            self.assertEqual(ksi_query._index_choice(), "v1")

    def test_query_embedding_matches_the_index_model_and_caches_apart(self):
        ai = FakeAI()
        ksi_query._EMBED_CACHE.clear()
        v1, _ = ksi_query._embed_cached(ai, "rope", "v1")
        v2, _ = ksi_query._embed_cached(ai, "rope", "v2")
        again, cached = ksi_query._embed_cached(ai, "rope", "v2")
        self.assertEqual((v1[0], v2[0], cached), (0.1, 0.2, True))
        self.assertEqual([c[0] for c in ai.calls], ["v1", "v2"])

    def test_v2_filters_in_vectorize_without_the_metadata_flag(self):
        vectors = FakeVectors()
        with _with_ksi(vectors), mock.patch.dict(os.environ, {"KSI_VECTOR_METADATA": "0"}):
            hits, name = ksi_query._vector_hits(None, [0.2] * 1024, {"bad-author"}, False, index="v2")
            self.assertEqual(name, "v2")
            top_k, filt, index = vectors.queries[0]
            self.assertEqual((top_k, index), (100, "v2"))
            self.assertEqual(filt["vis"], "public")
            self.assertEqual(filt["deleted"], 0)
            self.assertEqual(filt["author"], {"$nin": ["bad-author"]})
            vectors.queries.clear()
            ksi_query._vector_hits(None, [0.1] * 1024, set(), False, index="v1")
            self.assertEqual(vectors.queries[0][1:], (None, None))
            vectors.queries.clear()
            ksi_query._vector_hits(None, [0.2] * 1024, set(), True, index="v2")
            self.assertIsNone(vectors.queries[0][1])

    def test_new_upload_writes_every_passage_to_v2(self):
        ai = FakeAI()
        vectors = FakeVectors()
        media = {"_id": "abc", "title": "t", "tags": ["rope"], "ai_caption": "x" * 2500, "author_id": "u1"}
        passages = ksi_rank.prepare_passages(media, [], "")
        with _with_ksi(vectors), mock.patch.dict(sys.modules, {"workers_ai": ai}):
            wrote = ksi_query._index_v2(media, passages)
            self.assertEqual(wrote, len(passages))
            self.assertLessEqual(wrote, 4)
            ids = [u[0] for u in vectors.upserts]
            self.assertEqual(ids, ["abc#%d" % i for i in range(wrote)])
            self.assertTrue(all(u[2] == "v2" for u in vectors.upserts))
            self.assertEqual(vectors.upserts[0][1], {"vis": "public", "deleted": 0, "author": "u1"})
            vectors.upserts.clear()
            with mock.patch.dict(os.environ, {"KSI_V2_WRITE": "0"}):
                self.assertEqual(ksi_query._index_v2(media, passages), 0)
            self.assertEqual(vectors.upserts, [])


if __name__ == "__main__":
    unittest.main()
