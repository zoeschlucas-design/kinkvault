import assert from 'node:assert/strict';
import {applySqlRead, childSql, mediaPageSql, pageLimit} from '../cloudflare/sql-read.mjs';

assert.equal(pageLimit(undefined), 50);
assert.equal(pageLimit(0), 50);
assert.equal(pageLimit(10), 10);
assert.equal(pageLimit(500), 50);

const first = mediaPageSql(null, 10);
assert.equal(first.sql, 'SELECT * FROM media ORDER BY id LIMIT ?');
assert.deepEqual(first.params, [10]);
assert.equal(first.sql.includes('doc_id'), false);

const next = mediaPageSql('{"$oid":"656e6f742e6578616d706c65"}', 10);
assert.equal(next.sql, 'SELECT * FROM media WHERE id > ? ORDER BY id LIMIT ?');
assert.deepEqual(next.params, ['{"$oid":"656e6f742e6578616d706c65"}', 10]);
assert.equal(next.sql.includes('656e6f742e6578616d706c65'), false);

const children = childSql(['id-a', "id-b"]);
assert.equal(children.length, 4);
for (const query of children) {
  assert.equal(query.sql.includes('id-a'), false);
  assert.equal(query.sql.includes('id-b'), false);
  assert.deepEqual(query.params, ['id-a', 'id-b']);
  assert.match(query.sql, /IN \(\?, \?\)/);
}
assert.match(children[0].sql, /^SELECT media_id, source, position, tag FROM media_tags/);
assert.match(children[3].sql, /job_blobs WHERE collection = 'media'/);
assert.throws(() => childSql(['x'.repeat(5000)]), /id/);

const calls = [];
const env = {
  SQL: {
    prepare(sql) {
      return {
        bind(...params) {
          return {
            async all() {
              calls.push({sql, params});
              if (sql.startsWith('SELECT * FROM media')) {
                return {results: [{id: 'id-a', title: 'Example'}, {id: 'id-b', title: 'Other'}]};
              }
              if (sql.includes('media_tags')) {
                return {results: [{media_id: 'id-a', source: 'tags', position: 0, tag: 'boots'}]};
              }
              return {results: []};
            },
          };
        },
      };
    },
  },
};

const page = await applySqlRead(env, {collection: 'media', after: null, limit: 10});
assert.equal(page.rows.length, 2);
assert.equal(page.tags.length, 1);
assert.equal(page.assets.length, 0);
assert.equal(calls.length, 5);
assert.equal(calls[0].sql.includes('id-a'), false);
assert.deepEqual(calls[1].params, ['id-a', 'id-b']);

await assert.rejects(applySqlRead(env, {collection: 'comments'}), /collection/);
await assert.rejects(applySqlRead({}, {collection: 'media'}), /binding/);

const empty = {
  SQL: {
    prepare() {
      return {bind() { return {async all() { return {results: []}; }}; }};
    },
  },
};
const none = await applySqlRead(empty, {collection: 'media'});
assert.deepEqual(none, {rows: [], tags: [], assets: [], people: [], blobs: []});

console.log('sql-read checks ok');

const settingsStatements = [];
const settings = {
  SQL: {
    prepare(sql) {
      return {bind(...params) {
        settingsStatements.push({sql, params});
        return {async all() { return {results: [{id: '"theme"', body_json: '{}'}]}; }};
      }};
    },
  },
};
const settingsPage = await applySqlRead(settings, {collection: 'site_settings', after: '"announcement"', limit: 2});
assert.deepEqual(settingsPage.rows, [{id: '"theme"', body_json: '{}'}]);
assert.deepEqual(settingsStatements, [{
  sql: 'SELECT id, body_json FROM site_settings WHERE id > ? ORDER BY id LIMIT ?',
  params: ['"announcement"', 2],
}]);
