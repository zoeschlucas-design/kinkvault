import assert from 'node:assert/strict';
import {checkStatements} from '../cloudflare/sql-mirror.mjs';

const ok = checkStatements([{
  sql: 'INSERT INTO media (id, title) VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET title=excluded.title',
  params: ['{"$oid":"656e6f742e6578616d706c65"}', 'Example'],
}]);
assert.equal(ok.length, 1);
assert.equal(ok[0].params[1], 'Example');

const blob = checkStatements([{
  sql: 'INSERT INTO ksi_embeddings (media_id, vector) VALUES (?, ?) ON CONFLICT(media_id) DO UPDATE SET vector=excluded.vector',
  params: ['media-1', {$blob: Buffer.from([1, 2, 3]).toString('base64')}],
}]);
assert.equal(blob[0].params[1].length, 3);

assert.throws(() => checkStatements([{sql: 'DROP TABLE users', params: []}]), /sql|table/);
assert.throws(() => checkStatements([{
  sql: "INSERT INTO media (id) VALUES ('secret')",
  params: [],
}]), /sql/);
assert.throws(() => checkStatements([{
  sql: 'DELETE FROM not_a_table WHERE id = ?',
  params: ['x'],
}]), /table/);

console.log('sql-mirror checks ok');
