"""Exercise the generated production adapter from a fresh container snapshot."""
import hashlib
import runpy
from pathlib import Path
import sys

from bson import ObjectId

ROOT = Path(__file__).resolve().parents[1]


def test_cold_sql_and_json_reads(tmp_path, monkeypatch):
    build = runpy.run_path(str(ROOT / 'cloudflare_build.py'))
    prepare = build['prepare']
    monkeypatch.setitem(prepare.__globals__, 'OUT', tmp_path / 'native')
    prepare()
    backend = tmp_path / 'native' / 'backend'
    monkeypatch.syspath_prepend(str(backend))
    remote = runpy.run_path(str(backend / 'remote_store.py'))['RemoteStore']
    codec = sys.modules['sql_compat'].Codec()
    media_id = ObjectId()
    payload = codec.dumps({'_id': 'announcement', 'text': 'fixture'})
    calls = []

    class Bridge:
        revision = 0
        settings_payload = '{"text":"different"}'

        def call(self, action, data):
            if action == 'sql-shadow-site-settings':
                return {'rows': [{
                    'id': codec.dumps('announcement'), 'body_json': self.settings_payload,
                }]}
            calls.append((action, data['collection']))
            if action == 'revision':
                return {'revision': self.revision}
            if action == 'sql-read':
                if data['collection'] == 'site_settings':
                    return {'rows': [] if data['after'] else [{
                        'id': codec.dumps('announcement'), 'body_json': '{"text":"sql fixture"}',
                    }]}
                return {'rows': [] if data['after'] else [{'id': codec.dumps(media_id), 'title': 'fixture'}]}
            if action == 'base':
                return {'expected': 1, 'rows': [] if data['after'] else [{
                    'id': codec.dumps('announcement'), 'payload': payload,
                    'sha256': hashlib.sha256(payload.encode()).hexdigest(), 'bytes': len(payload.encode()),
                }]}
            if action == 'overlay':
                return {'rows': []}
            raise AssertionError(action)

    monkeypatch.setenv('SQL_READ_COLLECTIONS', 'media')
    bridge = Bridge()
    store = remote(tmp_path / 'snapshot.sqlite', bridge=bridge, codec=codec)
    assert store.media.find_one({'_id': media_id})['title'] == 'fixture'
    assert store.site_settings.find_one({'_id': 'announcement'})['text'] == 'fixture'
    assert store.load_mode == {'media': 'sql', 'site_settings': 'json'}
    calls.clear()
    assert store.media.find_one({'_id': media_id})['title'] == 'fixture'
    assert store.site_settings.find_one({'_id': 'announcement'})['text'] == 'fixture'
    assert set(calls) == {('revision', 'media'), ('revision', 'site_settings')}

    monkeypatch.setenv('SQL_READ_COLLECTIONS', 'media,site_settings')
    assert store.site_settings.find_one({'_id': 'announcement'})['text'] == 'fixture'
    assert store.load_mode['site_settings'] == 'json'
    bridge.settings_payload = '{"text":"fixture"}'
    store.site_settings_shadow.next_switch = 0
    assert store.site_settings.find_one({'_id': 'announcement'})['text'] == 'fixture'
    assert store.load_mode['site_settings'] == 'sql'
    bridge.revision = 1
    monkeypatch.setenv('SQL_READ_COLLECTIONS', 'media')
    assert store.site_settings.find_one({'_id': 'announcement'})['text'] == 'fixture'
    assert store.load_mode['site_settings'] == 'json'
