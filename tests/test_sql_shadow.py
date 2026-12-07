import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cloudflare'))

from sql_shadow import SiteSettingsShadow, compare_site_settings  # noqa: E402


def test_site_settings_comparison_reorders_keys_but_preserves_values():
    snapshot = [
        ('"theme"', '{"_id":"theme","options":{"b":true,"a":null}}'),
        ('"announcement"', '{"_id":"announcement","enabled":true}'),
    ]
    rows = [
        {'id': '"theme"', 'body_json': '{"options":{"a":null,"b":true}}'},
        {'id': '"announcement"', 'body_json': '{"enabled":true}'},
    ]
    assert compare_site_settings(snapshot, rows) == {'checked': 2, 'mismatches': 0, 'errors': 0}
    rows[1]['body_json'] = '{"enabled":{"$numberInt":"1"}}'
    assert compare_site_settings(snapshot, rows)['mismatches'] == 1
    assert compare_site_settings(snapshot, rows[:1])['mismatches'] == 1
    rows.append({'id': '"added"', 'body_json': '{}'})
    assert compare_site_settings(snapshot, rows) == {'checked': 3, 'mismatches': 2, 'errors': 0}


def test_shadow_sends_only_counters_and_reports_bad_data():
    calls = []

    def bridge(action, data):
        calls.append((action, data))
        return {'rows': [{'id': '"announcement"', 'body_json': '{broken'}]}

    shadow = SiteSettingsShadow(SimpleNamespace(bridge=SimpleNamespace(call=bridge), loaded={'site_settings': 7}))
    settings = {'_id': 'announcement', 'text': 'private fixture'}
    shadow._compare([('"announcement"', json.dumps(settings))], 7)
    assert calls == [
        ('sql-shadow-site-settings', {}),
        ('sql-shadow-result', {'checked': 0, 'mismatches': 0, 'errors': 1}),
    ]
    assert shadow.status() == 'error'
    shadow.last_check = (7, time.monotonic(), 'match')
    assert shadow.status() == 'match'
    shadow.store.loaded['site_settings'] = 8
    assert shadow.status() == 'pending'


def test_site_settings_reader_preserves_document_shape():
    from sql_read import payloads_from_page, read_enabled

    row = {'id': '"theme"', 'body_json': '{"enabled":true,"text":null,"speed":{"$numberInt":"30"}}'}
    [doc] = payloads_from_page({'rows': [row]}, 'site_settings')
    assert json.loads(doc['payload']) == {'_id': 'theme', **json.loads(row['body_json'])}
    assert read_enabled('site_settings', 'media,site_settings')
    assert not read_enabled('site_settings', 'media')
    assert not read_enabled('users', 'media,site_settings,users')
