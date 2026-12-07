import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {DatabaseSync} from 'node:sqlite';
import {applyFeedCandidates, applyFeedDocuments, applyFeedTaste, candidateQuery} from '../cloudflare/sql-feed.mjs';

const sql = new DatabaseSync(':memory:');
sql.exec(readFileSync(new URL('../migrations/sql/001_kinkvault_sql.sql', import.meta.url), 'utf8'));
const indexes = readFileSync(new URL('../migrations/sql/005_feed_read_indexes.sql', import.meta.url), 'utf8');
sql.exec(indexes);
sql.exec(indexes);

function binding(db) {
  return {
    prepare(text) {
      const statement = db.prepare(text);
      return {bind: (...args) => ({all: () => ({results: statement.all(...args)})})};
    },
    batch: async statements => statements.map(statement => statement.all()),
  };
}

const insert = sql.prepare(`INSERT INTO media
  (id, author_id, media_type, created_at, likes_count, views, is_deleted, hidden, is_private, title, extras)
  VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'omit from projection', ?)`);
const add = ({id, author = 'allowed', type = 'video', date = '2026-12-01',
  likes = 10, deleted = null, hidden = null, priv = null, extras = null}) =>
  insert.run(id, author, type, date, likes, likes, deleted, hidden, priv, extras);
const tag = sql.prepare('INSERT INTO media_tags VALUES (?, ?, ?, ?)');
add({id: 'public', hidden: 0});
add({id: 'deleted', deleted: 1});
add({id: 'hidden', hidden: 1});
add({id: 'private', priv: 1});
add({id: 'different-author', author: 'other'});
add({id: 'different-type', type: 'image'});
add({id: 'excluded'});
add({id: 'untagged'});
add({id: 'legacy-scalar', extras: '{"tags":"gear"}'});
add({id: 'ai-only'});
for (const id of ['public', 'deleted', 'hidden', 'private', 'different-author', 'different-type', 'excluded']) {
  tag.run(id, 'tags', 0, 'gear');
}
tag.run('public', 'tags', 1, 'more');
tag.run('ai-only', 'ai_tags', 0, 'gear');

const env = {SQL: binding(sql)};
const query = {type: 'video', tag: 'gear', authors: ['allowed'], exclude: ['excluded'], taste: ['gear']};
const result = await applyFeedCandidates(env, query);
assert.deepEqual(result.rows.map(row => row.id), ['legacy-scalar', 'public']);
assert.deepEqual(JSON.parse(result.rows[1].tags), ['gear', 'more']);
assert.equal(result.rows[1].title, undefined);
assert.deepEqual((await applyFeedCandidates(env, {...query, tag: "' OR 1=1 --"})).rows, []);
assert.deepEqual((await applyFeedCandidates(env, {...query, authors: []})).rows, []);
assert.equal((await applyFeedTaste(env, {ids: ['public']})).rows[0].id, 'public');

const baseQuery = {exclude: [], taste: ['gear']};
const {sql: querySql, params} = candidateQuery(baseQuery);
const plan = sql.prepare('EXPLAIN QUERY PLAN ' + querySql).all(...params).map(row => row.detail).join(' ');
assert.match(plan, /media_feed_recent_v1/);
assert.match(plan, /media_feed_popular_v1/);
assert.match(plan, /media_feed_taste_v1|sqlite_autoindex_media_tags_1/);

const recovered = new DatabaseSync(':memory:');
recovered.exec(`CREATE TABLE recovery_documents(collection, document_id, payload, sha256, payload_bytes, chunk_count,
  PRIMARY KEY(collection, document_id));
  CREATE TABLE recovery_chunks(collection, document_id, part, payload, PRIMARY KEY(collection, document_id, part));`);
const preview = new DatabaseSync(':memory:');
preview.exec('CREATE TABLE preview_documents(collection, document_id, payload, deleted, PRIMARY KEY(collection, document_id))');
recovered.exec(`INSERT INTO recovery_documents VALUES
  ('media', 'public', 'old', 'digest', 3, 0), ('media', 'deleted', 'old', 'digest', 3, 0),
  ('media', 'chunked', NULL, 'digest', 4, 2);
  INSERT INTO recovery_chunks VALUES ('media', 'chunked', 0, 'ab'), ('media', 'chunked', 1, 'cd');`);
preview.exec(`INSERT INTO preview_documents VALUES ('media', 'public', 'new', 0), ('media', 'deleted', NULL, 1);`);
const verified = [];
const chosen = await applyFeedDocuments({RECOVERED: binding(recovered), PREVIEW: binding(preview)},
  {ids: ['public', 'deleted', 'chunked', 'missing']}, row => verified.push(row.id));
assert.deepEqual(chosen.rows, [{id: 'public', payload: 'new'}, {id: 'chunked', payload: 'abcd'}]);
assert.deepEqual(verified, ['chunked']);

if (process.argv.includes('--benchmark')) {
  const snapshot = new DatabaseSync(':memory:');
  snapshot.exec('CREATE TABLE docs(id TEXT PRIMARY KEY, payload TEXT)');
  const save = snapshot.prepare('INSERT INTO docs VALUES (?, ?)');
  sql.exec('BEGIN');
  snapshot.exec('BEGIN');
  for (let i = 0; i < 14_000; i++) {
    const id = 'p' + i;
    const date = new Date(Date.UTC(2026, 0, 1) + i * 3_600_000).toISOString();
    add({id, date, likes: (i * 17) % 5000, priv: i % 10 === 0 ? 1 : null});
    tag.run(id, 'tags', 0, i % 2 ? 'gear' : 'more');
    save.run(id, JSON.stringify({id, created_at: date, is_private: i % 10 === 0,
      tags: [i % 2 ? 'gear' : 'more'], description: 'x'.repeat(2048)}));
  }
  sql.exec('COMMIT');
  snapshot.exec('COMMIT');
  snapshot.exec("CREATE INDEX recent ON docs(json_extract(payload, '$.created_at') DESC, id)");
  const old = snapshot.prepare(`SELECT payload FROM docs
    WHERE json_extract(payload, '$.is_private') IS NOT 1
    ORDER BY json_extract(payload, '$.created_at') DESC, id LIMIT 1500`);
  const elapsed = async (label, operation) => {
    const times = [];
    for (let i = 0; i < 20; i++) {
      const start = performance.now();
      await operation();
      times.push(performance.now() - start);
    }
    times.sort((a, b) => a - b);
    console.log(`${label}: ${times[10].toFixed(1)} ms median (local synthetic candidate reads)`);
  };
  await elapsed('Snapshot', () => old.all().map(row => JSON.parse(row.payload)));
  await elapsed('Direct SQL', () => applyFeedCandidates(env, baseQuery));
  console.log('Direct candidate rows:', (await applyFeedCandidates(env, baseQuery)).rows.length);
}

console.log('SQL feed checks passed');
