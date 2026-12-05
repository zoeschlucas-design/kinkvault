# KinkVault — project state

Updated: 2026-12-05. Historical handoff, not a live deployment audit.

## Current focus
Migration from Emergent to Cloudflare; optimize initial loading and feed/media performance. Production domain: https://kinkvault.online. Working branch: cloudflare-performance. Default branch: main (verified repository metadata).

## Owner decisions
Preserve existing UI and spinner; no skeleton loaders. Preserve authentication, privacy and access controls. Never cache private/authenticated responses in shared caches. Prefer indexed queries, bounded pagination, reduced redundant requests and safe caching.

## Historical status (requires verification)
Previous conversation reported Cloudflare deployment, R2 media storage, D1 migration and a backend container. Reported startup repair in StartupGate.jsx and cloudflare_build.py; reported commits 9a54b83 and a79ac70. A subsequent container upload reportedly timed out. Do not treat these reports as proof of current production state. Approximate archive size reported: 56,000 media files.

## Next actions
1. Inspect current branch, deployment configuration and actual code.
2. Verify which performance changes are already committed and deployed.
3. Repair remaining bottlenecks; test and preserve existing UI/security.
4. Verify deployment and record measured results.

## Handoff protocol
Read AGENTS.md and this file at the start of each session. Update this file after meaningful changes with commit, tests, deployment evidence, blockers and next action. Keep concise; move detailed historical material into separate docs only when necessary. Never record credentials or tokens. Distinguish planned, reported and verified facts.
