# KinkVault — Product Requirements Document

## Original Problem Statement
A gay kink and fetish site where users can upload videos and photos that everyone can see. Content must be indexed, searchable, and tagged.

## User Choices
- Auth: email+password (JWT). Google + Discord OAuth requested (DEFERRED — needs OAuth credentials).
- Uploads: both photos and videos.
- Features: likes, comments, user profiles/galleries, follow creators.
- Admin/moderation panel: yes.
- Visual style: dark, bold & edgy (crimson on obsidian, Oswald/Manrope/JetBrains Mono).

## Architecture
- **Backend**: FastAPI (`/app/backend/server.py`), MongoDB (motor), JWT auth (httpOnly cookie + Bearer fallback), Emergent object storage for media files via EMERGENT_LLM_KEY.
- **Frontend**: React 19 + react-router 7, Tailwind, sonner toasts, lucide icons. AuthContext + ProtectedRoute.
- Collections: users, media, likes, comments, follows.

## Personas
- Uploader/creator: posts tagged photos/videos, builds a following.
- Viewer: browses/searches the public wall, likes, comments, follows.
- Admin: moderates and removes content, monitors stats.

## Implemented (2026-06-23)
- 18+ age gate (localStorage persisted).
- Email/password register, login, logout, session, profile edit.
- Media upload (photo + video) to object storage with title/description/comma-tags.
- Public masonry Explore feed with search (title/desc/tag), tag-pill filter, media-type filter, recent/popular sort, popular tags.
- Media detail: image/video viewer, likes (toggle), comments, view count, tag links, owner/admin delete.
- Profiles `/u/:username`: galleries, post/follower/following counts, follow/unfollow, edit display name & bio.
- Admin panel `/admin`: stats cards + media grid moderation (delete), role-gated.
- Verified: 25/25 backend tests + full frontend suite passed.

## Backlog
- **P0**: Google OAuth + Discord OAuth login (awaiting client IDs/secrets).
- **P1**: Range/streaming responses for large videos; report/flag content for moderation queue; avatar uploads.
- **P2**: Pagination/infinite scroll; collections/favorites; notifications; follower feed; search autocomplete.

## Next Tasks
1. Collect Google + Discord OAuth credentials and wire up the social login buttons.
2. Add video streaming (HTTP Range) for large files.
3. Add a moderation/report queue for user-flagged content.

## Changelog
### 2026-06-24 — P0 deployment fix: cloud AI replaces local CLIP
- Removed heavy ML deps (torch, torchvision, open_clip_torch, timm) that broke Cloud Build.
- Added `backend/ai_engine.py`: cloud vision auto-tagging via Emergent LLM key (gemini-2.5-flash, emergentintegrations). Returns {tags, category, caption}; graceful fallback on NSFW refusal/error.
- Deleted `backend/clip_engine.py`. Media now stores `ai_tags`, `ai_caption`, `category`, `ai_analyzed` (no `embedding`).
- Semantic search (`_semantic_or_text_search`) + "For You" (`_foryou_rank`) rewritten as lightweight tag/keyword-overlap scoring (no vectors). Backfill endpoints now key off `ai_analyzed`.
- Verified end-to-end: upload→auto-tag (gym photo → sportswear/gym/muscular man, category "Sportswear & Gym"), search ranking, foryou fallback. deployment_agent: PASS (no blockers; ML usage no longer detected).
- Known non-blocker: N+1 query in admin users list (server.py ~1092) — perf only.

### NEXT (in progress): X/Twitter web scraper
- Pull videos/photos from a given X profile/page URL into a selectable grid, bulk-import chosen items. User can log into X if needed for private/auth access. Use emergentintegrations Web Scraper playbook.
