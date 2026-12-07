// Page supported collections from the SQL binding. The container rebuilds documents.
// The SQL text is fixed. Ids and the cursor are bound parameters.
// This module does not cache and does not log row contents.

const MAX_PAGE = 50;

export function pageLimit(limit) {
  const value = Number(limit);
  if (!Number.isInteger(value) || value < 1) return MAX_PAGE;
  return Math.min(value, MAX_PAGE);
}

export function mediaPageSql(after, limit) {
  return pageSql('SELECT * FROM media', after, limit);
}

function pageSql(select, after, limit) {
  const cap = pageLimit(limit);
  if (typeof after === 'string' && after.length > 0) {
    if (after.length > 4096) throw new Error('cursor');
    return {
      sql: select + ' WHERE id > ? ORDER BY id LIMIT ?',
      params: [after, cap],
    };
  }
  return {
    sql: select + ' ORDER BY id LIMIT ?',
    params: [cap],
  };
}

function marks(ids) {
  return ids.map(() => '?').join(', ');
}

export function childSql(ids) {
  if (!Array.isArray(ids) || ids.length === 0) return [];
  if (ids.length > MAX_PAGE) throw new Error('page');
  for (const id of ids) {
    if (typeof id !== 'string' || id.length === 0 || id.length > 4096) throw new Error('id');
  }
  const slot = marks(ids);
  const params = ids.slice();
  return [
    {
      key: 'tags',
      sql: `SELECT media_id, source, position, tag FROM media_tags WHERE media_id IN (${slot}) ORDER BY media_id, source, position`,
      params,
    },
    {
      key: 'assets',
      sql: `SELECT media_id, position, storage_path, thumb_path, content_type, ext, media_type, sort_order FROM media_assets WHERE media_id IN (${slot}) ORDER BY media_id, position`,
      params: params.slice(),
    },
    {
      key: 'people',
      sql: `SELECT media_id, position, user_id, username FROM media_people WHERE media_id IN (${slot}) ORDER BY media_id, position`,
      params: params.slice(),
    },
    {
      key: 'blobs',
      sql: `SELECT document_id, part, payload FROM job_blobs WHERE collection = 'media' AND document_id IN (${slot}) ORDER BY document_id, part`,
      params: params.slice(),
    },
  ];
}

export async function applySqlRead(env, data) {
  if (!env || !env.SQL) throw new Error('binding');
  if (data?.collection === 'site_settings') {
    const page = pageSql('SELECT id, body_json FROM site_settings', data.after, data.limit);
    const listed = await env.SQL.prepare(page.sql).bind(...page.params).all();
    return {rows: listed.results};
  }
  if (!data || data.collection !== 'media') throw new Error('collection');
  const page = mediaPageSql(data.after, data.limit);
  const listed = await env.SQL.prepare(page.sql).bind(...page.params).all();
  const rows = (listed && listed.results) || [];
  const out = {rows, tags: [], assets: [], people: [], blobs: []};
  if (!rows.length) return out;
  const ids = rows.map((row) => {
    if (!row || typeof row.id !== 'string' || !row.id) throw new Error('id');
    return row.id;
  });
  for (const query of childSql(ids)) {
    const result = await env.SQL.prepare(query.sql).bind(...query.params).all();
    out[query.key] = (result && result.results) || [];
  }
  return out;
}
