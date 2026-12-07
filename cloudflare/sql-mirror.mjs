// Apply mirror statements to the SQL binding. Statements come from the
// container codec. Only allowlisted tables and a boring SQL alphabet run.
// A failure here must not be turned into a member-facing error by the caller.

const TABLES = new Set([
  'users', 'email_verifications', 'password_resets', 'push_subscriptions',
  'verification_requests', 'avatars', 'media', 'media_tags', 'media_assets',
  'media_people', 'thumbs', 'comments', 'comment_likes', 'likes', 'saved',
  'follows', 'blocks', 'reblogs', 'notifications', 'reports', 'watch_events',
  'watch_event_tags', 'conversations', 'conversation_members', 'messages',
  'conv_reads', 'chat_files', 'stories', 'story_tags', 'story_likes',
  'stories_blocked', 'story_jobs', 'ksi_concepts', 'ksi_concept_parents',
  'ksi_concept_synonyms', 'ksi_concept_suggestions', 'ksi_suggestion_samples',
  'ksi_content', 'ksi_content_concept', 'ksi_evidence', 'ksi_pending_evidence',
  'ksi_review_queue', 'ksi_corrections', 'ksi_embeddings', 'ksi_runs',
  'ksi_progress', 'safety_progress', 'crawl_jobs', 'import_jobs', 'backfill_jobs',
  'upscale_jobs', 'discord_jobs', 'ops_jobs', 'ai_chats', 'ai_usage', 'donations',
  'settings', 'site_settings', 'job_blobs', 'upload_sessions', 'upload_chunks',
  'concept_follows',
]);

const SAFE = /^[A-Za-z0-9_(),?=. ]+$/;
const MAX_STATEMENTS = 400;

export function checkStatements(statements) {
  if (!Array.isArray(statements) || statements.length > MAX_STATEMENTS) {
    throw new Error('batch');
  }
  return statements.map((item) => {
    const sql = item && item.sql;
    const params = item && item.params;
    if (typeof sql !== 'string' || !SAFE.test(sql)) throw new Error('sql');
    const table = /^(?:INSERT INTO|DELETE FROM) ([a-z_]+)\b/.exec(sql);
    if (!table || !TABLES.has(table[1])) throw new Error('table');
    if (!Array.isArray(params) || params.length > 100) throw new Error('params');
    return {sql, params: params.map(bindable)};
  });
}

function bindable(value) {
  if (value === null || value === undefined) return null;
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new Error('param');
    return value;
  }
  if (typeof value === 'string') return value;
  if (value && typeof value === 'object' && typeof value.$blob === 'string' && Object.keys(value).length === 1) {
    return Uint8Array.from(atob(value.$blob), (char) => char.charCodeAt(0));
  }
  throw new Error('param');
}

export async function applyMirror(env, body) {
  if (!env || !env.SQL) throw new Error('binding');
  const rows = checkStatements(body && body.statements);
  if (!rows.length) return;
  await env.SQL.batch(rows.map((row) => env.SQL.prepare(row.sql).bind(...row.params)));
}
