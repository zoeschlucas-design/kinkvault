"""Run with python3 -m unittest discover -s tests -p test_sql_feed.py."""
import ast
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import random
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def load_functions(source, names, namespace):
    tree = ast.parse(source)
    tree.body = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name in names
    ]
    exec(compile(tree, '<feed source>', 'exec'), namespace)
    return namespace


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows

    def find(self, query):
        return self

    def limit(self, limit):
        return self

    def sort(self, field, order):
        return self

    async def to_list(self, length):
        return self.rows[:length]


class DirectFeedTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('cloudflare_build', ROOT / 'cloudflare_build.py')
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        build.prepare()
        cls.out = build.OUT
        with ZipFile(build.ARCHIVE) as archive:
            cls.original = archive.read('backend/server.py').decode()
        cls.patched = (cls.out / 'backend/server.py').read_text()

    async def test_seeded_rank_with_same_candidates_and_member_signals(self):
        candidates = [
            {'_id': str(i), 'author_id': str(i % 3), 'views': i, 'likes_count': i % 5,
             'comments_count': i % 4, 'featured': i % 7 == 0, 'created_at': '2026-12-01',
             'tags': ['gear' if i % 3 else 'other'], 'category': 'category', 'title': 'full document'}
            for i in range(50)
        ]
        projections = [{key: value for key, value in row.items() if key != 'title'} for row in candidates]
        liked = [candidates[0], candidates[3]]
        watches = [
            {'media_id': '1', 'dwell_ms': 500, 'tags': ['other']},
            {'media_id': '2', 'dwell_ms': 4500, 'tags': ['gear'], 'category': 'category'},
        ]

        async def snapshot_pool(query, cap):
            self.assertEqual(cap, 1500)
            return candidates

        async def invoke(func, *args):
            return func(*args)

        def direct_pool(query, weights):
            self.assertEqual(weights, {'other': 3.4, 'gear': 1.0})
            return projections

        def hydrate(rows, query):
            self.assertLessEqual(len(rows), 8)
            return [candidates[int(row['_id'])] for row in rows]

        class FixedClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 12, 7, tzinfo=tz)

        globals_for_feed = {
            'datetime': FixedClock, 'timezone': timezone, 'ObjectId': str,
            'run_in_threadpool': invoke, '_candidate_pool': snapshot_pool,
            'db': SimpleNamespace(
                likes=FakeCursor([{'media_id': row['_id']} for row in liked]),
                media=FakeCursor(liked), watch_events=FakeCursor(watches)),
        }
        original = load_functions(self.original, {'_feed_rank', '_diversify'}, globals_for_feed.copy())
        patched = load_functions(self.patched, {'_rank_feed', '_diversify'}, globals_for_feed.copy())
        direct = SimpleNamespace(liked_media=lambda ids: liked, candidates=direct_pool, documents=hydrate)
        with patch.object(random, 'random', random.Random(52).random):
            old = await original['_feed_rank']({'_id': 'viewer'}, [], 8, {})
        with patch.object(random, 'random', random.Random(52).random):
            new = await patched['_rank_feed']({'_id': 'viewer'}, [], 8, {}, direct)
        self.assertEqual(old, new)

    def test_hydration_rechecks_current_visibility(self):
        adapter = (self.out / 'backend/sql_compat.py').read_text()
        ns = {'MISSING': object(), 're': re, 'Unsupported': ValueError}
        load_functions(adapter, {'matches', 'values', 'criterion', 'eq'}, ns)

        def call(action, params):
            self.assertEqual(action, 'feed-documents')
            self.assertEqual(len(params['ids']), 6)
            docs = [
                {'_id': 'public', 'is_private': False},
                {'_id': 'newly-private', 'is_private': True},
                {'_id': 'newly-hidden', 'hidden': True},
                {'_id': 'newly-deleted', 'is_deleted': True},
                {'_id': 'missing-flags'},
                {'_id': 'number-one', 'is_private': 1},
            ]
            return {'rows': [{'id': json.dumps(doc['_id']), 'payload': json.dumps(doc)} for doc in docs]}

        helper = (self.out / 'backend/sql_feed.py').read_text()
        load_functions(helper, {'DirectFeed', 'FeedUnavailable'}, ns)
        feed = ns['DirectFeed'](SimpleNamespace(codec=json, bridge=SimpleNamespace(call=call)))
        query = {field: {'$ne': True} for field in ('is_private', 'hidden', 'is_deleted')}
        candidates = [{'_id': key} for key in
                      ('public', 'newly-private', 'newly-hidden', 'newly-deleted', 'missing-flags', 'number-one')]
        self.assertEqual([row['_id'] for row in feed.documents(candidates, query)],
                         ['public', 'missing-flags', 'number-one'])

    def test_build_default_and_override(self):
        spec = importlib.util.spec_from_file_location('cloudflare_build', ROOT / 'cloudflare_build.py')
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        overlay = '00000000-0000-4000-8000-000000000001'
        self.assertEqual(build.config(overlay)['vars']['SQL_FEED_DIRECT'], '1')
        with patch.dict('os.environ', {'SQL_FEED_DIRECT': 'off'}):
            self.assertEqual(build.config(overlay)['vars']['SQL_FEED_DIRECT'], 'off')
