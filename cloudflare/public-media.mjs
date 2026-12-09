// The backend marks a file response X-KV-Public-Media only after deciding, from the stored object alone,
// that it is fully public. The Worker keeps its blanket "private, no-store" on everything else and only
// lets a strictly shaped public Cache-Control through for that marked response.

const PUBLIC_FILE_CACHE = /^public, max-age=\d{1,6}(?:, stale-while-revalidate=\d{1,6})?$/;

export function publicMediaControl(request, response, path) {
  if (!request || !['GET', 'HEAD'].includes(request.method)) return null;
  if (!path || !path.startsWith('/api/files/')) return null;
  if (![200, 206].includes(response.status)) return null;
  if (response.headers.get('X-KV-Public-Media') !== '1') return null;
  if (response.headers.has('Set-Cookie')) return null;
  if (!/^(?:image|video)\//i.test(response.headers.get('Content-Type') || '')) return null;
  const control = response.headers.get('Cache-Control') || '';
  return PUBLIC_FILE_CACHE.test(control) ? control : null;
}
