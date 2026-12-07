const PUBLIC = 'm.is_deleted IS NOT 1 AND m.hidden IS NOT 1 AND m.is_private IS NOT 1';
const SELECT = `m.id, m.author_id, m.category, m.created_at, m.views, m.likes_count,
  m.comments_count, m.featured, COALESCE(
    NULLIF((SELECT json_group_array(tag) FROM
      (SELECT tag FROM media_tags WHERE media_id = m.id AND source = 'tags' ORDER BY position)), '[]'),
    m.extras -> '$.tags', '[]') AS tags`;

function list(value, cap, width) {
  if (!Array.isArray(value) || value.length > cap ||
      value.some((item) => typeof item !== 'string' || item.length > width)) {
    throw new Error('feed list');
  }
  return JSON.stringify(value);
}

export function candidateQuery({type, tag, authors, exclude, taste}) {
  const where = [PUBLIC];
  const params = [];
  if (type != null) {
    if (!['image', 'video'].includes(type)) throw new Error('media type');
    where.push('m.media_type = ?');
    params.push(type);
  }
  if (tag != null) {
    if (typeof tag !== 'string' || tag.length > 512) throw new Error('tag');
    where.push(`(EXISTS (SELECT 1 FROM media_tags
      WHERE media_id = m.id AND source = 'tags' AND tag = ?) OR
      EXISTS (SELECT 1 FROM json_each(m.extras, '$.tags') WHERE type = 'text' AND value = ?))`);
    params.push(tag, tag);
  }
  if (authors != null) {
    where.push('m.author_id IN (SELECT value FROM json_each(?))');
    params.push(list(authors, 5000, 128));
  }
  where.push('m.id NOT IN (SELECT value FROM json_each(?))');
  params.push(list(exclude, 1500, 128));
  const query = (filter, order, bindings, limit) => ({
    sql: `SELECT m.id FROM media m WHERE ${where.join(' AND ')}${filter}
      ORDER BY ${order} LIMIT ${limit}`,
    params: [...params, ...bindings],
  });
  const queries = [
    query('', 'm.created_at DESC, m.id', [], 600),
    query(' AND m.id NOT IN (SELECT id FROM recent)', 'm.likes_count DESC, m.views DESC, m.id', [], 300),
  ];
  const tags = list(taste, 32, 512);
  if (taste.length) {
    queries.push(query(` AND EXISTS (SELECT 1 FROM media_tags t
      WHERE t.media_id = m.id AND t.source = 'tags'
      AND lower(t.tag) IN (SELECT value FROM json_each(?)))
      AND m.id NOT IN (SELECT id FROM recent UNION ALL SELECT id FROM popular)`,
    'm.created_at DESC, m.id', [tags], 300));
  }
  const names = ['recent', 'popular', 'taste'].slice(0, queries.length);
  const buckets = queries.map(({sql}, index) => `${names[index]} AS MATERIALIZED (${sql})`);
  const choices = names.map((name, index) => `SELECT id, ${index} AS bucket FROM ${name}`);
  return {
    sql: `WITH ${buckets.join(', ')}, choices AS (${choices.join(' UNION ALL ')})
      SELECT ${SELECT} FROM choices JOIN media m USING (id)
      ORDER BY bucket, CASE WHEN bucket = 1 THEN m.likes_count END DESC,
      CASE WHEN bucket = 1 THEN m.views END DESC, m.created_at DESC, m.id`,
    params: queries.flatMap(({params}) => params),
  };
}

export async function applyFeedCandidates(env, data) {
  const {sql, params} = candidateQuery(data);
  const result = await env.SQL.prepare(sql).bind(...params).all();
  return {rows: result.results};
}

export async function applyFeedTaste(env, {ids}) {
  const result = await env.SQL.prepare(`SELECT ${SELECT} FROM media m
    WHERE m.id IN (SELECT value FROM json_each(?)) ORDER BY m.id`).bind(list(ids, 300, 128)).all();
  return {rows: result.results};
}

// Preview edits are authoritative while the relational mirror is asynchronous.
// Fetch only the chosen documents, dropping tombstones before sending payloads.
export async function applyFeedDocuments(env, {ids}, verifyRecovery) {
  const keys = list(ids, 20, 128);
  const {results: edits} = await env.PREVIEW.prepare(`SELECT document_id AS id, payload, deleted
    FROM preview_documents WHERE collection = 'media' AND document_id IN
    (SELECT value FROM json_each(?))`).bind(keys).all();
  const chosen = new Map(edits.map(row => [row.id, row.deleted ? null : row.payload]));
  const remaining = ids.filter(id => !chosen.has(id));
  if (remaining.length) {
    const {results: recovered} = await env.RECOVERED.prepare(`SELECT document_id AS id, payload,
      sha256, payload_bytes AS bytes, chunk_count FROM recovery_documents
      WHERE collection = 'media' AND document_id IN (SELECT value FROM json_each(?))`)
      .bind(JSON.stringify(remaining)).all();
    const chunked = recovered.filter(row => row.chunk_count).map(row => row.id);
    const parts = new Map();
    if (chunked.length) {
      const {results} = await env.RECOVERED.prepare(`SELECT document_id, part, payload FROM recovery_chunks
        WHERE collection = 'media' AND document_id IN (SELECT value FROM json_each(?))
        ORDER BY document_id, part`).bind(JSON.stringify(chunked)).all();
      for (const row of results) {
        if (!parts.has(row.document_id)) parts.set(row.document_id, []);
        parts.get(row.document_id).push(row);
      }
    }
    for (const row of recovered) {
      if (row.chunk_count) {
        const chunks = parts.get(row.id) || [];
        if (row.payload !== null || chunks.length !== row.chunk_count ||
            chunks.some((chunk, position) => chunk.part !== position)) throw new Error('feed chunks');
        row.payload = chunks.map(chunk => chunk.payload).join('');
      }
      await verifyRecovery(row);
      chosen.set(row.id, row.payload);
    }
  }
  return {rows: ids.filter(id => chosen.get(id) != null).map(id => ({id, payload: chosen.get(id)}))};
}
