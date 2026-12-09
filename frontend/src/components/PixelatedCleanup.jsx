import { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import api, { formatApiError } from "../lib/api";

const LABELS = { high: "High", medium: "Medium", low: "Low" };
const KINDS = { pixelscan: "Scanning", pixeldelete: "Deleting" };

// Admin tool: find pixelated or tiny PNG scrape junk, review it, then delete only what is ticked.
export default function PixelatedCleanup() {
  const { user } = useAuth();
  const [job, setJob] = useState(null); // { id, kind, total, processed, failed, status }
  const [scan, setScan] = useState(null); // { jobId, items }
  const [picked, setPicked] = useState(new Set());
  const [message, setMessage] = useState("");
  const timer = useRef(null);
  const scanId = useRef(null); // the scan whose results are on screen
  const isAdmin = user?.role === "admin";

  useEffect(() => () => clearInterval(timer.current), []);

  function follow(id, kind, total = 0) {
    clearInterval(timer.current);
    setJob({ id, kind, total, processed: 0, failed: 0, status: "running" });
    let misses = 0;
    timer.current = setInterval(async () => {
      try {
        const { data } = await api.get(`/admin/backfill-status/${id}`);
        misses = 0;
        setJob({ id, kind, total: data.total, processed: data.processed, failed: data.failed, status: data.status });
        if (data.status !== "running" && data.status !== "retrying") {
          clearInterval(timer.current);
          setJob(null);
          finished(id, kind, data);
        }
      } catch {
        misses += 1;
        if (misses >= 8) { clearInterval(timer.current); setJob(null); setMessage("Lost contact with the job. It keeps running on the server."); }
      }
    }, 3000);
  }

  async function finished(id, kind, data) {
    const stopped = data.status === "stopped";
    if (kind === "pixelscan") {
      try {
        const { data: res } = await api.get(`/admin/pixel-scan/${id}`, { timeout: 60000 });
        scanId.current = id;
        setScan({ jobId: id, items: res.items });
        setPicked(new Set(res.items.filter((i) => i.confidence === "high").map((i) => i.id)));
        setMessage(stopped ? `Scan stopped. ${res.count} matches so far.` : `Scan finished. ${res.count} matches.`);
      } catch (error) {
        setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t load the scan results.");
      }
    } else {
      const done = (data.processed || 0) - (data.failed || 0);
      try {
        // The server drops deleted posts from the list, so a stopped delete shows what is left.
        const { data: res } = await api.get(`/admin/pixel-scan/${scanId.current}`, { timeout: 60000 });
        setScan({ jobId: scanId.current, items: res.items });
      } catch { /* keep the list as it was */ }
      setMessage(stopped ? `Delete stopped after ${done} posts.` : `Deleted ${done} posts. The audit record keeps their IDs.`);
    }
  }

  // Pick up a running scan or delete after a reload.
  useEffect(() => {
    if (!isAdmin) return;
    api.get("/admin/backfill-active").then(({ data }) => {
      const j = data.find((x) => KINDS[x.kind]);
      if (j) follow(j.job_id, j.kind);
    }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAdmin]);

  if (!isAdmin) return null;

  async function startScan() {
    setMessage("");
    setScan(null);
    try {
      const { data: pre } = await api.post("/admin/pixel-scan?dry_run=true", undefined, { timeout: 60000 });
      if (!pre.candidates) { setMessage("No PNG posts to check."); return; }
      const { data } = await api.post("/admin/pixel-scan", undefined, { timeout: 60000 });
      follow(data.job_id, "pixelscan", data.queued);
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t start the scan.");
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

  function toggle(id) {
    setPicked((p) => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n; });
  }

  async function remove() {
    const ids = [...picked];
    if (!ids.length) return;
    if (!window.confirm(`Delete ${ids.length} selected posts? They disappear from the site right away. Their IDs are saved in an audit record so they can be restored.`)) return;
    setMessage("");
    try {
      const { data } = await api.post("/admin/pixel-delete", { job_id: scan.jobId, ids }, { timeout: 60000 });
      if (!data.queued) { setMessage("Nothing to delete."); return; }
      setPicked(new Set());
      follow(data.job_id, "pixeldelete", data.queued);
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t start the delete.");
    }
  }

  const items = scan?.items || [];
  const busy = Boolean(job);
  const pct = job?.total ? Math.min(100, Math.round(((job.processed || 0) / job.total) * 100)) : 0;

  return <section data-testid="pixelated-cleanup" className="mb-4">
    <div className="flex flex-wrap items-center gap-3">
      <button type="button" onClick={startScan} disabled={busy} className="kv-button">Find pixelated scrape images</button>
      <span role="status" className="text-sm">{message}</span>
    </div>
    {job && <div className="mt-3 flex items-center gap-3" data-testid="pixel-progress">
      <Loader2 size={30} color="#0066FF" className="animate-spin" />
      <div className="text-sm">
        <div>{KINDS[job.kind]}… {job.processed || 0}/{job.total || 0} · {pct}%</div>
        <button type="button" onClick={stop} disabled={job.status === "stopping"} className="text-xs font-semibold text-[#FF6B6B] disabled:opacity-40">
          {job.status === "stopping" ? "Stopping…" : "Stop"}
        </button>
      </div>
    </div>}
    {scan && !busy && (items.length === 0
      ? <p className="mt-3 text-sm">No pixelated PNG posts found.</p>
      : <div className="mt-3">
        <div className="flex flex-wrap items-center gap-3 mb-3 text-sm">
          <strong>{items.length} matches</strong>
          <span>{picked.size} selected</span>
          <button type="button" className="underline" onClick={() => setPicked(new Set(items.filter((i) => i.confidence === "high").map((i) => i.id)))}>High only</button>
          <button type="button" className="underline" onClick={() => setPicked(new Set(items.map((i) => i.id)))}>All</button>
          <button type="button" className="underline" onClick={() => setPicked(new Set())}>None</button>
          <button type="button" onClick={remove} disabled={!picked.size} className="kv-button" style={{ background: "#B3261E" }}>Delete {picked.size} selected</button>
        </div>
        <div className="grid grid-cols-3 sm:grid-cols-5 lg:grid-cols-8 gap-2">
          {items.map((i) => <label key={i.id} className="block cursor-pointer text-[11px]" title={i.reasons.join("; ")}>
            <div className="relative aspect-square overflow-hidden rounded bg-black/40">
              <img src={i.thumb_url || i.url} alt={i.title} loading="lazy" className="h-full w-full object-contain" style={{ imageRendering: "pixelated" }} />
              <input type="checkbox" checked={picked.has(i.id)} onChange={() => toggle(i.id)} className="absolute left-1 top-1 h-5 w-5" aria-label={`Select ${i.title}`} />
            </div>
            <div className="truncate">{i.title}</div>
            <div>{LABELS[i.confidence]} · {Math.round(i.score * 100)}% · {i.width}×{i.height}</div>
            {i.hint.length > 0 && <div className="opacity-70">Hint: {i.hint.join(", ")}</div>}
          </label>)}
        </div>
      </div>)}
  </section>;
}
