# KinkVault modernization roadmap

Start from the MongoDB-only `cloudflare-performance` production line. Keep the live feed and member access working. Complete phases in order and verify production after each deployment. Phase numbers below indicate sequencing. Dependencies list the main prerequisites in addition to that sequencing.

| Objective | Phase | Dependencies | Acceptance criteria | Status |
| --- | --- | --- | --- | --- |
| KV-007 Infrastructure audit and cleanup | 1, 6 | Production inventory, final approval | Map bindings and dependencies, reconcile dashboard, review deletion manifest and recovery before removal | Repository map started in PROJECT_STATE.md. Admin scan and reviewed delete for pixelated Tumblr-scrape PNGs added, with an audit record for recovery |
| KV-017 System diagnostics | 1 | KV-007 | Actionable endpoint, database, media, job and resource checks with no private data in reports | Read-only deployment check passed live on the current revision |
| KV-019 Integrity and recovery | 1 | KV-007, KV-017 | Verify a current backup and rehearse restore. Detect orphaned files, duplicates, invalid references and failed indexing. Review ambiguous repairs | Historical archive verified and bounded MongoDB check rehearsed locally. Current Atlas restore point and production integrity run pending |
| KV-023 Configuration rollback | 1 | KV-007, KV-019 | Version settings and migrations. Rehearse application and configuration rollback with data intact | Pending |
| KV-001 AI metadata repair | 2 | KV-017 | Verify title, description and tagging separately and through uploads, including persistence and failures | Vision model license accepted with owner approval and admin probe passes live. Automatic upload analysis and caption-grounded titles, tags and categories live. Untitled-post backfill added. Tagging model switched to Mistral Small 3.1 with Llama fallback. Signed-in upload verification pending |
| KV-002 Site performance | 2 | KV-017, baseline | Measure cold and warm mobile and desktop. Target LCP <2.5 s, INP <200 ms, CLS <0.1 and routine APIs <300 ms where feasible | Pending |
| KV-003 Seasonal startup flash | 2 | KV-017 | Disabled overlays never appear at startup. Test every seasonal option and loading/error states | Pending |
| KV-004 Profile performance | 2 | KV-002 | Profile loads promptly with paginated secondary content and preserved permissions | Pending |
| KV-005 Restore feed ranking | 2 | KV-017, KV-002 | Existing scorer verified for signed-in personalization, ranking and cache isolation | Home uses the existing scorer for All posts and Following. Local feed and filter smoke tests passed. Signed-in ranking validation pending |
| KV-016 Adaptive delivery | 2 | KV-019, KV-002 | Verify thumbnail-first lazy loading, responsive media, efficient pagination and private cache isolation | One live thumbnail served HTTP 206. Broader evaluation pending |
| KV-018 Intelligence orchestration | 3 | KV-017, KV-001, KV-002 | Prioritized, idempotent jobs with concurrency limits, retries, cost controls and dead-letter recovery | Pending |
| KV-006 Improve KSI | 3 | KV-017, KV-018 | Evaluate existing models and retrieval on relevance, cost and latency. Stage compatible index migrations | Existing hybrid retrieval retained. Evaluation pending |
| KV-009 Adaptive metadata | 3 | KV-001, KV-006, KV-018 | Track provenance, model and prompt versions, confidence and approved corrections. Verify safe reprocessing | Pending |
| KV-011 Adaptive recommendations | 3 | KV-005, KV-006, KV-018 | Verify useful personalization, diversity and user controls without sharing private activity | Pending |
| KV-012 Natural-language search | 3 | KV-006, KV-022 access controls | Validate semantic and keyword relevance with filters and permission checks | Pending |
| KV-015 Knowledge graph | 3 | KV-006, KV-009 | Demonstrate retrieval or classification benefit from measured relationships | Pending |
| KV-021 Model management | 3 | KV-018, KV-023 | Admin can compare, promote and roll back models and prompts with cost visibility | Pending |
| KV-008 Automatic upscaling | 4 | KV-016, KV-018, approved compute | Async enhancement keeps original, preserves identity and permissions, falls back safely, supports admin revert and video fidelity | FSRCNN 2× runs in the existing backend container only on pixelated or blurry media (detector thresholds configurable), on new uploads and through an admin backfill with preview, Stop, original kept, thumbnail refresh and per-item revert. Owner presses the backfill. Photo sets, longer videos and 4× pending |
| KV-013 Duplicate detection | 4 | KV-019, KV-018 | Evaluate exact, perceptual and semantic matches with human review and no automatic deletion | Pending |
| KV-014 Video intelligence | 4 | KV-006, KV-018 | Isolated scene analysis, representative thumbnails and searchable KSI metadata | Pending |
| KV-010 UI redesign | 5 | KV-002, KV-016 | Accessible, responsive media-first design across member, discovery, upload and account workflows | Home, navigation, Explore, profiles and gallery cards redesigned and browser-tested locally. Remaining workflows and production validation pending. Blue Vault phase 1 (navy/sapphire theme, serif display, floating 5/6-tab bar, Your privacy panel, Privacy by Design card) built as a visual-only PR. Blue Vault phase 2 replaced the remaining hardcoded cyan on Chat, Upload, Stories, Admin, Settings and other older pages with the blue tokens (spinners #0066FF; glow, holiday and announcement colour presets kept as cyan by design); iPhone Safari check by the owner |
| KV-020 Admin dashboard | 5 | KV-010, KV-017, KV-018, KV-021, KV-023 | Reuse admin UI for health, cost, security, jobs, models, configuration and recovery | Pending |
| KV-022 Security and moderation | All, final review in 6 | KV-007, KV-017 | Verify auth, privacy, abuse prevention, auditability, age and consent safeguards and human review | Search and trending metadata visibility verified on local MongoDB. Removed cross-account feed and media prefetch state. Member privacy controls (profile visibility, activity status, discoverability, incognito, preview blur) enforced server-side with per-role tests. Comprehensive production verification pending |

## Phase 1 checkpoint

The last independently confirmed public revision was `5ba47e0` with MongoDB health, non-empty public lists, signed-out account rejection and Google OAuth initiation. The baseline script captures status, revision, elapsed time and list counts without persisting response content. It does not measure browser vitals or cold starts.

The release gate also verifies a public thumbnail with `--media`. The first warm sample measured homepage 133 ms, feed 474 ms, and media list 311 ms. Run the check with `python3 scripts/production_check.py --revision <deployed-sha>` and the existing requests dependency. Next, reconcile Cloudflare and Atlas inventory with read access, verify the latest recoverable Atlas backup, and measure cold and browser performance before optimizing.

The post-upgrade outage no longer reproduced on deployed revision `f218d35`. The release gate passed, including MongoDB readiness and thumbnail retrieval. Resume backup verification, dashboard inventory and signed-in checks. See PROJECT_STATE.md.
