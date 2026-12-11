import { useEffect, useRef, useState } from "react";
import { useAuth } from "../context/AuthContext";
import api, { formatApiError } from "../lib/api";

// Share of checked files the detector flagged as pixelated or blurry on a public sample (Dec 2026).
const EXPECTED_SHARE = 0.34;

export default function EnhanceBackfill() {
  const { user } = useAuth();
  const [conf, setConf] = useState(null);
  const [recent, setRecent] = useState([]);
  const [showHistory, setShowHistory] = useState(false);
  const [visibleCount, setVisibleCount] = useState(10);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [job, setJob] = useState(null);
  const timer = useRef(null);
  const isAdmin = user?.role === "admin";

  async function load() {
    try {
      const { data: s } = await api.get("/admin/enhance-media/settings");
      setConf(s);
    } catch {
      setConf(null);
    }
  }
  async function toggleHistory() {
    if (showHistory) { setShowHistory(false); return; }
    try {
      const { data } = await api.get("/admin/enhance-media/recent");
      setRecent(data);
      setVisibleCount(10);
      setShowHistory(true);
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t load enhancement history.");
    }
  }
  async function loadJob() {
    try {
      const { data } = await api.get("/admin/enhance-media/job");
      setJob(data.job);
    } catch {
      setJob(null);
    }
  }
  useEffect(() => {
    if (!isAdmin) return undefined;
    load();
    loadJob();
    timer.current = setInterval(loadJob, 10000);
    return () => clearInterval(timer.current);
  }, [isAdmin]);
  if (!isAdmin) return null;

  async function save(patch) {
    try {
      const { data } = await api.post("/admin/enhance-media/settings", patch);
      setConf(data);
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t save the setting.");
    }
  }

  async function run() {
    setBusy(true);
    setMessage("");
    try {
      const { data: preview } = await api.post("/admin/enhance-media?dry_run=true", undefined, { timeout: 60000 });
      if (!preview.matched) {
        setMessage("Every file has already been checked.");
        return;
      }
      const expected = Math.round(preview.matched * EXPECTED_SHARE);
      if (!window.confirm(`Check ${preview.matched} files (${preview.images} photos, ${preview.videos} videos) and enhance only the pixelated or blurry ones (about ${expected})? Runs 2× on the existing server, originals are kept, sharp files are skipped. No AI charges.`)) return;
      const { data } = await api.post("/admin/enhance-media", undefined, { timeout: 60000 });
      setMessage(data.resumed ? `Continuing the earlier job: ${data.queued} files left to check.` : `Checking ${data.queued} files in the background.`);
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t start the job.");
    } finally {
      setBusy(false);
    }
  }

  async function revert(id) {
    try {
      await api.post(`/admin/media/${id}/enhance/revert`);
      setRecent((rows) => rows.filter((row) => row.id !== id));
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t revert.");
    }
  }

  return <div className="kv-admin-enhance mb-4">
    <div className="kv-admin-flow flex flex-wrap items-center gap-3">
      <button type="button" onClick={run} disabled={busy || !conf?.enabled} className="kv-button">
        {busy ? "Checking…" : "Enhance blurry/pixelated media"}
      </button>
      {conf && <label className="kv-admin-check flex items-center gap-2 text-sm">
        <input type="checkbox" checked={conf.enabled} onChange={(e) => save({ enabled: e.target.checked })} />
        Super-resolution on
      </label>}
      {conf && <label className="kv-admin-check flex items-center gap-2 text-sm">
        <input type="checkbox" checked={conf.uploads} disabled={!conf.enabled} onChange={(e) => save({ uploads: e.target.checked })} />
        Auto-enhance new uploads
      </label>}
      <span role="status" className="text-sm">{message}</span>
    </div>
    {job && <p className="kv-admin-status text-xs mt-2" role="status">
      Job {job.status}: checked {job.checked}/{job.total} · enhanced {job.enhanced}
      {job.labels && Object.keys(job.labels).length > 0 ? ` (${Object.entries(job.labels).map(([k, v]) => `${k} ${v}`).join(", ")})` : ""}
      {" "}· skipped {job.skipped} · failed {job.failed}
      {job.status === "stale" ? ` · no progress for ${Math.round((job.heartbeat_age_seconds || 0) / 60)} min. The server may have restarted. Press “Enhance blurry/pixelated media” to continue it.` : ""}
      {job.resumes > 0 ? ` · resumed ${job.resumes}×` : ""}
    </p>}
    {conf?.counts && <p className="kv-admin-status text-xs mt-2 opacity-70">
      Enhanced {conf.counts.enhanced} · skipped as sharp or unsupported {conf.counts.skipped} · failed (original kept) {conf.counts.failed} · reverted {conf.counts.reverted}
    </p>}
    <button type="button" className="kv-button mt-3" aria-expanded={showHistory} onClick={toggleHistory}>{showHistory ? "Hide enhancement history" : "View enhancement history"}</button>
    {showHistory && recent.length === 0 && <p className="text-xs mt-2">No recent enhancements.</p>}
    {showHistory && recent.length > 0 && <ul className="kv-admin-recent mt-2 space-y-1 text-sm">
      {recent.slice(0, visibleCount).map((row) => <li key={row.id} className="flex items-center gap-2">
        {row.thumb_url && <img src={row.thumb_url} alt="" className="kv-admin-thumb w-8 h-8 object-cover rounded" />}
        <a href={`/media/${row.id}`} className="truncate flex-1">{row.title}</a>
        <span className="text-xs opacity-70 truncate">{(row.reasons || []).join(", ")}</span>
        <button type="button" className="kv-button kv-admin-revert" onClick={() => revert(row.id)}>Revert</button>
      </li>)}
    </ul>}
    {showHistory && recent.length > visibleCount && <button type="button" className="kv-button mt-2" onClick={() => setVisibleCount(n => n + 10)}>Show 10 more</button>}
  </div>;
}
