"""KV-018: reliability for the existing background jobs, installed into the generated backend.

The shared runner _run_backfill keeps its signature, so every existing job (AI data config,
untitled backfill, thumbnails, pixel scan and delete, super-resolution, duplicate hashing) gets:
  - retries with exponential backoff and a max attempt count (dead-letter after that),
  - a heartbeat, so a job whose worker died in a restart is marked stopped (interrupted)
    instead of staying "running" forever, and Stop works on it,
  - every item stored in backfill_job_items, so an interrupted or paused job can Resume and
    the failed items can be listed and retried,
  - a global concurrency limit and a per-job cost cap that pauses the job.
Each replaced block must match exactly once so an upstream change fails the build.
"""
import shutil

RUNNER = r'''
# ---- Background job reliability (KV-018)
import job_reliability

_JOB_LIVE = set()
_JOB_LIVE_LOCK = threading.Lock()
_JOB_CONF = {"at": 0.0, "value": None}


def _job_settings(sync=None):
    """Settings document, cached for 15 seconds."""
    now = time.time()
    if _JOB_CONF["value"] is None or now - _JOB_CONF["at"] > 15:
        try:
            doc = (sync or sync_db()).job_settings.find_one({"_id": "jobs"}) or {}
        except Exception:
            doc = {}
        _JOB_CONF.update(at=now, value=job_reliability.clean_settings(doc))
    return _JOB_CONF["value"]


class _JobSlots:
    """Limit on items being processed at once across all jobs."""

    def __init__(self):
        self.cond = threading.Condition()
        self.used = 0

    def acquire(self, limit):
        with self.cond:
            while self.used >= max(1, limit()):
                self.cond.wait(5)
            self.used += 1

    def release(self):
        with self.cond:
            self.used = max(0, self.used - 1)
            self.cond.notify()


_JOB_SLOTS = _JobSlots()
_JOB_NO_AI = object()


def _job_store_items(sync, job_id, payload):
    """Keep every item so the job can resume and failures can be listed. A failure here never stops the job."""
    try:
        now = datetime.now(timezone.utc)
        for i in range(0, len(payload), 1000):
            sync.backfill_job_items.insert_many([
                {"job_id": job_id, "id": m["id"], "status": "pending", "attempts": 0, "item": m, "created_at": now}
                for m in payload[i:i + 1000]], ordered=False)
        sync.backfill_jobs.update_one({"job_id": job_id}, {"$set": {"resumable": True}})
    except Exception as e:
        logger.warning(f"job items not stored for {job_id}: {e}")
        sync.backfill_jobs.update_one({"job_id": job_id}, {"$set": {"resumable": False}})


def _run_backfill(job_id: str, payload: list, worker, max_workers: int = 3, pace_seconds: float = 0.0,
                  auto_retry: bool = False, resume: bool = False, carry: list = None, executor: str = "web", accepted=None):
    # A non-expiring execution claim deliberately fails closed on process loss.
    # Recovery must verify the old executor is dead before clearing this claim.
    import uuid
    sync = sync_db()
    token = uuid.uuid4().hex
    job = sync.backfill_jobs.find_one({"job_id": job_id}, {"kind": 1, "prepare_media": 1, "retry_due_at": 1, "retry_round": 1}) or {}
    role = job_reliability.processor_role(job.get("kind"))
    if executor != "web" and executor != role:
        return
    query = {"job_id": job_id, "execution_claim": {"$exists": False}, "status": {"$in": ["running", "retrying"]}}
    query["dispatch_state"] = {"$ne": "ready"} if executor == "web" else "ready"
    query["cancel"] = {"$ne": True}
    if executor != "web":
        query.update(_processor_ready_filter(executor))
    claimed = sync.backfill_jobs.update_one(
        query,
        {"$set": {"execution_claim": token, "execution_started_at": datetime.now(timezone.utc), "target_processor": role, "execution_processor": executor, "dispatch_state": "executing"}})
    if not claimed.modified_count:
        return
    if accepted is not None:
        _processor_claim_slot(accepted, job_id=job_id, kind=job.get("kind") or "unknown")
        accepted.set()
    deferred = None
    try:
        import os
        if executor == "web" and role != "web" and not resume and not carry and os.environ.get("KV_DISTRIBUTED_JOBS") == "1" and _job_worker(getattr(worker, "__name__", "")) is worker:
            _job_store_items(sync, job_id, payload)
            stored = sync.backfill_jobs.find_one({"job_id": job_id}, {"resumable": 1}) or {}
            if stored.get("resumable") and sync.backfill_job_items.count_documents({"job_id": job_id, "status": "pending"}) == len(payload):
                sync.backfill_jobs.update_one({"job_id": job_id, "execution_claim": token}, {"$set": {
                    "dispatch_state": "ready", "worker": worker.__name__, "params": {"workers": max_workers, "pace": pace_seconds, "auto_retry": auto_retry},
                    "updated_at": datetime.now(timezone.utc)}, "$unset": {"execution_claim": "", "execution_started_at": ""}})
                _notify_processor(role)
                return
            # Incomplete persistence must not be dispatched or silently duplicated.
            sync.backfill_jobs.update_one({"job_id": job_id}, {"$set": {"status": "stopped", "paused_reason": "dispatch_persistence_failed"}})
            return
        if job.get("prepare_media") is not None:
            if executor != role or role not in ("ai", "media"):
                raise RuntimeError("Work-list preparation requires the assigned processor")
            payload = _prepare_media_items(sync, job_id, token, job["prepare_media"])
            if not payload:
                return
        if executor == "web":
            return _run_backfill_claimed(job_id, payload, worker, max_workers, pace_seconds, auto_retry, resume, carry)
        deferred = _run_backfill_claimed(job_id, payload, worker, max_workers, pace_seconds,
                                         auto_retry, resume, carry, defer_retries=True,
                                         ready_round=job.get("retry_round") if job.get("retry_due_at") else None)
    except Exception:
        sync.backfill_jobs.update_one({"job_id": job_id, "execution_claim": token}, {"$set": {"status": "stopped", "interrupted": True, "paused_reason": "media_selection_failed" if job.get("prepare_media") is not None else "executor_error", "updated_at": datetime.now(timezone.utc)}})
        raise
    finally:
        claim = {"job_id": job_id, "execution_claim": token}
        release = {"execution_claim": "", "execution_started_at": ""}
        if deferred:
            queued = sync.backfill_jobs.update_one({**claim, "cancel": {"$ne": True}}, {
                "$set": {**deferred, "dispatch_state": "ready"}, "$unset": release})
            if not queued.modified_count:
                sync.backfill_jobs.update_one(claim, {"$set": {
                    "status": "stopped", "retry_pending": 0, "updated_at": datetime.now(timezone.utc)},
                    "$unset": {**release, "dispatch_state": "", "retry_due_at": "", "next_retry_at": ""}})
        else:
            sync.backfill_jobs.update_one(claim, {"$unset": {
                **release, "dispatch_state": "", "retry_due_at": "", "next_retry_at": ""}})


def _run_backfill_claimed(job_id: str, payload: list, worker, max_workers: int = 3, pace_seconds: float = 0.0,
                  auto_retry: bool = False, resume: bool = False, carry: list = None,
                          defer_retries: bool = False, ready_round: int = None):
    """Run worker(item) -> True | reason over payload with live progress, a heartbeat, retries with
    backoff (max attempts from the job settings), a concurrency limit and a cost cap. Permanent
    failures ("PERM:") are never retried. Items that use up their attempts are left in the failed
    list (dead letter) for the admin to retry. Stop is the cancel flag; a cost cap pauses the job."""
    from concurrent.futures import ThreadPoolExecutor
    import threading
    import time as _t
    sync = sync_db()
    conf = _job_settings(sync)
    job = sync.backfill_jobs.find_one({"job_id": job_id}, {"kind": 1, "est_cost_usd": 1, "cost_cap_override": 1}) or {}
    kind = job.get("kind", "")
    max_workers = max(1, min(int(max_workers or 1), conf["max_concurrent_items"]))
    limit = job_reliability.attempt_limit(conf["max_attempts"], auto_retry)
    lock = threading.Lock()
    retry_q = []
    attempts = {}
    hint = {"wait": 0}
    cap = job.get("cost_cap_override")
    state = {"paused": None, "cost": float(job.get("est_cost_usd") or 0), "cap": conf["cost_cap_usd"] if cap is None else float(cap)}
    for m in (carry or []):
        attempts[m["id"]] = int(m.pop("_attempts", 0) or 0)
        retry_q.append(m)
    with _JOB_LIVE_LOCK:
        _JOB_LIVE.add(job_id)
    stop_beat = threading.Event()

    def beat():
        while not stop_beat.wait(job_reliability.HEARTBEAT_SECONDS):
            try:
                sync.backfill_jobs.update_one({"job_id": job_id}, {"$set": {"updated_at": datetime.now(timezone.utc)}})
            except Exception:
                pass

    threading.Thread(target=beat, daemon=True).start()
    sync.backfill_jobs.update_one({"job_id": job_id}, {"$set": {
        "worker": getattr(worker, "__name__", ""), "params": {"workers": max_workers, "pace": pace_seconds, "auto_retry": bool(auto_retry)},
        "status": "running", "updated_at": datetime.now(timezone.utc)}})
    if not resume:
        _job_store_items(sync, job_id, payload)

    def halted():
        return bool(state["paused"]) or _job_cancelled(sync, job_id)

    paid = bool(job_reliability.item_cost(kind))

    def attempt(m):
        try:
            r = worker(m)
            if r is True:
                return True, ""
            if r is _JOB_NO_AI:
                return True, "no_ai_request"
            return False, str(r) if r else "processing failed"
        except Exception as e:
            logger.error(f"Backfill item failed {m.get('id')}: {e}")
            mm = re.search(r"retry in (?:(\d+)h)?(?:(\d+)m)?([\d.]+)?s", str(e))
            if mm:
                secs = int(mm.group(1) or 0) * 3600 + int(mm.group(2) or 0) * 60 + float(mm.group(3) or 0)
                hint["wait"] = max(hint["wait"], min(int(secs) + 15, 3 * 3600))
            return False, _ai_reason(e)

    resource_lock = threading.Lock()
    resource_state = {"until": 0, "limited": False}

    def one(m, rnd):
        if halted():
            return
        def available_slots():
            configured = _job_settings(sync)["max_concurrent_items"]
            if _kri_pressure(sync)["limited"]:
                return 1
            try:
                import psutil
                with resource_lock:
                    now = _t.monotonic()
                    if now >= resource_state["until"]:
                        cpu = psutil.cpu_percent(interval=0.1)
                        ram = psutil.virtual_memory().percent
                        resource_state["limited"] = (cpu >= 70 or ram >= 70) if resource_state["limited"] else (cpu >= 85 or ram >= 80)
                        resource_state["until"] = now + 10
                    if resource_state["limited"]:
                        return 1
            except Exception:
                pass
            return configured
        _JOB_SLOTS.acquire(available_slots)
        try:
            if halted():
                return
            if paid:
                # Leave this marker if the executor dies after submission but before recording
                # a result. An interrupted paid attempt must never be replayed automatically.
                item = sync.backfill_job_items.update_one(
                    {"job_id": job_id, "id": m["id"], "status": {"$in": ["pending", "failed"]}},
                    {"$set": {"status": "submitted"}})
                if not item.modified_count:
                    existing = sync.backfill_job_items.find_one({"job_id": job_id, "id": m["id"]}, {"status": 1})
                    if existing and existing.get("status") in ("done", "submitted"):
                        return
                    raise RuntimeError("Missing durable record for paid item")
            ok, reason = attempt(m)
        finally:
            _JOB_SLOTS.release()
        if paid and not ok and any(marker in reason.lower() for marker in ("timed out", "timeout", "connection reset")):
            reason = _PERM + "Paid request outcome unknown after a connection failure; held to avoid a duplicate charge."
        permanent = reason.startswith(_PERM)
        reason = reason[len(_PERM):] if permanent else reason
        now = datetime.now(timezone.utc)
        n = attempts.get(m["id"], 0) + 1
        attempts[m["id"]] = n
        dead = (not ok) and (not permanent) and n >= limit
        if ok:
            sync.backfill_job_items.update_one({"job_id": job_id, "id": m["id"]}, {"$set": {"status": "done", "attempts": n, "done_at": now}, "$unset": {"reason": ""}})
        else:
            sync.backfill_job_items.update_one({"job_id": job_id, "id": m["id"]}, {"$set": {
                "status": "failed", "attempts": n, "reason": reason, "permanent": permanent, "dead": dead, "failed_at": now}})
        if rnd == 0:
            upd = {"$inc": {"processed": 1, "failed": 0 if ok else 1}, "$set": {"updated_at": now, "last_item_at": now}}
            if not ok:
                upd["$push"] = {"skipped": {"id": m["id"], "title": m.get("title") or "Untitled",
                                            "media_type": m.get("media_type", "image"), "reason": reason,
                                            "attempts": n, "permanent": permanent, "dead": dead}}
            sync.backfill_jobs.update_one({"job_id": job_id}, upd)
        elif ok:
            sync.backfill_jobs.update_one({"job_id": job_id}, {
                "$inc": {"failed": -1, "recovered": 1}, "$pull": {"skipped": {"id": m["id"]}},
                "$set": {"updated_at": now}})
        else:
            sync.backfill_jobs.update_one({"job_id": job_id, "skipped.id": m["id"]}, {
                "$set": {"skipped.$.reason": reason, "skipped.$.permanent": permanent, "skipped.$.dead": dead,
                         "skipped.$.attempts": n, "updated_at": now}})
        if ok:
            c = 0 if reason == "no_ai_request" else job_reliability.item_cost(kind, m.get("media_type", "image"))
            if c:
                with lock:
                    state["cost"] += c
                    over = job_reliability.cap_reached(state["cost"], state["cap"])
                sync.backfill_jobs.update_one({"job_id": job_id}, {"$inc": {"est_cost_usd": c}})
                if over and not state["paused"]:
                    state["paused"] = "cost_cap"
                    sync.backfill_jobs.update_one({"job_id": job_id}, {"$set": {"paused_reason": "cost_cap", "cost_cap_usd": state["cap"]}})
        else:
            if not permanent and not dead:
                with lock:
                    retry_q.append(m)

    def run_pass(items, rnd, workers, pace):
        if pace > 0 or workers <= 1:
            for m in items:
                if halted():
                    return
                one(m, rnd)
                if pace > 0:
                    _t.sleep(pace)
        else:
            with ThreadPoolExecutor(max_workers=workers) as ex:
                list(ex.map(lambda m: one(m, rnd), items))

    deferred = None
    try:
        first = list(retry_q) if carry else []
        if carry:
            retry_q.clear()
        run_pass(payload, 0, max_workers, pace_seconds)
        retry_q.extend(first)
        rnd = ready_round or 1
        while retry_q and rnd < limit and not halted():
            if ready_round != rnd:
                wait = job_reliability.backoff_seconds(rnd, hint["wait"])
                hint["wait"] = 0
                now = datetime.now(timezone.utc)
                due = now + timedelta(seconds=wait)
                retry = {"status": "retrying", "retry_round": rnd, "retry_pending": len(retry_q),
                         "next_retry_at": due.isoformat(), "updated_at": now}
                if defer_retries:
                    deferred = {**retry, "retry_due_at": due}
                    return deferred
                sync.backfill_jobs.update_one({"job_id": job_id}, {"$set": retry})
                for _ in range(int(wait // 3)):
                    if halted():
                        break
                    _t.sleep(3)
            if halted():
                break
            items = list(retry_q)
            retry_q.clear()
            sync.backfill_jobs.update_one({"job_id": job_id}, {"$set": {"status": "running", "retry_pending": len(items)}})
            run_pass(items, rnd, 1, max(pace_seconds, 2.0))
            rnd += 1
    finally:
        stop_beat.set()
        with _JOB_LIVE_LOCK:
            _JOB_LIVE.discard(job_id)
        if deferred is None:
            final = "stopped" if halted() else "done"
            sync.backfill_jobs.update_one(
                {"job_id": job_id},
                {"$set": {"status": final, "retry_pending": 0, "updated_at": datetime.now(timezone.utc)}},
            )



'''

ENDPOINTS = r'''def _jobs_mark_stale(sync=None):
    """A job whose worker is gone (container restart, crash) keeps status running forever.
    Mark it stopped and interrupted once its heartbeat is stale, so Stop and the progress
    panel finish and Resume is offered. A job that this process is running is never touched."""
    sync = sync or sync_db()
    now = datetime.now(timezone.utc)
    with _JOB_LIVE_LOCK:
        live = list(_JOB_LIVE)
    base = {"execution_claim": {"$exists": False}, "dispatch_state": {"$ne": "ready"}, "status": {"$in": ["running", "retrying"]}, "job_id": {"$nin": live}, "kind": {"$nin": list(job_reliability.SELF_MANAGED_KINDS)}}
    changed = 0
    cutoffs = [({**base, "cancel": True, "updated_at": {"$lt": now - timedelta(seconds=job_reliability.CANCEL_STALE_SECONDS)}}, False)]
    slow = list(job_reliability.SLOW_KIND_STALE_SECONDS)
    cutoffs.append(({**base, "kind": {"$nin": slow + list(job_reliability.SELF_MANAGED_KINDS)}, "updated_at": {"$lt": now - timedelta(seconds=job_reliability.STALE_SECONDS)}}, True))
    for kind, secs in job_reliability.SLOW_KIND_STALE_SECONDS.items():
        cutoffs.append(({**base, "kind": kind, "updated_at": {"$lt": now - timedelta(seconds=secs)}}, True))
    for query, interrupted in cutoffs:
        fields = {"status": "stopped", "retry_pending": 0, "updated_at": now}
        if interrupted:
            fields.update(interrupted=True, interrupted_at=now)
        changed += sync.backfill_jobs.update_many(query, {"$set": fields}).modified_count
    return changed


@api_router.post("/admin/backfill-stop/{job_id}")
async def admin_backfill_stop(job_id: str, staff: dict = Depends(require_staff)):
    parent = await db.backfill_jobs.find_one({"job_id": job_id, "kind": "archive-processing"}, {"_id": 1})
    if parent:
        child = {"job_id": "covers:" + job_id, "status": {"$in": ["running", "retrying"]}}
        await db.backfill_jobs.update_one(child, {"$set": {"cancel": True}})
        await db.backfill_jobs.update_one({**child, "execution_claim": {"$exists": False},
            "dispatch_state": "ready"}, {"$set": {"status": "stopped", "retry_pending": 0,
                "updated_at": datetime.now(timezone.utc)}, "$unset": {"dispatch_state": "",
                "retry_due_at": "", "next_retry_at": ""}})
    res = await db.backfill_jobs.update_one({"job_id": job_id}, {"$set": {"cancel": True}})
    if not res.matched_count:
        raise HTTPException(status_code=404, detail="Job not found")
    ready = await db.backfill_jobs.update_one({"job_id": job_id, "dispatch_state": "ready",
        "execution_claim": {"$exists": False}}, {"$set": {
        "status": "stopped", "retry_pending": 0, "updated_at": datetime.now(timezone.utc)},
        "$unset": {"dispatch_state": "", "retry_due_at": "", "next_retry_at": ""}})
    if ready.matched_count:
        return {"ok": True, "status": "stopped", "interrupted": False}
    await run_in_threadpool(_jobs_mark_stale)
    job = await db.backfill_jobs.find_one({"job_id": job_id}, {"status": 1, "interrupted": 1})
    return {"ok": True, "status": (job or {}).get("status"), "interrupted": bool((job or {}).get("interrupted"))}


@api_router.get("/admin/backfill-active")
async def admin_backfill_active(staff: dict = Depends(require_staff)):
    await run_in_threadpool(_jobs_mark_stale)
    rows = await db.backfill_jobs.find(
        {"status": {"$in": ["running", "retrying"]}, "cancel": {"$ne": True}},
        {"_id": 0, "job_id": 1, "kind": 1}).sort([("created_at", -1)]).limit(10).to_list(10)
    # A finished metadata pass is still visible in Content while its covers run.
    cover_ids = [row["job_id"][len("covers:"):] for row in rows
                 if row["job_id"].startswith("covers:")]
    if cover_ids:
        parents = await db.backfill_jobs.find({"job_id": {"$in": cover_ids}, "kind": "archive-processing",
            "status": "done"}, {"_id": 0, "job_id": 1, "kind": 1}).to_list(len(cover_ids))
        archive_children = {"covers:" + row["job_id"] for row in parents}
        rows = parents + [row for row in rows if row["job_id"] not in archive_children]
    return rows


@api_router.get("/admin/backfill-status/{job_id}")
async def admin_backfill_status(job_id: str, staff: dict = Depends(require_staff)):
    await run_in_threadpool(_jobs_mark_stale)
    j = await db.backfill_jobs.find_one({"job_id": job_id}, {"_id": 0})
    if not j:
        raise HTTPException(status_code=404, detail="Job not found")
    j["progress_state"] = {"done": "completed", "failed": "failed"}.get(j.get("status"), j.get("status"))
    if j.get("interrupted"):
        j["progress_state"] = "interrupted"
    elif j.get("dispatch_state") == "ready" and j.get("status") != "retrying":
        diagnostic = await db.processor_diagnostics.find_one({"_id": j.get("target_processor")})
        j["progress_state"] = "queued"
        if diagnostic and diagnostic.get("stage") in ("starting_processor", "waiting_for_resources", "failed"):
            j["progress_state"] = diagnostic["stage"]
            j["dispatch_reason"] = diagnostic.get("reason")
    elif j.get("execution_claim") and j.get("status") in ("running", "retrying"):
        j["progress_state"] = "preparing" if j.get("prepare_media") is not None else "processing"
    if j.get("paused_reason") == "media_selection_failed":
        j["dispatch_reason"] = "AI or Media could not prepare the work list. Resume the same job to retry."
    if j.get("kind") == "archive-processing":
        covers = await db.backfill_jobs.find_one({"job_id": "covers:" + job_id},
            {"_id": 0, "status": 1, "total": 1, "processed": 1, "failed": 1})
        if covers:
            j["covers"] = covers
            if j["status"] == "done" and covers.get("status") in ("running", "retrying"):
                j.update(status="running", progress_state="preparing_covers")
    j.pop("prepare_media", None)
    j.pop("retry_due_at", None)
    for k in ("created_at", "updated_at", "interrupted_at"):
        if isinstance(j.get(k), datetime):
            j[k] = j[k].isoformat()
    return j


def _cpu_diagnostic_sample():
    import psutil, time
    root = psutil.Process()
    processes = [root] + root.children(recursive=True)
    samples = []
    for p in processes[:128]:
        try:
            samples.append((p, p.cpu_times(), p.name()))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    start = time.monotonic()
    host = psutil.cpu_percent(interval=0.25)
    elapsed = max(time.monotonic() - start, 0.001)
    rows = []
    for p, before, name in samples:
        try:
            after = p.cpu_times()
            cpu = max(0, (after.user + after.system - before.user - before.system) / elapsed * 100)
            rows.append({"pid": p.pid, "name": name, "cpu_percent": round(cpu, 1),
                         "rss_bytes": p.memory_info().rss, "application": p.pid == root.pid})
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    rows.sort(key=lambda row: row["cpu_percent"], reverse=True)
    app_rss = next((row["rss_bytes"] for row in rows if row["application"]), None)
    memory = psutil.virtual_memory()
    return {"host_cpu": host, "logical_cpus": psutil.cpu_count(),
            "application_cpu": next((row["cpu_percent"] for row in rows if row["application"]), None),
            "child_cpu": round(sum(row["cpu_percent"] for row in rows if not row["application"]), 1),
            "processes": rows[:12], "sampled_processes": len(rows),
            "application_rss_bytes": app_rss,
            "child_rss_bytes": sum(row["rss_bytes"] for row in rows if not row["application"]),
            "host_memory_percent": memory.percent,
            "application_uptime_seconds": max(0, time.time() - root.create_time()),
            "sampled_at": datetime.now(timezone.utc).isoformat()}


@api_router.get("/admin/cpu-diagnostics")
async def admin_cpu_diagnostics(response: StarletteResponse, admin: dict = Depends(require_admin)):
    _no_store_jobs(response)
    try:
        return await run_in_threadpool(_cpu_diagnostic_sample)
    except (ImportError, OSError):
        raise HTTPException(status_code=503, detail="CPU diagnostics unavailable")


@api_router.get("/admin/processors")
async def admin_processors(response: StarletteResponse, admin: dict = Depends(require_admin)):
    """Report actual job ownership, not inferred container health."""
    _no_store_jobs(response)
    rows = await db.backfill_jobs.find(
        {"status": {"$in": ["running", "retrying"]}},
        {"_id": 0, "job_id": 1, "kind": 1, "execution_processor": 1,
         "target_processor": 1, "updated_at": 1}).limit(100).to_list(100)
    metrics = {"role": "web"}
    try:
        import psutil
        cpu = await run_in_threadpool(lambda: psutil.cpu_percent(interval=0.1))
        memory = psutil.virtual_memory()
        metrics.update(cpu_percent=cpu, memory_percent=memory.percent,
                       host_cpu_percent=cpu, host_memory_percent=memory.percent,
                       logical_cpus=psutil.cpu_count() or 1, memory_total_bytes=memory.total)
    except ImportError:
        pass
    remote = await db.processor_metrics.find({}, {"_id": 0}).limit(2).to_list(2)
    dispatch = await db.processor_diagnostics.find({}, {"_id": 0}).limit(2).to_list(2)
    roles = ("web", "ai", "media")
    counts = {role: {"active": 0, "queued": 0, "completed": 0} for role in roles}
    # Group each indexed query family once instead of repeating it for every role.
    for label, field, match in (
        ("active", "execution_processor", {"execution_claim": {"$exists": True}, "status": {"$in": ["running", "retrying"]}}),
        ("queued", "target_processor", {"dispatch_state": "ready", "cancel": {"$ne": True}, "status": {"$in": ["running", "retrying"]}}),
        ("completed", "execution_processor", {"status": "done"}),
    ):
        match[field] = {"$in": list(roles)}
        async for group in db.backfill_jobs.aggregate([{"$match": match}, {"$group": {"_id": "$"+field, "count": {"$sum": 1}}}], maxTimeMS=3000):
            if group["_id"] in counts:
                counts[group["_id"]][label] = group["count"]
    ksi_state = await db.ksi_progress.find_one({"_id": "state"}, {"_id": 0, "execution_claim": 0})
    if ksi_state and ksi_state.get("running"):
        if ksi_state.get("dispatch_state") == "ready": counts["ai"]["queued"] += 1
        if ksi_state.get("dispatch_state") == "executing": counts["ai"]["active"] += 1
    for sample in remote:
        for slot in sample.get("slots", [sample.get("slot") or {}]):
            if not slot.get("job_id"):
                continue
            progress = await db.backfill_jobs.find_one({"job_id": slot["job_id"]},
                {"_id": 0, "processed": 1, "total": 1, "updated_at": 1, "last_item_at": 1})
            if progress:
                slot.update(progress)
    pressure = await run_in_threadpool(_kri_pressure, sync_db())
    pressure.pop("expires", None)
    return {"ok": True, "resource_policy": pressure, "local": metrics, "counts": counts, "ksi": ksi_state,
            "jobs": rows, "remote": remote, "dispatch": dispatch,
            "remote_metrics_available": any(x.get("available") and x.get("received_at", "") >=
                (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat() for x in remote)}


@api_router.get("/admin/kri/settings")
async def admin_kri_settings(response: StarletteResponse, admin: dict = Depends(require_admin)):
    _no_store_jobs(response)
    settings = await db.kri_policy.find_one({"_id": "settings"}) or {}
    return {"pause_bulk": settings.get("pause_bulk") is True, "quiet_hours_only": settings.get("quiet_hours_only") is True}

@api_router.get("/admin/kri/history")
async def admin_kri_history(response: StarletteResponse, admin: dict = Depends(require_admin)):
    _no_store_jobs(response)
    row = await db.kri_policy.find_one({"_id": "web"}, {"history": 1}) or {}
    samples = row.get("history", [])
    recent = samples[-12:]
    advice = []
    if recent:
        if sum(bool(x.get("limited")) for x in recent) >= len(recent)/2:
            advice.append("Frequent pressure: reduce bulk concurrency and inspect CPU diagnostics.")
        if sum(x.get("db_ms", 0) >= 500 for x in recent) >= 2:
            advice.append("Repeated database latency: inspect Atlas slow queries and indexes.")
    hours = {}
    for x in samples:
        try:
            hour = datetime.fromisoformat(x["at"]).hour
            hours.setdefault(hour, []).append(x)
        except (ValueError, KeyError, TypeError):
            continue
    quiet = sorted(({"hour_utc": h, "samples": len(xs), "pressure_fraction": sum(bool(x.get("limited")) for x in xs)/len(xs)} for h,xs in hours.items() if len(xs)>=6), key=lambda x: (x["pressure_fraction"], -x["samples"]))[:3]
    return {"samples": samples, "recommendations": advice, "observed_quiet_hours": quiet, "cost_policy": "No automatic scaling or paid resource changes"}

@api_router.get("/admin/kri/database")
async def admin_kri_database(response: StarletteResponse, admin: dict = Depends(require_admin)):
    _no_store_jobs(response)
    def inspect():
        import pymongo
        sync = sync_db()
        try:
            with pymongo.timeout(3):
                status = sync.client.admin.command("serverStatus", metrics=1)
            query = status.get("metrics", {}).get("queryExecutor", {})
            returned = status.get("metrics", {}).get("document", {}).get("returned")
            scanned = query.get("scanned")
            objects = query.get("scannedObjects")
            return {"available": isinstance(returned, (int,float)) and isinstance(scanned, (int,float)), "keys_examined": scanned, "documents_examined": objects, "documents_returned": returned, "scope": "cumulative counters on connected MongoDB server, not Atlas interval metrics"}
        except Exception:
            return {"available": False, "scope": "MongoDB server counters unavailable with current permissions"}
    return await run_in_threadpool(inspect)

@api_router.get("/admin/kri/index-plans")
async def admin_kri_index_plans(response: StarletteResponse, admin: dict = Depends(require_admin)):
    """Read-only, bounded planner inspection; no execution or index creation."""
    _no_store_jobs(response)
    def inspect():
        import pymongo
        sync = sync_db()
        shapes = [
            ("gallery_recent", "media", {"is_deleted": {"$ne": True}, "hidden": {"$ne": True}, "is_private": {"$ne": True}}, {"featured": -1, "created_at": -1}),
            ("gallery_popular", "media", {"is_deleted": {"$ne": True}, "hidden": {"$ne": True}, "is_private": {"$ne": True}}, {"featured": -1, "likes_count": -1}),
            ("members_active", "users", {"banned": {"$ne": True}}, {"last_active": -1, "created_at": -1}),
            ("jobs_recent", "backfill_jobs", {}, {"created_at": -1}),
            ("jobs_ready", "backfill_jobs", {"dispatch_state": "ready", "target_processor": "ai", "status": "running", "execution_claim": {"$exists": False}, "cancel": {"$ne": True}}, None),
        ]
        out = []
        def summarize(node, stages, indexes):
            if isinstance(node, dict):
                if isinstance(node.get("stage"), str):
                    stages.add(node["stage"])
                if isinstance(node.get("indexName"), str):
                    indexes.add(node["indexName"])
                for value in node.values():
                    summarize(value, stages, indexes)
            elif isinstance(node, list):
                for value in node:
                    summarize(value, stages, indexes)
        for name, collection, query, sort in shapes:
            try:
                cmd = {"find": collection, "filter": query, "limit": 40, "maxTimeMS": 1000}
                if sort:
                    cmd["sort"] = sort
                with pymongo.timeout(2):
                    plan = sync.command("explain", cmd, verbosity="queryPlanner")
                stages, indexes = set(), set()
                summarize(plan.get("queryPlanner", {}).get("winningPlan", {}), stages, indexes)
                out.append({"query": name, "stages": sorted(stages), "indexes": sorted(indexes)})
            except Exception:
                out.append({"query": name, "available": False})
        return {"plans": out, "scope": "representative query shapes; planner only, not execution statistics"}
    return await run_in_threadpool(inspect)

@api_router.post("/admin/kri/analyze")
async def admin_kri_analyze(response: StarletteResponse, admin: dict = Depends(require_admin)):
    import os, requests
    from pymongo.errors import DuplicateKeyError
    _no_store_jobs(response)
    now = datetime.now(timezone.utc).isoformat()
    cutoff = (datetime.now(timezone.utc)-timedelta(minutes=15)).isoformat()
    row = await db.kri_policy.find_one({"_id": "web"}, {"history": 1}) or {}
    samples = [{k: x[k] for k in ("cpu", "ram", "db_ms", "limited")} for x in row.get("history", [])[-48:] if all(k in x for k in ("cpu", "ram", "db_ms", "limited"))]
    if len(samples) < 6:
        raise HTTPException(status_code=409, detail="At least six resource samples required")
    try:
        await db.kri_policy.update_one({"_id": "analysis", "$or": [{"requested_at": {"$lt": cutoff}}, {"requested_at": {"$exists": False}}]}, {"$set": {"requested_at": now}}, upsert=True)
    except DuplicateKeyError:
        raise HTTPException(status_code=429, detail="AI analysis limited to once every 15 minutes")
    def analyze():
        r = requests.post(os.environ["KV_BRIDGE_URL"].rstrip("/") + "/__internal/kri-analysis", json=samples, headers={"Authorization": "Bearer " + os.environ["KV_BRIDGE_TOKEN"]}, timeout=(3, 45), allow_redirects=False)
        r.raise_for_status()
        return r.json()["recommendation"]
    try:
        recommendation = await run_in_threadpool(analyze)
    except Exception:
        raise HTTPException(status_code=503, detail="AI analysis unavailable")
    await db.kri_policy.update_one({"_id": "analysis"}, {"$set": {"recommendation": recommendation, "analyzed_at": now}})
    return {"recommendation": recommendation, "analyzed_at": now}

@api_router.post("/admin/kri/settings")
async def admin_kri_update(request: Request, admin: dict = Depends(require_admin)):
    data = await request.json()
    if not isinstance(data, dict) or type(data.get("pause_bulk")) is not bool:
        raise HTTPException(status_code=400, detail="Expected pause_bulk boolean")
    changes = {"pause_bulk": data["pause_bulk"], "updated_at": datetime.now(timezone.utc).isoformat()}
    if "quiet_hours_only" in data:
        if type(data["quiet_hours_only"]) is not bool:
            raise HTTPException(status_code=400, detail="Expected quiet_hours_only boolean")
        changes["quiet_hours_only"] = data["quiet_hours_only"]
    await db.kri_policy.update_one({"_id": "settings"}, {"$set": changes}, upsert=True)
    return await admin_kri_settings(StarletteResponse(), admin)

@api_router.post("/admin/processors/{role}/retry")
async def admin_retry_processor(role: str, response: StarletteResponse, admin: dict = Depends(require_admin)):
    _no_store_jobs(response)
    if role not in ("ai", "media"):
        raise HTTPException(status_code=404, detail="Unknown processor")
    await db.processor_diagnostics.update_one({"_id": role}, {"$set": {"failures": 0}})
    queued = await run_in_threadpool(_notify_processor, role)
    return {"ok": True, "queued": queued is True}


@api_router.post("/internal/processor/metrics-report")
async def internal_processor_metrics_report(request: Request):
    import os, hmac, math
    secret = os.environ.get("KV_BRIDGE_TOKEN", "")
    if not secret or not hmac.compare_digest(request.headers.get("authorization", ""), "Bearer " + secret):
        raise HTTPException(status_code=403, detail="Forbidden")
    if os.environ.get("KV_PROCESSOR_ROLE", "web") != "web":
        raise HTTPException(status_code=403, detail="Forbidden")
    data = await request.json()
    if not isinstance(data, dict) or data.get("role") not in ("ai", "media"):
        raise HTTPException(status_code=400, detail="Invalid processor role")
    sample = {"role": data["role"], "available": data.get("available") is True,
              "received_at": datetime.now(timezone.utc).isoformat()}
    for key in ("cpu_percent", "memory_rss_bytes", "system_memory_percent", "host_cpu_percent", "host_memory_percent", "logical_cpus", "memory_total_bytes"):
        value = data.get(key)
        if type(value) in (int, float) and math.isfinite(value) and value >= 0:
            sample[key] = value
    slots = data.get("slots")
    if isinstance(slots, list):
        sample["slots"] = [
            {key: slot[key][:128] for key in ("job_id", "kind", "started_at")
             if isinstance(slot.get(key), str)}
            for slot in slots[:_processor_capacity(data["role"])] if isinstance(slot, dict)
        ]
    elif isinstance(data.get("slot"), dict):
        sample["slot"] = {key: data["slot"][key][:128] for key in ("job_id", "kind", "started_at")
                          if isinstance(data["slot"].get(key), str)}
    stage = data.get("stage")
    if stage in ("starting_processor", "online", "processing", "waiting_for_resources", "busy", "idle", "failed"):
        diagnostic = {"role": data["role"], "stage": stage, "at": sample["received_at"]}
        if isinstance(data.get("reason"), str):
            diagnostic["reason"] = data["reason"][:160]
        if type(data.get("status")) is int:
            diagnostic["http_status"] = data["status"]
        if stage != "online":
            update = {"$set": diagnostic}
            if "reason" not in diagnostic:
                update.setdefault("$unset", {})["reason"] = ""
            if "http_status" not in diagnostic:
                update.setdefault("$unset", {})["http_status"] = ""
            if stage == "failed":
                diagnostic["last_failed_at"] = sample["received_at"]
                update["$inc"] = {"failures": 1}
            elif stage != "starting_processor":
                diagnostic["failures"] = 0
            await db.processor_diagnostics.update_one({"_id": data["role"]}, update, upsert=True)
    if sample["available"] or stage == "online":
        await db.processor_metrics.replace_one({"_id": data["role"]}, sample, upsert=True)
    return {"ok": True}


@api_router.get("/internal/processor/metrics")
async def internal_processor_metrics(request: Request):
    import os, hmac
    secret = os.environ.get("KV_BRIDGE_TOKEN", "")
    if not secret or not hmac.compare_digest(request.headers.get("authorization", ""), "Bearer " + secret):
        raise HTTPException(status_code=403, detail="Forbidden")
    role = os.environ.get("KV_PROCESSOR_ROLE", "web")
    if role not in ("ai", "media"):
        raise HTTPException(status_code=503, detail="Processor role unavailable")
    metrics = {"role": role, "sampled_at": datetime.now(timezone.utc).isoformat()}
    try:
        import psutil
        process = psutil.Process()
        metrics.update(cpu_percent=await run_in_threadpool(lambda: process.cpu_percent(interval=0.1)),
                       memory_rss_bytes=process.memory_info().rss,
                       system_memory_percent=psutil.virtual_memory().percent,
                       host_cpu_percent=await run_in_threadpool(lambda: psutil.cpu_percent(interval=0.1)),
                       host_memory_percent=psutil.virtual_memory().percent,
                       logical_cpus=psutil.cpu_count() or 1, memory_total_bytes=psutil.virtual_memory().total)
    except (ImportError, OSError):
        metrics["available"] = False
    else:
        metrics["available"] = True
    with _PROCESSOR_LOCK:
        metrics["slots"] = [slot.copy() for slot in _processor_slots.values()]
    return metrics


@api_router.get("/internal/processor/pending")
async def internal_processor_pending(request: Request):
    import os, hmac
    secret = os.environ.get("KV_BRIDGE_TOKEN", "")
    if not secret or not hmac.compare_digest(request.headers.get("authorization", ""), "Bearer " + secret):
        raise HTTPException(status_code=403, detail="Forbidden")
    if os.environ.get("KV_PROCESSOR_ROLE", "web") != "web":
        raise HTTPException(status_code=403, detail="Forbidden")
    await run_in_threadpool(_kri_pressure, sync_db())
    roles = []
    active_roles = []
    # Keep the scheduled recovery path available after an outage. Older
    # diagnostics lack a failure timestamp and are eligible immediately.
    cooldown_cutoff = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat()
    cooling_down = {row["_id"] async for row in db.processor_diagnostics.find(
        {"failures": {"$gte": 6}, "last_failed_at": {"$gt": cooldown_cutoff}}, {"_id": 1})}
    for role in ("ai", "media"):
        if await db.backfill_jobs.find_one(_processor_ready_filter(role), {"_id": 1}):
            roles.append(role)
        if await db.backfill_jobs.find_one({"execution_processor": role, "execution_claim": {"$exists": True},
                "updated_at": {"$gte": datetime.now(timezone.utc) - timedelta(minutes=10)}}, {"_id": 1}):
            active_roles.append(role)
    ksi_state = await db.ksi_progress.find_one({"_id": "state", "running": True})
    if ksi_state:
        if ksi_state.get("dispatch_state") == "ready" and not ksi_state.get("cancel") and "ai" not in roles:
            roles.append("ai")
        if ksi_state.get("dispatch_state") == "executing" and "ai" not in active_roles:
            active_roles.append("ai")
    return {"roles": [role for role in roles if role not in cooling_down], "active_roles": active_roles}


@api_router.post("/internal/processor/take")
async def internal_processor_take(request: Request):
    import os, hmac
    secret = os.environ.get("KV_BRIDGE_TOKEN", "")
    if not secret or not hmac.compare_digest(request.headers.get("authorization", ""), "Bearer " + secret):
        raise HTTPException(status_code=403, detail="Forbidden")
    role = os.environ.get("KV_PROCESSOR_ROLE", "web")
    if role not in ("ai", "media"):
        raise HTTPException(status_code=503, detail="Processor role unavailable")
    return {"ok": True, **(await run_in_threadpool(_processor_accept, role))}


_PROCESSOR_LOCK = threading.Lock()
_processor_slots = {}


def _processor_capacity(role):
    return 3 if role == "ai" else 1


def _processor_claim_slot(accepted, **job):
    with _PROCESSOR_LOCK:
        _processor_slots[accepted].update(job)


def _processor_accept(role):
    # This lock protects local slot bookkeeping. Mongo still owns each job claim.
    accepted = threading.Event()
    with _PROCESSOR_LOCK:
        if len(_processor_slots) >= _processor_capacity(role):
            return {"stage": "busy", "reason": "All processor execution slots are occupied."}
        _processor_slots[accepted] = {"started_at": datetime.now(timezone.utc).isoformat()}
    finished = threading.Event()
    outcome = {}
    def execute():
        try:
            outcome.update(_processor_take(role, accepted))
        except Exception:
            outcome["error"] = True
            logger.exception("Processor execution failed")
        finally:
            with _PROCESSOR_LOCK:
                del _processor_slots[accepted]
            finished.set()
        if accepted.is_set():
            try:
                import pymongo
                with pymongo.timeout(2):
                    pending = sync_db().backfill_jobs.find_one(_processor_ready_filter(role), {"_id": 1})
                if pending:
                    _notify_processor(role, after_completion=True)
            except Exception:
                logger.warning("Processor follow-up check failed for %s; scheduled dispatch will retry", role)
    try:
        threading.Thread(target=execute, daemon=True).start()
    except Exception:
        with _PROCESSOR_LOCK:
            del _processor_slots[accepted]
        raise
    import time
    deadline = time.monotonic() + 10
    while not accepted.is_set() and not finished.is_set() and time.monotonic() < deadline:
        accepted.wait(0.1)
    if not accepted.is_set() and not finished.is_set():
        raise HTTPException(status_code=503, detail="Processor acceptance pending")
    if accepted.is_set():
        with _PROCESSOR_LOCK:
            free_slots = _processor_capacity(role) - len(_processor_slots)
        return {"stage": "processing", "accepted": True, "free_slots": free_slots}
    if outcome.pop("error", False):
        raise HTTPException(status_code=503, detail="Processor could not read or claim durable work.")
    return {"accepted": False, **outcome}


_KRI_LOCK = threading.Lock()
_KRI_STATE = {"expires": 0, "limited": False, "db_ms": None, "reason": "not sampled", "signals": []}


def _kri_local_signals(previous, cpu, ram, db_ms):
    # Hysteresis belongs to the signal that tripped. A CPU spike or an
    # administrator pause must not lower the database admission threshold.
    signals = []
    for name, value, enter, exit_at in (
        ("cpu", cpu, 85, 70), ("memory", ram, 80, 70), ("database", db_ms, 500, 250),
    ):
        if value >= (exit_at if name in previous else enter):
            signals.append(name)
    return signals


def _kri_pressure(sync):
    import time
    import pymongo
    with _KRI_LOCK:
        now = time.monotonic()
        if now < _KRI_STATE["expires"]:
            return dict(_KRI_STATE)
        signals = _KRI_STATE["signals"]
        try:
            import os
            import psutil

            cpu = psutil.cpu_percent(interval=0.1)
            ram = psutil.virtual_memory().percent
            role = os.environ.get("KV_PROCESSOR_ROLE", "web")
            with pymongo.timeout(2):
                started = time.monotonic()
                sync.command("ping")
                db_ms = (time.monotonic() - started) * 1000
                if db_ms >= (250 if "database" in signals else 500):
                    # The first ping can include selection, TLS and pool setup.
                    # Confirm a slow result on a warm connection in the same budget.
                    started = time.monotonic()
                    sync.command("ping")
                    db_ms = (time.monotonic() - started) * 1000
                shared = sync.kri_policy.find_one({"_id": "web"}) if role != "web" else None
                override = sync.kri_policy.find_one({"_id": "settings"}) or {}
            signals = _kri_local_signals(signals, cpu, ram, db_ms)
            limited = bool(signals)
            readings = {"cpu": f"Host CPU {cpu:.0f}%", "memory": f"Host memory {ram:.0f}%",
                        "database": f"MongoDB ping {db_ms:.0f} ms"}
            reason = ", ".join(readings[name] for name in signals) if limited else "normal"
            if role == "web":
                with pymongo.timeout(2):
                    stamp = datetime.now(timezone.utc).isoformat()
                    sync.kri_policy.update_one({"_id": "web"}, {"$set": {"limited": limited, "sampled_at": stamp, "reason": reason}, "$push": {"history": {"$each": [{"at": stamp, "cpu": cpu, "ram": ram, "db_ms": db_ms, "limited": limited}], "$slice": -288}}}, upsert=True)
            elif shared and shared.get("limited") and shared.get("sampled_at", "") >= (datetime.now(timezone.utc)-timedelta(seconds=330)).isoformat():
                limited = True
                reason = "Main backend pressure"
                if shared.get("reason"):
                    reason += ": " + shared["reason"]
            if override.get("pause_bulk") is True:
                limited, reason = True, "administrator pause of new bulk jobs"
        except pymongo.errors.PyMongoError as exc:
            limited, db_ms, reason = True, None, f"MongoDB pressure probe unavailable ({type(exc).__name__})"
        except Exception:
            limited, db_ms, reason = True, None, "Processor resource telemetry unavailable"
        _KRI_STATE.update(expires=time.monotonic()+15, limited=limited, db_ms=db_ms, reason=reason, signals=signals)
        return dict(_KRI_STATE)

def _processor_ready_filter(role):
    return {"dispatch_state": "ready", "target_processor": role,
            "execution_claim": {"$exists": False}, "cancel": {"$ne": True},
            "$or": [{"status": "running"}, {"status": "retrying",
                     "retry_due_at": {"$lte": datetime.now(timezone.utc)}}]}


def _processor_take(role, accepted=None):
    """Consume a persisted dispatch record; execution claims remain authoritative."""
    sync = sync_db()
    pressure = _kri_pressure(sync)
    if pressure["limited"]:
        return {"stage": "waiting_for_resources", "reason": pressure["reason"]}
    import pymongo
    with pymongo.timeout(2):
        settings = sync.kri_policy.find_one({"_id": "settings"}) or {}
        if settings.get("quiet_hours_only") is True:
            history = (sync.kri_policy.find_one({"_id": "web"}, {"history": 1}) or {}).get("history", [])
            hours = {}
            for sample in history:
                try:
                    stamp = datetime.fromisoformat(sample["at"])
                    if stamp >= datetime.now(timezone.utc)-timedelta(days=7):
                        hours.setdefault(stamp.hour, []).append(sample)
                except (ValueError, TypeError, KeyError):
                    continue
            eligible = sorted((h for h, xs in hours.items() if len(xs)>=6), key=lambda h: (sum(bool(x.get("limited")) for x in hours[h])/len(hours[h]), -len(hours[h])))
            if len(eligible)>=3 and datetime.now(timezone.utc).hour not in eligible[:3]:
                return {"stage": "waiting_for_resources", "reason": "Outside configured KRI quiet hours"}
    if role == "ai" and _ksi_take_dispatched(sync, accepted):
        return {"stage": "processing"}
    with pymongo.timeout(5):
        ready = _processor_ready_filter(role)
        automated = {"kind": "upload-media"} if role == "media" else {
            "kind": "media-analysis", "job_id": {"$regex": "^analysis:"}}
        oldest_first = [("created_at", 1)]
        job = sync.backfill_jobs.find_one({**ready, "$nor": [automated]}, sort=oldest_first)
        if job is None:
            job = sync.backfill_jobs.find_one(ready, sort=oldest_first)
        if not job:
            return {"stage": "idle"}
        worker = _job_worker(job.get("worker"))
        if not worker or job_reliability.processor_role(job.get("kind")) != role:
            return {"stage": "failed", "reason": "Queued job worker or processor mapping is invalid."}
        items, carry = [], []
        if job.get("prepare_media") is None:
            items = [r["item"] for r in sync.backfill_job_items.find({"job_id": job["job_id"], "status": "pending"})]
            carry = [{**r["item"], "_attempts": r.get("attempts", 0)} for r in sync.backfill_job_items.find(
                {"job_id": job["job_id"], "status": "failed", "dead": {"$ne": True}, "permanent": {"$ne": True}})]
    if not items and not carry and job.get("prepare_media") is None:
        return {"stage": "failed", "reason": "Queued job has no pending durable items. Inspect its job records."}
    params = job.get("params") or {}
    _run_backfill(job["job_id"], items, worker, params.get("workers", 1),
                  params.get("pace", 0), params.get("auto_retry", False), True, carry, role, accepted)
    return {"stage": "idle"}


def _job_worker(name):
    fn = globals().get(name or "")
    return fn if callable(fn) and str(name).endswith("_worker") else None


def _job_start(job_id, items, job, carry=None, resume=False):
    worker = _job_worker(job.get("worker"))
    params = job.get("params") or {}
    threading.Thread(target=_run_backfill, args=(job_id, items, worker, params.get("workers", 1), params.get("pace", 0.0),
                                                 params.get("auto_retry", False), resume, carry), daemon=True).start()


@api_router.post("/admin/jobs/{job_id}/recover-claim")
async def admin_recover_processor_claim(job_id: str, request: Request, admin: dict = Depends(require_admin)):
    """Manual recovery only after an administrator verifies executor termination."""
    data = await request.json()
    if data.get("executor_stopped") is not True:
        raise HTTPException(status_code=400, detail="Verify the previous executor has terminated first.")
    sync = sync_db()
    job = await run_in_threadpool(sync.backfill_jobs.find_one, {"job_id": job_id})
    if not job or not job.get("execution_claim"):
        raise HTTPException(status_code=409, detail="No outstanding execution claim.")
    if not job.get("resumable"):
        raise HTTPException(status_code=409, detail="Job has no durable resume records.")
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=15)
    result = await run_in_threadpool(sync.backfill_jobs.update_one,
        {"job_id": job_id, "execution_claim": job["execution_claim"],
         "updated_at": {"$lt": cutoff}},
        {"$set": {"status": "stopped", "interrupted": True, "interrupted_at": now,
                  "updated_at": now, "paused_reason": "executor_recovery", "retry_pending": 0},
         "$unset": {"execution_claim": "", "execution_started_at": "", "dispatch_state": ""}})
    if not result.modified_count:
        raise HTTPException(status_code=409, detail="Claim changed or heartbeat is too recent.")
    uncertain = await run_in_threadpool(sync.backfill_job_items.update_many,
        {"job_id": job_id, "status": "submitted"},
        {"$set": {"status": "failed", "permanent": True, "dead": True,
                  "reason": "Prior paid attempt has an unknown outcome; held to avoid a duplicate charge."}})
    return {"ok": True, "status": "stopped", "resume_available": True, "held_items": uncertain.modified_count}


def _job_resume(job_id, extra_cost=0.0, auto=False):
    """Continue an interrupted or paused job with its unfinished items. Returns (http status, detail or count)."""
    sync = sync_db()
    job = sync.backfill_jobs.find_one({"job_id": job_id})
    if not job:
        return 404, "Job not found"
    _jobs_mark_stale(sync)
    job = sync.backfill_jobs.find_one({"job_id": job_id})
    if job.get("execution_claim"):
        return 409, "Execution claim remains active. Verify the previous executor has stopped before recovery."
    if job.get("status") != "stopped":
        return 409, "This job is not stopped."
    with _JOB_LIVE_LOCK:
        if job_id in _JOB_LIVE:
            return 409, "This job is still winding down."
    if not job.get("resumable") or not _job_worker(job.get("worker")):
        return 409, "This job cannot be resumed. Start it again from its own button; finished items are skipped."
    if job.get("prepare_media") is not None:
        changed = sync.backfill_jobs.update_one({"job_id": job_id, "status": "stopped",
            "execution_claim": {"$exists": False}, "prepare_media": {"$exists": True}}, {
            "$set": {"status": "running", "dispatch_state": "ready", "target_processor": job["target_processor"],
                     "updated_at": datetime.now(timezone.utc)},
            "$unset": {"cancel": "", "interrupted": "", "paused_reason": ""}})
        if not changed.modified_count:
            return 409, "Job state changed; refresh before resuming."
        _notify_processor(job["target_processor"])
        return 200, None
    pending = [r["item"] for r in sync.backfill_job_items.find({"job_id": job_id, "status": "pending"})]
    carry = []
    for r in sync.backfill_job_items.find({"job_id": job_id, "status": "failed", "dead": {"$ne": True}, "permanent": {"$ne": True}}):
        carry.append({**r["item"], "_attempts": r.get("attempts", 0)})
    if not pending and not carry:
        return 409, "Nothing is left to do in this job."
    clash = sync.backfill_jobs.find_one({"kind": job.get("kind"), "status": {"$in": ["running", "retrying"]}, "job_id": {"$ne": job_id}}, {"job_id": 1})
    if clash:
        return 409, "Another job of this kind is running."
    conf = _job_settings(sync)
    unset = {"cancel": "", "paused_reason": "", "interrupted": "", "retry_due_at": "", "next_retry_at": ""}
    fields = {"status": "running", "resumed_at": datetime.now(timezone.utc), "updated_at": datetime.now(timezone.utc)}
    if job.get("paused_reason") == "cost_cap":
        cap = job.get("cost_cap_override", conf["cost_cap_usd"])
        est = float(job.get("est_cost_usd") or 0)
        if job_reliability.cap_reached(est, cap):
            if extra_cost <= 0:
                return 409, "Cost cap reached (about $%.2f of $%.2f). Resume with more allowance." % (est, cap)
            fields["cost_cap_override"] = round(est + extra_cost, 2)
    import os
    role = job_reliability.processor_role(job.get("kind"))
    distributed = role != "web" and os.environ.get("KV_DISTRIBUTED_JOBS") == "1"
    if distributed:
        fields.update(dispatch_state="ready", target_processor=role)
    claimed_resume = sync.backfill_jobs.update_one({"job_id": job_id, "status": "stopped", "execution_claim": {"$exists": False}}, {"$set": fields, "$unset": unset})
    if not claimed_resume.modified_count:
        return 409, "Job state changed; refresh before resuming."
    if distributed:
        _notify_processor(role)
    else:
        _job_start(job_id, pending, job, carry=carry, resume=True)
    return 200, len(pending) + len(carry)


def _jobs_ensure_indexes():
    sync = sync_db()
    sync.backfill_job_items.create_index([("job_id", 1), ("status", 1)])
    sync.backfill_job_items.create_index("created_at", expireAfterSeconds=30 * 86400)
    # Opt-in additive indexes for observed processor and admin query shapes.
    import os
    if os.environ.get("KV_JOB_QUERY_INDEXES", "0") != "1":
        return
    candidates = (
        ([("dispatch_state", 1), ("target_processor", 1), ("status", 1)], "kv_jobs_dispatch_role_status"),
        ([("status", 1), ("execution_processor", 1)], "kv_jobs_status_executor"),
        ([("status", 1), ("updated_at", 1)], "kv_jobs_status_heartbeat"),
        ([("created_at", -1)], "kv_jobs_created"),
        ([("job_id", 1)], "kv_jobs_id_lookup"),
    )
    try:
        existing = list(sync.backfill_jobs.index_information().values())
    except Exception as e:
        logger.warning("Job index inventory unavailable: %s", type(e).__name__)
        return
    for keys, name in candidates:
        if any(list(info.get("key", []))[:len(keys)] == keys and not info.get("partialFilterExpression") and not info.get("sparse") and not info.get("hidden") for info in existing):
            continue
        try:
            sync.backfill_jobs.create_index(keys, name=name, background=True)
        except Exception as e:
            logger.warning("Job index %s skipped: %s", name, type(e).__name__)


def _jobs_auto_resume():
    """Free jobs that a deploy interrupted start again by themselves. Jobs that spend AI credits wait for the admin."""
    time.sleep(60)
    sync = sync_db()
    since = datetime.now(timezone.utc) - timedelta(hours=6)
    for job in sync.backfill_jobs.find({"status": "stopped", "interrupted": True, "resumable": True, "auto_resumed": {"$ne": True},
                                        "cancel": {"$ne": True}, "kind": {"$in": list(job_reliability.AUTO_RESUME_KINDS)},
                                        "interrupted_at": {"$gt": since}}, {"job_id": 1}):
        claimed = sync.backfill_jobs.update_one({"job_id": job["job_id"], "auto_resumed": {"$ne": True}}, {"$set": {"auto_resumed": True}})
        if claimed.modified_count:
            code, detail = _job_resume(job["job_id"], auto=True)
            logger.info(f"auto-resume {job['job_id']}: {code} {detail}")


def _jobs_startup():
    import os
    if os.environ.get("KV_PROCESSOR_ROLE", "web") != "web":
        return
    try:
        _jobs_ensure_indexes()
        sync = sync_db()
        # Nothing of this process is running yet, so any job with no heartbeat for 45 s belonged to a worker that is gone.
        now = datetime.now(timezone.utc)
        sync.backfill_jobs.update_many(
            {"dispatch_state": {"$ne": "ready"}, "execution_claim": {"$exists": False}, "status": {"$in": ["running", "retrying"]},
             "kind": {"$nin": list(job_reliability.SLOW_KIND_STALE_SECONDS) + list(job_reliability.SELF_MANAGED_KINDS)},
             "updated_at": {"$lt": now - timedelta(seconds=job_reliability.CANCEL_STALE_SECONDS)}},
            {"$set": {"status": "stopped", "interrupted": True, "interrupted_at": now, "retry_pending": 0, "updated_at": now}})
        threading.Thread(target=_jobs_auto_resume, daemon=True).start()
    except Exception as e:
        logger.warning(f"job startup sweep skipped: {e}")


# Starlette 1.x removed add_event_handler; run the sweep in a thread so startup and health never wait on MongoDB.
app.on_event("startup")(lambda: threading.Thread(target=_jobs_startup, daemon=True).start())


def _no_store_jobs(response):
    response.headers["Cache-Control"] = "private, no-store"


@api_router.post("/admin/jobs/stop-queued-uploads")
async def admin_stop_queued_uploads(admin: dict = Depends(require_admin)):
    now = datetime.now(timezone.utc)
    result = await db.backfill_jobs.update_many({
        "kind": "upload-media", "dispatch_state": "ready", "status": "running",
        "execution_claim": {"$exists": False}, "created_at": {"$lte": now},
    }, {"$set": {"cancel": True, "status": "stopped", "updated_at": now},
        "$unset": {"dispatch_state": ""}})
    return {"ok": True, "stopped": result.modified_count}


@api_router.post("/admin/jobs/stop-other-jobs")
async def admin_stop_other_jobs(admin: dict = Depends(require_admin)):
    archive_ids = ["covers:" + job["job_id"] async for job in db.backfill_jobs.find(
        {"kind": "archive-processing"}, {"_id": 0, "job_id": 1})]
    now = datetime.now(timezone.utc)
    other = {"kind": {"$nin": ["archive-processing", "archive-covers"]},
             "job_id": {"$nin": archive_ids}, "created_at": {"$lte": now},
             "status": {"$in": ["running", "retrying", "paused"]}}
    requested = await db.backfill_jobs.update_many({**other, "cancel": {"$ne": True}},
        {"$set": {"cancel": True}})
    stopped = await db.backfill_jobs.update_many({**other, "cancel": True,
        "execution_claim": {"$exists": False}, "dispatch_state": "ready"}, {"$set": {
            "status": "stopped", "retry_pending": 0, "updated_at": now},
        "$unset": {"dispatch_state": "", "retry_due_at": "", "next_retry_at": ""}})
    await ksi_cancel(admin)
    return {"ok": True, "requested": requested.modified_count, "stopped": stopped.modified_count}


@api_router.get("/admin/jobs")
async def admin_jobs(response: StarletteResponse, admin: dict = Depends(require_admin)):
    """Recent background jobs with status, failures, estimated cost and what can be done next."""
    _no_store_jobs(response)
    await run_in_threadpool(_jobs_mark_stale)
    rows = await db.backfill_jobs.find({}, {"_id": 0, "skipped": 0}).sort("created_at", -1).limit(25).to_list(25)
    out = []
    day_cost = 0.0
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    for j in rows:
        state = job_reliability.label(j)
        pending = 0
        if j.get("status") == "stopped" and j.get("resumable"):
            pending = await db.backfill_job_items.count_documents({"job_id": j["job_id"], "$or": [
                {"status": "pending"}, {"status": "failed", "dead": {"$ne": True}, "permanent": {"$ne": True}}]})
        dead = await db.backfill_job_items.count_documents({"job_id": j["job_id"], "status": "failed"}) if j.get("failed") or j.get("resumable") and j.get("status") == "stopped" else 0
        created = j.get("created_at")
        if isinstance(created, datetime) and created.replace(tzinfo=created.tzinfo or timezone.utc) > since:
            day_cost += float(j.get("est_cost_usd") or 0)
        out.append({"job_id": j["job_id"], "kind": j.get("kind"), "target_processor": job_reliability.processor_role(j.get("kind")), "execution_processor": j.get("execution_processor"), "execution_claimed": bool(j.get("execution_claim")), "state": state, "status": j.get("status"),
                    "total": j.get("total", 0), "processed": j.get("processed", 0), "failed": j.get("failed", 0),
                    "failed_items": dead, "recovered": j.get("recovered", 0), "pending": pending,
                    "needs_selection": j.get("prepare_media") is not None,
                    "est_cost_usd": round(float(j.get("est_cost_usd") or 0), 4), "retry_round": j.get("retry_round"),
                    "resumable": bool(j.get("resumable")) and bool(_job_worker(j.get("worker"))),
                    "created_at": created.isoformat() if isinstance(created, datetime) else created,
                    "updated_at": j["updated_at"].isoformat() if isinstance(j.get("updated_at"), datetime) else j.get("updated_at"),
                    "retry_of": j.get("retry_of")})
    return {"ok": True, "jobs": out, "settings": _job_settings(), "cost_last_24h_usd": round(day_cost, 4)}


class JobSettingsReq(BaseModel):
    max_attempts: Optional[int] = None
    max_concurrent_items: Optional[int] = None
    cost_cap_usd: Optional[float] = None


@api_router.post("/admin/jobs/settings")
async def admin_jobs_settings(req: JobSettingsReq, admin: dict = Depends(require_admin)):
    update = {k: v for k, v in req.dict().items() if v is not None}
    merged = job_reliability.clean_settings({**_job_settings(), **update})
    await db.job_settings.update_one({"_id": "jobs"}, {"$set": merged}, upsert=True)
    _JOB_CONF["value"] = None
    return {"ok": True, "settings": merged}


@api_router.get("/admin/jobs/{job_id}/failures")
async def admin_job_failures(job_id: str, response: StarletteResponse, admin: dict = Depends(require_admin)):
    """The failed (dead-letter) items of one job."""
    _no_store_jobs(response)
    rows = await db.backfill_job_items.find({"job_id": job_id, "status": "failed"}, {"_id": 0, "item": 1, "reason": 1, "attempts": 1, "permanent": 1, "dead": 1}) \
        .limit(500).to_list(500)
    return {"ok": True, "items": [{"id": r["item"].get("id"), "title": r["item"].get("title") or "Untitled",
                                   "media_type": r["item"].get("media_type", "image"), "reason": r.get("reason"),
                                   "attempts": r.get("attempts", 0), "permanent": bool(r.get("permanent")),
                                   "gave_up": bool(r.get("dead"))} for r in rows]}


class JobRetryReq(BaseModel):
    include_permanent: bool = False


@api_router.post("/admin/jobs/{job_id}/retry-failed")
async def admin_job_retry_failed(job_id: str, req: JobRetryReq, admin: dict = Depends(require_admin)):
    """Run the failed items of a finished job again as a new job. Items that already succeeded are never repeated."""
    job = await db.backfill_jobs.find_one({"job_id": job_id})
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.get("status") in ("running", "retrying"):
        raise HTTPException(status_code=409, detail="This job is still running.")
    if not job.get("resumable") or not _job_worker(job.get("worker")):
        raise HTTPException(status_code=409, detail="This job did not keep its item list, so its failures cannot be retried here.")
    query = {"job_id": job_id, "status": "failed"}
    if not req.include_permanent:
        query["permanent"] = {"$ne": True}
    items = [r["item"] async for r in db.backfill_job_items.find(query)]
    if not items:
        return {"ok": True, "queued": 0}
    if await db.backfill_jobs.find_one({"kind": job.get("kind"), "status": {"$in": ["running", "retrying"]}}, {"job_id": 1}):
        raise HTTPException(status_code=409, detail="Another job of this kind is running.")
    new_id = await run_in_threadpool(_create_backfill_job, job.get("kind"), len(items), "sequential")
    await db.backfill_jobs.update_one({"job_id": new_id}, {"$set": {"retry_of": job_id}})
    _job_start(new_id, items, job)
    return {"ok": True, "queued": len(items), "job_id": new_id}


class JobResumeReq(BaseModel):
    extra_cost_usd: float = 0.0


@api_router.post("/admin/jobs/{job_id}/resume")
async def admin_job_resume(job_id: str, req: JobResumeReq, admin: dict = Depends(require_admin)):
    """Continue an interrupted (restart) or cost-paused job with only its unfinished items."""
    code, detail = await run_in_threadpool(_job_resume, job_id, max(0.0, min(req.extra_cost_usd, 1000.0)))
    if code != 200:
        raise HTTPException(status_code=code, detail=detail)
    return {"ok": True, "queued": detail, "job_id": job_id}


'''

START_RUN = "def _run_backfill(job_id: str, payload: list, worker, max_workers: int = 3, pace_seconds: float = 0.0, auto_retry: bool = False):\n"
END_RUN = "def _thumb_worker(m):\n"
START_EP = '@api_router.post("/admin/backfill-stop/{job_id}")\n'
END_EP = '@api_router.get("/admin/data-config-missing")\n'


def _once(source, old, new, label):
    if source.count(old) != 1:
        raise RuntimeError(f"Job reliability patch target changed: {label} ({source.count(old)} matches)")
    return source.replace(old, new, 1)


def _replace_between(source, start, end, new, label):
    _once(source, start, start, label + " start")
    _once(source, end, end, label + " end")
    a = source.index(start)
    b = source.index(end, a)
    return source[:a] + new + source[b:]


def patch_ksi_dispatch(server):
    import ast
    tree = ast.parse(server)
    names = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for name in ("_ksi_reindex_job", "ksi_reindex", "ksi_cancel"):
        if name not in names:
            raise RuntimeError("Missing KSI dispatch target: " + name)
    lines = server.splitlines(keepends=True)
    replacements = {
        "ksi_reindex": '''async def ksi_reindex(background_tasks: BackgroundTasks, staff: dict = Depends(require_staff),
                      limit: int = 200, only_unindexed: bool = True, all: bool = False):
    import uuid
    from pymongo.errors import DuplicateKeyError
    eff_limit = 10_000_000 if all else max(1, min(limit, 5000))
    now = datetime.now(timezone.utc).isoformat()
    try:
        result = await db.ksi_progress.update_one(
            {"_id": "state", "running": {"$ne": True}, "execution_claim": {"$exists": False}},
            {"$set": {"running": True, "cancel": False, "dispatch_state": "ready",
                      "target_processor": "ai", "run_id": uuid.uuid4().hex,
                      "limit": eff_limit, "only_unindexed": only_unindexed,
                      "processed": 0, "indexed": 0, "review": 0, "failed": 0,
                      "target": eff_limit, "started_at": now, "updated_at": now}},
            upsert=True)
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="An index run is already in progress")
    await run_in_threadpool(_notify_processor, "ai")
    return {"ok": True, "queued": "all" if all else eff_limit}
''',
        "ksi_cancel": '''async def ksi_cancel(staff: dict = Depends(require_staff)):
    result = await db.ksi_progress.update_one(
        {"_id": "state", "dispatch_state": "ready", "execution_claim": {"$exists": False}},
        {"$set": {"running": False, "cancel": False, "dispatch_state": "stopped"}})
    if result.modified_count:
        return {"ok": True, "cleared": True}
    await db.ksi_progress.update_one({"_id": "state", "running": True}, {"$set": {"cancel": True}})
    return {"ok": True, "cleared": False}
''',
    }
    for name in sorted(replacements, key=lambda name: names[name].lineno, reverse=True):
        node = names[name]
        lines[node.lineno-1:node.end_lineno] = [replacements[name]]
    server = "".join(lines)
    server = _once(server, "def _ksi_reindex_job(limit: int, only_unindexed: bool):",
        "def _ksi_reindex_job(limit: int, only_unindexed: bool):\n    import os\n    if os.environ.get('KV_PROCESSOR_ROLE') != 'ai':\n        raise RuntimeError('KSI indexing requires AI processor')", "KSI role guard")
    tree = ast.parse(server)
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_ksi_reindex_job")
    loops = [n for n in ast.walk(node) if isinstance(n, ast.For) and isinstance(n.iter, ast.Name) and n.iter.id == "cursor"]
    if len(loops) != 1:
        raise RuntimeError("KRI: expected one KSI cursor loop")
    lines = server.splitlines(keepends=True)
    loop = loops[0]
    lines.insert(loop.body[0].lineno-1, " " * loop.body[0].col_offset + "_kri_ksi_pace(sync)\n")
    server = "".join(lines)
    server = _once(server, '                r = ksi.index_media(sync, m, _ksi_first_frame(m))',
        '                _JOB_SLOTS.acquire(lambda: 1 if _kri_pressure(sync)["limited"] else _job_settings(sync)["max_concurrent_items"])\n'
        '                try:\n'
        '                    if sync.ksi_progress.find_one({"_id": "state", "cancel": True}, {"_id": 1}):\n'
        '                        break\n'
        '                    r = ksi.index_media(sync, m, _ksi_first_frame(m))\n'
        '                finally:\n'
        '                    _JOB_SLOTS.release()', "KSI shared item limit")
    return server + "\n" + KSI_DISPATCH


KSI_DISPATCH = r'''
from contextlib import contextmanager as _kri_contextmanager
_KRI_FFMPEG_CONDITION = threading.Condition()
_KRI_FFMPEG_ACTIVE = 0

@_kri_contextmanager
def _kri_ffmpeg_slot():
    global _KRI_FFMPEG_ACTIVE
    import psutil
    with _KRI_FFMPEG_CONDITION:
        while True:
            limit = 1 if psutil.cpu_percent(interval=None) >= 85 or psutil.virtual_memory().percent >= 80 else 2
            if _KRI_FFMPEG_ACTIVE < limit:
                _KRI_FFMPEG_ACTIVE += 1
                break
            _KRI_FFMPEG_CONDITION.wait(timeout=1)
    try:
        yield
    finally:
        with _KRI_FFMPEG_CONDITION:
            _KRI_FFMPEG_ACTIVE -= 1
            _KRI_FFMPEG_CONDITION.notify_all()

def _kri_ksi_pace(sync):
    import time
    if _kri_pressure(sync)["limited"]:
        time.sleep(2)

def _notify_processor(role, after_completion=False):
    import os, requests
    executor = os.environ.get('KV_PROCESSOR_ROLE', 'web')
    if role not in ('ai', 'media') or executor not in ('web', 'ai', 'media') or (executor == role and not after_completion):
        return
    status = None
    try:
        url = os.environ['KV_BRIDGE_URL'].rstrip('/') + '/__internal/processor-notify'
        response = requests.post(url, json={'role': role}, headers={'Authorization': 'Bearer ' + os.environ['KV_BRIDGE_TOKEN']}, timeout=(2, 3), allow_redirects=False)
        status = response.status_code
        if status == 204:
            return True
        raise RuntimeError("Unexpected queue producer response")
    except Exception:
        logger.warning('Processor queue notification failed for %s (HTTP %s); durable sweep will retry', role, status)
        try:
            import pymongo
            with pymongo.timeout(2):
                sync_db().processor_diagnostics.update_one({"_id": role}, {"$set": {
                    "role": role, "stage": "failed", "reason": "Queue notification failed; awaiting scheduled dispatch.",
                    "http_status": status, "at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
        except Exception:
            logger.warning('Could not persist queue notification diagnostic for %s', role)

def _ksi_take_dispatched(sync, accepted=None):
    import uuid
    from pymongo import ReturnDocument
    claim = uuid.uuid4().hex
    state = sync.ksi_progress.find_one_and_update(
        {"_id": "state", "running": True, "dispatch_state": "ready",
         "cancel": {"$ne": True}, "execution_claim": {"$exists": False}},
        {"$set": {"dispatch_state": "executing", "execution_claim": claim,
                  "execution_processor": "ai"}},
        return_document=ReturnDocument.AFTER)
    if not state:
        return False
    if accepted is not None:
        _processor_claim_slot(accepted, kind="ksi-reindex")
        accepted.set()
    outcome = "failed"
    try:
        _ksi_reindex_job(state["limit"], state["only_unindexed"])
        outcome = "finished"
    finally:
        sync.ksi_progress.update_one({"_id": "state", "execution_claim": claim},
            {"$set": {"running": False, "dispatch_state": outcome},
             "$unset": {"execution_claim": ""}})
    return True
'''


def patch_server(server):
    server = _replace_between(server, START_RUN, END_RUN, RUNNER.lstrip("\n"), "runner")
    server = _replace_between(server, START_EP, END_EP, ENDPOINTS, "endpoints")
    server = patch_ksi_dispatch(server)
    server = _replace_between(server, "def _frame_at(", "def _frame_score(", '''def _video_frame_source(storage_path, prefer_remote=False):
    from urllib.parse import urlsplit

    bucket = os.environ["R2_BUCKET_NAME"]
    client = init_storage()
    key = _norm_key(storage_path)
    if not prefer_remote:
        info = client.head_object(Bucket=bucket, Key=key)
        if info["ContentLength"] <= _cache_budget():
            return str(ensure_cached(storage_path))
    # An oversized file cannot survive the cache eviction that follows a download.
    # Let FFmpeg seek directly on R2 with a short-lived, server-only credential.
    signed = client.generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=300)
    origin = urlsplit(os.environ["R2_ENDPOINT_URL"]).hostname
    target = urlsplit(signed)
    if not origin or target.scheme != "https" or target.hostname not in (origin, bucket + "." + origin) or target.username is not None:
        raise ValueError("Invalid storage endpoint for a video frame")
    return signed


def _frame_at(path: str, ts: float, *, binary=None) -> Optional[Image.Image]:
    # Keep the single decoded frame in a pipe. A shared cache filename would
    # let simultaneous thumbnail and AI requests overwrite each other's frame.
    remote = path.startswith("https://")
    input_args = (
        ["-protocol_whitelist", "https,tls,tcp,httpproxy", "-tls_verify", "1",
         "-ca_file", "/etc/ssl/certs/ca-certificates.crt", "-rw_timeout", "5000000",
         "-seekable", "1", "-probesize", "1048576", "-analyzeduration", "2000000",
         "-format_whitelist", "mov,matroska,webm,avi,mpegts,flv,asf,mpeg,ogg"]
        if remote else ["-protocol_whitelist", "file,pipe"]
    )
    try:
        result = _run_ffmpeg(
            [binary or ("ffmpeg" if remote else _ffmpeg_bin()), "-nostdin", "-v", "error",
             "-threads", "1", "-filter_threads", "1", *input_args,
             "-ss", f"{ts:.2f}", "-i", path, "-map", "0:V:0", "-frames:v", "1",
             "-vf", f"scale={THUMB_MAX}:-2", "-q:v", "4", "-threads", "1",
             "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=25,
        )
        if result.returncode == 0 and result.stdout:
            with Image.open(io.BytesIO(result.stdout)) as frame:
                return frame.convert("RGB")
        logger.info("Video frame decode yielded no frame at %.2fs (exit %d)", ts, result.returncode)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        logger.warning("Video frame decoder failed at %.2fs (%s)", ts, type(exc).__name__)
    return None

''', "isolated video still decoder")
    start = server.index("def _video_frames(")
    end = server.index("def _pil_for_media(", start)
    frames = server[start:end]
    frames = _once(frames,
        '    local = str(ensure_cached(storage_path))\n    dur = _video_duration(local)\n',
        '    local = _video_frame_source(storage_path)\n'
        '    remote = local.startswith("https://")\n'
        '    dur = None if remote else _video_duration(local)\n'
        '    if remote and n not in (None, "auto"):\n'
        '        seeks = (15, 20, 30, 0)[:max(1, n)]\n'
        '        frames = [frame for ts in seeks if (frame := _frame_at(local, ts)) is not None]\n'
        '        if not frames and 0 not in seeks:\n'
        '            first = _frame_at(local, 0.0)\n'
        '            return [first] if first is not None else []\n'
        '        return frames\n', "large-video source")
    server = server[:start] + frames + server[end:]
    server = _once(server, "def _video_frames(storage_path: str, ext: str, n=4) -> list:", """
_AI_FRAME_LOCK = threading.Lock()
_ai_frame_inflight = {}


def _shared_ai_video_frames(storage_path, ext):
    from concurrent.futures import Future

    key = (storage_path, ext)
    with _AI_FRAME_LOCK:
        extraction = _ai_frame_inflight.get(key)
        leader = extraction is None
        if leader:
            extraction = Future()
            _ai_frame_inflight[key] = extraction

    if leader:
        try:
            extraction.set_result(_video_frames(storage_path, ext, n=None))
        except BaseException as error:
            extraction.set_exception(error)
            raise
        finally:
            with _AI_FRAME_LOCK:
                del _ai_frame_inflight[key]

    # Callers own their images. No media frames persist past the overlapping calls.
    return [frame.copy() for frame in extraction.result()]


def _video_frames(storage_path: str, ext: str, n=4) -> list:""", "shared AI frame extraction")
    server = _once(server, "            frames = _video_frames(storage_path, ext, n=None)",
                   "            frames = _shared_ai_video_frames(storage_path, ext)",
                   "share metadata video frames")
    start = server.index("def pick_video_poster_bytes(")
    end = server.index("def _smart_frame_count(", start)
    poster = server[start:end]
    poster = _once(poster, '        local = str(ensure_cached(storage_path))\n',
        '        local = _video_frame_source(storage_path)\n', "large-video poster source")
    poster = _once(poster, '    dur = _video_duration(local)\n    if not dur or dur < 2:\n',
        '    remote = local.startswith("https://")\n'
        '    dur = None if remote else _video_duration(local)\n'
        '    if remote:\n'
        '        frames = [frame for ts in (15, 20, 30) if (frame := _frame_at(local, ts)) is not None]\n'
        '        best = max(frames, key=_frame_score) if frames else _frame_at(local, 0.0)\n'
        '    elif not dur or dur < 2:\n', "large-video poster seeks")
    poster = _once(poster, '    if best is None:\n        return None\n',
        '    if best is None and not remote:\n        best = _frame_at(local, 0.0)\n'
        '    if best is None:\n        return None\n', "local poster fallback")
    server = server[:start] + poster + server[end:]
    server = _once(server,
        '        local = ensure_cached(storage_path)\n        with open(local, "rb") as f:\n'
        '            raw = f.read()\n        if media_type == "image":\n            src = raw\n'
        '        else:\n            src = pick_video_poster_bytes(storage_path, ext) or make_video_poster(raw, ext)\n',
        '        if media_type == "image":\n            src = ensure_cached(storage_path).read_bytes()\n'
        '        else:\n            src = pick_video_poster_bytes(storage_path, ext)\n',
        "thumbnail avoids full-video cache")
    server = _once(server,
        '    if n in (None, "auto"):\n        n = _smart_frame_count(dur)\n',
        '    if n in (None, "auto"):\n'
        '        seeks = [ts for ts in (30, 45, 60) if not dur or ts < dur]\n'
        '        if not seeks:\n            seeks = [dur / 2]\n'
        '        frames = [frame for ts in seeks if (frame := _frame_at(local, ts)) is not None]\n'
        '        if frames:\n            return frames\n'
        '        first = _frame_at(local, 0.0)\n'
        '        if first is None and not remote and _ffmpeg_bin() != "ffmpeg":\n'
        '            first = _frame_at(local, 0.0, binary="ffmpeg")\n'
        '        return [first] if first is not None else []\n',
        "AI video seeks at 30, 45 and 60 seconds")
    server = _once(server,
        '    if not dur or dur < 2:\n        f = _frame_at(local, 1.0)\n        return [f] if f else []',
        '    if not dur or dur < 2:\n        f = _frame_at(local, min(1.0, dur / 2) if dur else 0.0)\n'
        '        if f is None and dur:\n            f = _frame_at(local, 0.0)\n'
        '        return [f] if f else []', "short video frame extraction")
    server = _once(server, '    return [f for f in frames if f is not None]\n',
        '    usable = [f for f in frames if f is not None]\n'
        '    if not usable:\n        first = _frame_at(local, 0.0)\n        return [first] if first is not None else []\n'
        '    return usable\n', "video first-frame fallback")
    server = _once(server, 'def _pil_for_media(storage_path: str, media_type: str, ext: str):\n',
        '''def _ai_image_frame(local):
    from PIL import UnidentifiedImageError
    try:
        with Image.open(local) as image:
            return image.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError):
        # A local decoder may support a container Pillow cannot open. Restrict
        # demuxers and protocols so unrecognized data cannot resolve a URL.
        try:
            frame = _run_ffmpeg(
                [_ffmpeg_bin(), "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
                 "-format_whitelist", "jpeg_pipe,png_pipe,webp_pipe,gif,bmp_pipe,tiff_pipe,mov,heif,avif",
                 "-i", str(local), "-frames:v", "1", "-vf", f"scale={THUMB_MAX}:-2",
                 "-threads", "1", "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15, check=True,
            )
            if frame.stdout:
                with Image.open(io.BytesIO(frame.stdout)) as decoded:
                    return decoded.convert("RGB")
        except (OSError, ValueError, subprocess.SubprocessError):
            logger.info("Local image frame fallback did not decode the source")
    return None


def _pil_for_media(storage_path: str, media_type: str, ext: str):
''', "image fallback helper")
    server = _once(server, '    if media_type == "image":\n        return Image.open(local)\n',
        '    if media_type == "image":\n        return _ai_image_frame(local)\n', "AI image fallback")
    # False is shared by decode failures, empty AI results and concurrent media changes.
    # Leave those items for review and never repeat a potentially billed response.
    vague = 'return _PERM + "could not read a frame (unreadable or unsupported file)"'
    if server.count(vague) != 3:
        raise RuntimeError("AI backfill failure anchors changed")
    server = server.replace(vague, 'return _ai_backfill_review(m)')
    server = _once(server, 'def _ai_worker(m):\n', '''def _ai_backfill_review(item):
    media = sync_db().media.find_one({"_id": ObjectId(item["id"]), "storage_path": item["storage_path"],
                                     "is_deleted": {"$ne": True}}, {"ai_metadata_status": 1})
    if not media:
        return _PERM + "Media changed or was removed during analysis."
    status = media.get("ai_metadata_status")
    if status == "no_metadata":
        return _PERM + "AI returned no usable metadata. The media was decoded; no automatic AI retry."
    if status == "unreadable":
        return _PERM + "No frame could be decoded. Review the original before removing it."
    return _PERM + "Analysis did not finish. Review before retrying or removing the file."

def _ai_worker(m):
''', "AI backfill failure detail")

    server = _once(server, "    with _FFMPEG_SEMAPHORE:\n        return subprocess.run(*args, **kwargs)", "    with _kri_ffmpeg_slot():\n        with _FFMPEG_SEMAPHORE:\n            return subprocess.run(*args, **kwargs)", "KRI ffmpeg gate")
    return server


def patch_admin(admin_text):
    admin_text = _once(admin_text, 'import DuplicateFinder from "../components/DuplicateFinder";\n',
                       'import DuplicateFinder from "../components/DuplicateFinder";\n'
                       'import JobsPanel, { InfrastructureHealth } from "../components/JobsPanel";\n', "admin import")
    admin_text = _once(admin_text, '      {/* Live health */}\n', '      {/* Live health */}\n', "infrastructure health slot")
    admin_text = _once(admin_text, "      <DuplicateFinder />\n", "      <DuplicateFinder />\n", "admin slot")
    admin_text = _once(admin_text, '    { id: "system", label: "System", icon: Activity },',
        '    { id: "system", label: "Server health", icon: Activity },\n'
        '    { id: "resources", label: "Processors & KRI", icon: Cpu, adminOnly: true },\n'
        '    { id: "jobs", label: "Background jobs", icon: Clock, adminOnly: true },\n'
        '    { id: "settings", label: "Site settings", icon: Megaphone, adminOnly: true },', "console navigation")
    admin_text = _once(admin_text, '{tab === "system" && <SystemPanel />}',
        '{tab === "system" && <SystemPanel />}\n'
        '      {tab === "resources" && isAdmin && <InfrastructureHealth />}\n'
        '      {tab === "jobs" && isAdmin && <JobsPanel />}\n'
        '      {tab === "settings" && isAdmin && <div className="space-y-4"><AnnouncementEditor /><ThemeEditor /></div>}', "console routes")
    settings = '      <AnnouncementEditor />\n      <ThemeEditor /><ExperimentalDisplayControl />\n'
    if settings not in admin_text:
        settings = '      <AnnouncementEditor />\n      <ThemeEditor />\n'
    if settings in admin_text:
        admin_text = _once(admin_text, settings, '', "site settings relocation")
        if "ExperimentalDisplayControl" in settings:
            admin_text = _once(admin_text, '<AnnouncementEditor /><ThemeEditor /></div>}', '<AnnouncementEditor /><ThemeEditor /><ExperimentalDisplayControl /></div>}', "preserve experimental settings")

    admin_text = admin_text.replace('<AnnouncementEditor /><p className="text-[#ff3b5c]', '<p className="text-[#ff3b5c]').replace('<AnnouncementEditor /><div className="flex items-center gap-2', '<div className="flex items-center gap-2')
    admin_text = _once(admin_text, '.filter((it) => it.permanent || kind === "thumbs")',
                       '.filter(() => kind === "thumbs")', "bulk removal scope")
    admin_text = _once(admin_text, 'Only "Broken" items can be removed.',
                       'AI skips need review. Open the original before deciding whether to remove it.', "review copy")
    admin_text = _once(admin_text, 'it.permanent ? "Broken" :',
                       'it.permanent ? "Needs review" :', "review label")
    admin_text = _once(admin_text, '<button\n                data-testid="delete-all-skipped-btn"',
                       '{skipModal === "thumbs" && <button\n                data-testid="delete-all-skipped-btn"', "bulk remove button")
    admin_text = _once(admin_text, 'Remove broken files\n              </button>',
                       'Remove broken files\n              </button>}', "bulk remove button end")
    return admin_text


def install_job_reliability(root, out):
    backend = out / "backend"
    shutil.copy(root / "cloudflare" / "job_reliability.py", backend / "job_reliability.py")
    server = backend / "server.py"
    server.write_text(patch_server(server.read_text(encoding="utf-8")), encoding="utf-8")
    shutil.copy(root / "frontend" / "src" / "components" / "JobsPanel.jsx",
                out / "frontend" / "src" / "components" / "JobsPanel.jsx")
    admin = out / "frontend" / "src" / "pages" / "Admin.jsx"
    admin.write_text(patch_admin(admin.read_text(encoding="utf-8")), encoding="utf-8")
