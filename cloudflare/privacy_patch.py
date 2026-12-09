"""Wire member privacy settings into the generated MongoDB backend and frontend.

Each edit must match exactly once so an upstream change fails the build
instead of silently dropping an access check.
"""
import shutil

ROOT_FILES = (
    "frontend/src/components/PrivacySettings.jsx",
    "frontend/src/components/PrivacyBlur.jsx",
    "frontend/src/components/privacy-blur.css",
    "frontend/src/pages/Settings.jsx",
)


def _once(source, old, new, label):
    if source.count(old) != 1:
        raise RuntimeError(f"Member privacy patch target changed: {label} ({source.count(old)} matches)")
    return source.replace(old, new, 1)


def _in_function(source, start, old, new, label, count=1):
    first = source.index(start)
    end = source.find("\n@api_router.", first + len(start))
    end = len(source) if end < 0 else end
    block = source[first:end]
    if block.count(old) != count:
        raise RuntimeError(f"Member privacy patch target changed: {label} ({block.count(old)} matches)")
    return source[:first] + block.replace(old, new) + source[end:]


BLOCKED = '    blocked = await _blocked_pair_ids(str(cu["_id"])) if cu else set()\n'
BLOCKED_PRIVATE = ('    blocked = (await _blocked_pair_ids(str(cu["_id"])) if cu else set()) | '
                   'await member_privacy.discovery_excluded(db, cu)\n')


def patch_server(server):
    server = _once(server, "from motor.motor_asyncio import AsyncIOMotorClient\n",
                   "from motor.motor_asyncio import AsyncIOMotorClient\nimport member_privacy\n", "import")
    server = _once(server, '        "show_activity": u.get("show_activity", True),\n',
                   '        "show_activity": u.get("show_activity", True),\n'
                   '        "privacy": member_privacy.settings_of(u),\n', "public_user")
    server = _once(server, "class ProfileUpdateReq(BaseModel):\n    display_name: Optional[str] = None\n"
                   "    bio: Optional[str] = None\n    username: Optional[str] = None\n",
                   "class ProfileUpdateReq(BaseModel):\n    display_name: Optional[str] = None\n"
                   "    bio: Optional[str] = None\n    username: Optional[str] = None\n"
                   "    privacy: Optional[dict] = None\n", "profile request")
    server = _once(server, "async def update_profile(req: ProfileUpdateReq, user: dict = Depends(get_current_user)):\n"
                   "    updates = {}\n",
                   "async def update_profile(req: ProfileUpdateReq, user: dict = Depends(get_current_user)):\n"
                   "    try:\n        privacy_updates = member_privacy.privacy_updates(req.privacy)\n"
                   "    except ValueError as error:\n        raise HTTPException(status_code=400, detail=str(error))\n"
                   "    updates = dict(privacy_updates)\n", "profile update validation")
    server = _in_function(server, '@api_router.put("/auth/profile")',
                          '        await db.users.update_one({"_id": user["_id"]}, {"$set": updates})\n',
                          '        await db.users.update_one({"_id": user["_id"]}, {"$set": updates})\n'
                          '        if privacy_updates:\n            member_privacy.invalidate()\n',
                          "profile update cache")

    # Profile visibility: profile, connections, reblogs, listings, detail.
    server = _in_function(server, '@api_router.get("/users/{username}")',
                          '        p.pop("email_verified", None)\n',
                          '        p.pop("email_verified", None)\n        p.pop("privacy", None)\n'
                          '        if not await member_privacy.can_view_profile(db, cu, u):\n'
                          '            return member_privacy.restricted_profile(\n'
                          '                p, member_privacy.settings_of(u)["profile_visibility"], is_following, followers, following)\n',
                          "profile")
    server = _once(server, 'async def user_connections(user_id: str, kind: str = "followers", limit: int = 200):\n',
                   'async def user_connections(user_id: str, request: Request, kind: str = "followers", limit: int = 200):\n'
                   '    owner = await db.users.find_one({"_id": ObjectId(user_id)}, {"privacy": 1}) if ObjectId.is_valid(user_id) else None\n'
                   '    if owner and not await member_privacy.can_view_profile(db, await optional_user(request), owner):\n'
                   '        raise HTTPException(status_code=403, detail="This member\'s connections are private")\n',
                   "connections")
    server = _in_function(server, '@api_router.get("/users/{username}/reblogs")',
                          '    rows = await db.reblogs.find(',
                          '    if not await member_privacy.can_view_profile(db, await optional_user(request), u):\n'
                          '        return []\n    rows = await db.reblogs.find(', "reblogs")
    server = _in_function(server, '@api_router.get("/media")',
                          '        query["is_private"] = {"$ne": True}\n',
                          '        query["is_private"] = {"$ne": True}\n'
                          '    member_privacy.exclude_authors(query, await member_privacy.hidden_authors(db, cu))\n'
                          '    if q or sort == "foryou":\n'
                          '        member_privacy.exclude_authors(query, await member_privacy.undiscoverable_authors(db, cu))\n',
                          "media list")
    server = _in_function(server, '@api_router.get("/feed")',
                          '    exclude_ids = [x for x in exclude.split(",") if x.strip()]\n',
                          '    member_privacy.exclude_authors(extra, await member_privacy.hidden_authors(db, cu))\n'
                          '    if not following:\n'
                          '        member_privacy.exclude_authors(extra, await member_privacy.undiscoverable_authors(db, cu))\n'
                          '    exclude_ids = [x for x in exclude.split(",") if x.strip()]\n', "feed")
    server = _once(server, '    out = []\n    for m in items:\n        if m.get("author_id") in blocked:\n            continue\n',
                   '    hidden = await member_privacy.hidden_authors(db, cu) if items else set()\n'
                   '    out = []\n    for m in items:\n'
                   '        if m.get("author_id") in blocked or m.get("author_id") in hidden:\n            continue\n',
                   "attach liked")
    server = _in_function(server, '@api_router.get("/media/{media_id}")',
                          '    import asyncio\n    if cu:\n',
                          '    if not await member_privacy.can_view_author(db, cu, m.get("author_id")):\n'
                          '        raise HTTPException(status_code=404, detail="Not found")\n'
                          '    import asyncio\n    if cu:\n', "media detail")

    # Activity status: presence and the members directory, owner and staff still see it.
    server = _once(server, '@api_router.get("/presence")\nasync def presence(u: str = ""):\n',
                   '@api_router.get("/presence")\nasync def presence(request: Request, u: str = ""):\n'
                   '    viewer = await optional_user(request)\n', "presence signature")
    server = _in_function(server, '@api_router.get("/presence")',
                          '        if x.get("show_activity", True) is False:\n',
                          '        if not member_privacy.activity_visible(viewer, x):\n', "presence")
    server = _in_function(server, '@api_router.get("/members")',
                          '        vis = u.get("show_activity", True) is not False\n',
                          '        vis = member_privacy.activity_visible(cu, u)\n', "members activity")

    # Discoverability: member search, directory, suggestions and recommendations.
    server = _in_function(server, '@api_router.get("/members")',
                          '    query = {"banned": {"$ne": True}}\n',
                          '    query = {"banned": {"$ne": True}}\n'
                          '    hidden_members = [ObjectId(i) for i in await member_privacy.undiscoverable_authors(db, cu) if ObjectId.is_valid(i)]\n'
                          '    if hidden_members:\n        query["_id"] = {"$nin": hidden_members}\n', "members directory")
    server = _in_function(server, '@api_router.get("/users/suggested")',
                          '    cand = [a for a in author_ids if a and a != self_id and a not in following]\n',
                          '    excluded = await member_privacy.discovery_excluded(db, cu)\n'
                          '    cand = [a for a in author_ids if a and a != self_id and a not in following and a not in excluded]\n',
                          "suggestions")
    server = _in_function(server, '@api_router.get("/search/users")',
                          '            {"banned": {"$ne": True}},\n',
                          '            {"banned": {"$ne": True}},\n'
                          '            {"_id": {"$nin": [ObjectId(i) for i in await member_privacy.undiscoverable_authors(db, user) if ObjectId.is_valid(i)]}},\n',
                          "member search")
    for route in ('@api_router.get("/media/{media_id}/related")', '@api_router.get("/recommendations")',
                  '@api_router.post("/ksi/search")'):
        server = _in_function(server, route, BLOCKED, BLOCKED_PRIVATE, route)
    server = _in_function(server, '@api_router.post("/ai/search")',
                          '    items = await _attach_liked(ranked[:60], cu)\n',
                          '    ranked = member_privacy.drop_authors(ranked, await member_privacy.discovery_excluded(db, cu))\n'
                          '    items = await _attach_liked(ranked[:60], cu)\n', "ai search")
    server = _in_function(server, '@api_router.get("/foryou")',
                          '    items = await _attach_liked(docs, user)\n',
                          '    docs = member_privacy.drop_authors(docs, await member_privacy.discovery_excluded(db, user))\n'
                          '    items = await _attach_liked(docs, user)\n', "for you")
    server = _in_function(server, '@api_router.get("/c/{key}")',
                          '    items = await _attach_liked(docs, cu)\n',
                          '    docs = member_privacy.drop_authors(docs, await member_privacy.discovery_excluded(db, cu))\n'
                          '    items = await _attach_liked(docs, cu)\n', "concept page")
    server = _in_function(server, '@api_router.get("/home/collections")',
                          '        docs = (await _media_by_ids(list(dict.fromkeys(cc["media_id"] for cc in ccs))))[:per]\n',
                          '        docs = member_privacy.drop_authors(await _media_by_ids(list(dict.fromkeys(cc["media_id"] for cc in ccs))),\n'
                          '                                           excluded_authors)[:per]\n', "home collections")
    server = _in_function(server, '@api_router.get("/home/collections")',
                          '    out = []\n', '    excluded_authors = await member_privacy.discovery_excluded(db, cu)\n    out = []\n',
                          "home collections setup")
    return server


def patch_app(app):
    app = _once(app, 'import OAuthCallback from "@/pages/OAuthCallback";\n',
                'import OAuthCallback from "@/pages/OAuthCallback";\nimport Settings from "@/pages/Settings";\n'
                'import PrivacyBlur from "@/components/PrivacyBlur";\n', "app imports")
    app = _once(app, '        <Route path="/saved" element={<ProtectedRoute><Saved /></ProtectedRoute>} />\n',
                '        <Route path="/saved" element={<ProtectedRoute><Saved /></ProtectedRoute>} />\n'
                '        <Route path="/settings" element={<ProtectedRoute><Settings /></ProtectedRoute>} />\n', "settings route")
    app = _once(app, "        <ConnectionGuard />\n", "        <ConnectionGuard />\n        <PrivacyBlur />\n", "blur mount")
    return app


def install_member_privacy(root, out):
    shutil.copy(root / "cloudflare" / "member_privacy.py", out / "backend" / "member_privacy.py")
    for name in ROOT_FILES:
        shutil.copyfile(root / name, out / name)
    server = out / "backend" / "server.py"
    server.write_text(patch_server(server.read_text(encoding="utf-8")), encoding="utf-8")
    app = out / "frontend" / "src" / "App.js"
    app.write_text(patch_app(app.read_text(encoding="utf-8")), encoding="utf-8")
