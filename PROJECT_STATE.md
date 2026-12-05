# KinkVault — project state

Updated: 2026-12-05 08:55 CST.

## Current focus
Cloudflare migration and initial loading/feed/media performance. Production: https://kinkvault.online. Working branch: cloudflare-performance; default: main.

## Approved decisions
Preserve existing UI and spinner; no skeleton loaders. Preserve authentication, privacy and access controls. Never cache private/authenticated responses in shared caches. Prefer indexed queries, bounded pagination, reduced redundant requests and safe caching.

## Verified repository progress
- a79ac70aabaa2ac8e948b19bceac61d6b05795c4: cloudflare_build.py patches StartupGate.jsx to mount children unless status is offline, removing the normal connection splash while retaining the outage screen. No authentication changes in this diff.
- fbdd7e5b28a12ac369ec608a03a1cab9371bc2a5: branch head before this documentation update; adds AGENTS.md continuity instructions.
- Both handoff documents successfully read from the working branch.

## Tests and deployment
GitHub returned no push workflow runs or combined status entries for a79ac70. No runtime tests executed in this handoff; Cloudflare deployment and live behavior remain unverified. Historical reports: Cloudflare deployment, R2 media, D1 migration, backend container, earlier commit 9a54b83 and subsequent container upload timeout. These remain unverified. Approximate archive size reported: 56,000 media files.

## Next actions
1. Verify Cloudflare build/deployment logs and deployed revision, including reported container upload timeout.
2. Confirm startup splash fix in production and measure initial load and feed/media latency.
3. Inspect and repair remaining bottlenecks, preserving UI/security; test and verify deployment.

## Handoff protocol
Read AGENTS.md and this file at session start. Retrieve only relevant code/logs. Update this file after meaningful changes with commits, tests, deployment evidence, blockers and next steps. Distinguish reported and verified facts. Never record credentials or tokens.
