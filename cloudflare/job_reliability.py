"""KV-018: pure rules for background job reliability (no database, no threads).

Retries with exponential backoff and an attempt cap, stale-heartbeat detection, a per-job
cost cap and the settings clamp. The generated backend imports this module; tests import it directly.
"""
from datetime import datetime, timedelta, timezone

DEFAULTS = {"max_attempts": 8, "max_concurrent_items": 4, "cost_cap_usd": 10.0}
LIMITS = {"max_attempts": (1, 20), "max_concurrent_items": (1, 8), "cost_cap_usd": (0.0, 1000.0)}

STALE_SECONDS = 120          # a running job with no heartbeat for this long is interrupted
CANCEL_STALE_SECONDS = 45    # ...or this long once Stop was pressed (heartbeat is every 10 s)
SLOW_KIND_STALE_SECONDS = {"categoryresort": 600}   # runs its own loop, no heartbeat thread
SELF_MANAGED_KINDS = ("enhance",)   # super-resolution keeps its own durable state and resumes itself
HEARTBEAT_SECONDS = 10
BACKOFF_BASE = 30
BACKOFF_CAP = 600
NON_RETRY_ATTEMPTS = 3       # jobs that never asked for auto-retry give up sooner

# Estimated Workers AI spend per item. Everything not listed costs nothing (CPU only).
ITEM_COST_USD = {"data-config": 0.0004, "ai": 0.0004, "ai-retag": 0.0004, "titles": 0.0004, "untitled": 0.0004,
                 "scenes": 0.0006, "media-analysis": 0.0004, "studio-detection": 0.0004, "archive-processing": 0.0004}
VIDEO_COST_FACTOR = 3
# One call per item whatever the media type (the scene backfill sends one 4-frame sheet per video).
FLAT_COST_KINDS = ("scenes",)
# These cost nothing and are safe to start again on their own after a restart.
AUTO_RESUME_KINDS = ("dupehash", "pixelscan")


def clean_settings(raw):
    """Clamp stored or posted settings to sane values; unknown keys are dropped."""
    raw = raw or {}
    out = {}
    for key, default in DEFAULTS.items():
        lo, hi = LIMITS[key]
        try:
            value = float(raw.get(key, default))
        except (TypeError, ValueError):
            value = default
        value = max(lo, min(hi, value))
        out[key] = round(value, 2) if key == "cost_cap_usd" else int(value)
    return out


def attempt_limit(max_attempts, auto_retry):
    return int(max_attempts) if auto_retry else min(int(max_attempts), NON_RETRY_ATTEMPTS)


def backoff_seconds(retry_round, hint=0):
    """Wait before retry round 1, 2, 3...: 30 s doubling up to 10 minutes, or the provider's hint if longer."""
    wait = min(BACKOFF_BASE * (2 ** max(0, retry_round - 1)), BACKOFF_CAP)
    return max(wait, int(hint or 0))


def item_cost(kind, media_type="image"):
    base = ITEM_COST_USD.get(kind, 0.0)
    if kind in FLAT_COST_KINDS:
        return base
    return base * (VIDEO_COST_FACTOR if media_type == "video" else 1)


def cap_reached(est_cost, cap):
    return bool(cap) and cap > 0 and est_cost >= cap


def stale_seconds(job):
    if job.get("cancel"):
        return CANCEL_STALE_SECONDS
    return SLOW_KIND_STALE_SECONDS.get(job.get("kind"), STALE_SECONDS)


def is_stale(job, now=None, live=False):
    """True when a job that claims to be running has no live worker and no recent heartbeat."""
    if live or job.get("status") not in ("running", "retrying"):
        return False
    now = now or datetime.now(timezone.utc)
    beat = job.get("updated_at")
    if isinstance(beat, str):
        try:
            beat = datetime.fromisoformat(beat)
        except ValueError:
            beat = None
    if not isinstance(beat, datetime):
        return True
    if beat.tzinfo is None:
        beat = beat.replace(tzinfo=timezone.utc)
    return now - beat > timedelta(seconds=stale_seconds(job))


def label(job):
    """One word for the admin panel."""
    status = job.get("status")
    if status in ("running", "retrying"):
        if job.get("cancel"):
            return "stopping"
        if status == "running" and job.get("dispatch_state") == "ready" and not job.get("execution_claim"):
            return "queued"
        return status
    if status == "paused":      # super-resolution, paused by a restart; it resumes itself
        return "restarting"
    if status == "stopped":
        if job.get("paused_reason") == "cost_cap":
            return "paused"
        return "interrupted" if job.get("interrupted") else "stopped"
    return status or "unknown"


# Explicit allowlists: unknown and self-managed jobs stay on the website.
AI_PROCESSOR_KINDS = frozenset(ITEM_COST_USD)
MEDIA_PROCESSOR_KINDS = frozenset(("upload-media", "video-conversion", "thumb", "thumbs", "thumbnails", "archive-covers", "dupehash", "pixelscan"))


def processor_role(kind):
    if kind in AI_PROCESSOR_KINDS:
        return "ai"
    if kind in MEDIA_PROCESSOR_KINDS:
        return "media"
    return "web"
