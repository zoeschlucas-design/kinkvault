"""Security review fixes (Dec 9 2026), applied to the patched archive server at build time.

- GET /api/media/{id}: moderation-hidden posts are now owner/staff only, like private posts
  (the file route and the download route already did this).
- GET /api/media/{id}/related: a private or hidden source post answers 404 to anyone but its
  owner or staff, so the route cannot confirm that a private post exists.
"""


def _once(text, old, new, label):
    if text.count(old) != 1:
        raise RuntimeError(f"security patch anchor not unique: {label} ({text.count(old)})")
    return text.replace(old, new)


def patch_server(server):
    server = _once(server,
        '''    if m.get("is_private"):
        is_owner = cu and str(cu["_id"]) == m.get("author_id")''',
        '''    if m.get("is_private") or m.get("hidden"):
        is_owner = cu and str(cu["_id"]) == m.get("author_id")''', "get_media hidden")
    server = _once(server,
        '''    if not src:
        raise HTTPException(status_code=404, detail="Not found")
    from collections import Counter
''',
        '''    if not src:
        raise HTTPException(status_code=404, detail="Not found")
    if src.get("is_private") or src.get("hidden") or src.get("is_deleted"):
        viewer = await optional_user(request)
        if not (viewer and (str(viewer["_id"]) == src.get("author_id") or viewer.get("role") in ("admin", "moderator"))):
            raise HTTPException(status_code=404, detail="Not found")
    from collections import Counter
''', "related source visibility")
    return server


def install(out):
    path = out / "backend" / "server.py"
    path.write_text(patch_server(path.read_text(encoding="utf-8")), encoding="utf-8")
