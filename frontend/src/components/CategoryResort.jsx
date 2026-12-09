import { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import api, { formatApiError } from "../lib/api";

// Admin tool: re-pick each post's category (one of 48) from its existing title, caption and
// tags with the cheap Workers AI text model. Only the category changes; the previous one is kept.
export default function CategoryResort() {
  const { user } = useAuth();
  const [job, setJob] = useState(null); // { id, total, processed, failed, changed, status }
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const timer = useRef(null);
  const isAdmin = user?.role === "admin";

  useEffect(() => () => clearInterval(timer.current), []);

  function follow(id, total = 0) {
    clearInterval(timer.current);
    setJob({ id, total, processed: 0, failed: 0, status: "running" });
    let misses = 0;
    timer.current = setInterval(async () => {
      try {
        const { data } = await api.get(`/admin/backfill-status/${id}`);
        misses = 0;
        setJob({ id, total: data.total, processed: data.processed, failed: data.failed, changed: data.changed, status: data.status });
        if (data.status !== "running" && data.status !== "retrying") {
          clearInterval(timer.current);
          setJob(null);
          const stopped = data.status === "stopped";
          setMessage(`${stopped ? "Re-sort stopped" : "Re-sort finished"}: ${data.processed || 0} of ${data.total || 0} checked, ${data.changed || 0} moved to a different category${data.failed ? `, ${data.failed} failed` : ""}.`);
        }
      } catch {
        misses += 1;
        if (misses >= 8) { clearInterval(timer.current); setJob(null); setMessage("Lost contact with the job. It keeps running on the server."); }
      }
    }, 4000);
  }

  useEffect(() => {
    if (!isAdmin) return;
    api.get("/admin/backfill-active").then(({ data }) => {
      const j = data.find((x) => x.kind === "categoryresort");
      if (j) follow(j.job_id);
    }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAdmin]);

  if (!isAdmin) return null;

  async function start() {
    setBusy(true);
    setMessage("");
    try {
      const { data: pre } = await api.post("/admin/category-resort?dry_run=true", undefined, { timeout: 60000 });
      if (!pre.matched) { setMessage("No posts with text to re-sort."); return; }
      if (pre.running_job_id) { follow(pre.running_job_id); setMessage("A re-sort is already running."); return; }
      const cost = Number(pre.estimated_cost_usd || 0).toFixed(2);
      if (!window.confirm(`Re-sort categories for ${pre.matched} posts (${pre.private} private) from their existing titles, captions and tags? Estimated Workers AI text cost about $${cost}. Only the category changes; the old category is kept so it can be reverted.`)) return;
      const { data } = await api.post("/admin/category-resort", undefined, { timeout: 60000 });
      follow(data.job_id, data.queued);
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t start the re-sort.");
    } finally {
      setBusy(false);
    }
  }

  async function stop() {
    if (!job) return;
    try {
      await api.post(`/admin/backfill-stop/${job.id}`);
      setJob((j) => j && { ...j, status: "stopping" });
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t stop the job.");
    }
  }

  async function revert() {
    if (!window.confirm("Put back the category every re-sorted post had before the re-sort?")) return;
    try {
      const { data } = await api.post("/admin/category-resort/revert", undefined, { timeout: 120000 });
      setMessage(`Restored the previous category on ${data.restored} posts.`);
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t revert.");
    }
  }

  const pct = job?.total ? Math.min(100, Math.round(((job.processed || 0) / job.total) * 100)) : 0;
  return <section data-testid="category-resort" className="mb-4">
    <div className="flex flex-wrap items-center gap-3">
      <button type="button" onClick={start} disabled={busy || Boolean(job)} className="kv-button">
        {busy ? "Checking…" : "Re-sort categories"}
      </button>
      <button type="button" onClick={revert} disabled={Boolean(job)} className="text-xs underline opacity-80">Revert re-sort</button>
      <span role="status" className="text-sm">{message}</span>
    </div>
    {job && <div className="mt-3 flex items-center gap-3" data-testid="category-resort-progress">
      <Loader2 size={30} color="#0066FF" className="animate-spin" />
      <div className="text-sm">
        <div>Re-sorting categories… {job.processed || 0}/{job.total || 0} · {pct}%</div>
        <button type="button" onClick={stop} disabled={job.status === "stopping"} className="text-xs font-semibold text-[#FF6B6B] disabled:opacity-40">
          {job.status === "stopping" ? "Stopping…" : "Stop"}
        </button>
      </div>
    </div>}
  </section>;
}
