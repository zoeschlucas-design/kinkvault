"""KV-002: public thumbnails, feed images and avatars may be cached; everything else stays no-store.

Edits the generated MongoDB backend and Worker. Each replaced block must match exactly once so an
upstream change fails the build instead of silently loosening or dropping a privacy check.
"""
import shutil


def _once(source, old, new, label):
    if source.count(old) != 1:
        raise RuntimeError(f"Media cache patch target changed: {label} ({source.count(old)} matches)")
    return source.replace(old, new, 1)


def patch_server(source):
    source = _once(source, "import member_privacy\n", "import member_privacy\nimport media_cache_policy\n", "import")
    source = _once(source, "async def serve_cached_file(",
                   '@app.on_event("startup")\n'
                   "async def thumbnail_lookup_indexes():\n"
                   '    if os.environ.get("KV_PROCESSOR_ROLE", "web") == "web":\n'
                   "        threading.Thread(target=media_cache_policy.initialize_thumbnail_indexes,\n"
                   "                         args=(sync_db,), daemon=True).start()\n\n\n"
                   "async def serve_cached_file(", "thumbnail indexes startup")
    source = _once(source, "async def serve_cached_file(path: str, content_type: str, request: Request):",
                   "async def serve_cached_file(path: str, content_type: str, request: Request, cache_control: str = None):",
                   "serve_cached_file signature")
    source = _once(source, '    base_headers = {"Accept-Ranges": "bytes", "Cache-Control": "public, max-age=86400"}\n',
                   '    # Only a file the caller proved fully public is cacheable; chat files and the rest stay no-store.\n'
                   '    base_headers = {"Accept-Ranges": "bytes", "Cache-Control": cache_control or "private, no-store"}\n'
                   '    if cache_control:\n        base_headers["X-KV-Public-Media"] = "1"\n',
                   "serve_cached_file headers")
    source = _once(source,
                   "    try:\n        return await serve_cached_file(path, content_type, request)\n"
                   "    except FileNotFoundError:\n        raise HTTPException(status_code=404, detail=\"File not found\")\n\n"
                   "@api_router.get(\"/chat-files/{path:path}\")",
                   "    try:\n        cache_control = None\n        why = \"private\"\n"
                   "        if public:\n"
                   "            try:\n"
                   "                cache_control = await media_cache_policy.cache_control_for(db, member_privacy, path, ObjectId)\n"
                   "                why = \"public\" if cache_control else \"not-public\"\n"
                   "            except Exception as e:\n"
                   "                why = \"error-\" + type(e).__name__[:40]\n"
                   "                logger.warning(f\"media cache decision failed for {path}, serving no-store: {e}\")\n"
                   "        served = await serve_cached_file(path, content_type, request, cache_control)\n"
                   "        served.headers[\"X-KV-Cache-Decision\"] = why\n"
                   "        return served\n"
                   "    except FileNotFoundError:\n        raise HTTPException(status_code=404, detail=\"File not found\")\n\n"
                   "@api_router.get(\"/chat-files/{path:path}\")", "download_file return")
    return source


def patch_worker(source):
    source = _once(source, "import {monitor} from './monitor.mjs';",
                   "import {monitor} from './monitor.mjs';\nimport {publicMediaControl} from './public-media.mjs';", "import")
    return _once(source,
                 "   for(const [k,v] of Object.entries(sec))out.headers.set(k,v);return out;\n  }catch{return j({ok:false,detail:'Backend is starting or unavailable'},503);}",
                 "   const publicMedia=publicMediaControl(req,out,path);out.headers.delete('X-KV-Public-Media');\n"
                 "   for(const [k,v] of Object.entries(sec))out.headers.set(k,v);\n"
                 "   if(publicMedia)out.headers.set('Cache-Control',publicMedia);\n"
                 "   return out;\n  }catch{return j({ok:false,detail:'Backend is starting or unavailable'},503);}", "api response headers")


def install_media_cache(root, out):
    shutil.copy(root / "cloudflare" / "media_cache_policy.py", out / "backend" / "media_cache_policy.py")
    shutil.copy(root / "cloudflare" / "public-media.mjs", out / "public-media.mjs")
    server = out / "backend" / "server.py"
    server.write_text(patch_server(server.read_text(encoding="utf-8")), encoding="utf-8")
    patch_preview_media(out)
    worker = out / "worker.mjs"
    worker.write_text(patch_worker(worker.read_text(encoding="utf-8")), encoding="utf-8")



def patch_preview_media(out):
    """Cloud preview streams files through preview_media, which ignored the public cache decision."""
    preview = out / "backend" / "preview_media.py"
    text = preview.read_text(encoding="utf-8")
    text = _once(text, "def stream_media(path, range_header):",
                 "def stream_media(path, range_header, cache_control=None):", "preview stream signature")
    text = _once(text, "    out['Cache-Control']='private, no-store';out['X-Content-Type-Options']='nosniff'\n",
                 "    # Only a file the caller proved fully public is cacheable; everything else stays no-store.\n"
                 "    out['Cache-Control']=cache_control or 'private, no-store'\n"
                 "    if cache_control:out['X-KV-Public-Media']='1'\n"
                 "    out['X-Content-Type-Options']='nosniff'\n", "preview stream headers")
    preview.write_text(text, encoding="utf-8")
    server = out / "backend" / "server.py"
    source = server.read_text(encoding="utf-8")
    source = _once(source,
                   '        return await run_in_threadpool(stream_media, path, request.headers.get("range"))\n',
                   '        return await run_in_threadpool(stream_media, path, request.headers.get("range"), cache_control)\n',
                   "preview stream call")
    server.write_text(source, encoding="utf-8")
