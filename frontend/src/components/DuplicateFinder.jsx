import { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import api, { formatApiError } from "../lib/api";

const STRENGTHS = [
  { label: "Strict (almost identical)", value: 3 },
  { label: "Normal", value: 6 },
  { label: "Loose (similar)", value: 10 },
];

function when(value) {
  if (!value) return "Unknown date";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? String(value).slice(0, 10) : d.toLocaleDateString();
}

function bytes(n) {
  if (!n) return "";
  return n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";
}

// Admin tool: hash the library once, then review exact and near-duplicate groups.
// Nothing is removed until the admin picks the copy to keep and confirms.
export default function DuplicateFinder() {
  const { user } = useAuth();
  const [status, setStatus] = useState(null);
  const [job, setJob] = useState(null); // { id, total, processed, failed, status }
  const [strength, setStrength] = useState(6);
  const [groups, setGroups] = useState(null);
  const [keep, setKeep] = useState({}); // group key -> id to keep
  const [skip, setSkip] = useState(new Set()); // group keys left alone
  const [audits, setAudits] = useState([]);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const timer = useRef(null);
  const isAdmin = user?.role === "admin";

  useEffect(() => () => clearInterval(timer.current), []);

  function loadStatus() {
    api.get("/admin/dupes/status").then(({ data }) => setStatus(data)).catch(() => {});
    api.get("/admin/dupes/audits").then(({ data }) => setAudits(data.audits || [])).catch(() => {});
  }

  function follow(id, total = 0) {
    clearInterval(timer.current);
    setJob({ id, total, processed: 0, failed: 0, status: "running" });
    let misses = 0;
    timer.current = setInterval(async () => {
      try {
        const { data } = await api.get("/admin/backfill-status/" + id);
        misses = 0;
        setJob({ id, total: data.total, processed: data.processed, failed: data.failed, status: data.status });
        if (data.status !== "running" && data.status !== "retrying") {
          clearInterval(timer.current);
          setJob(null);
          loadStatus();
          setMessage(data.status === "stopped"
            ? "Hashing stopped. It resumes where it left off next time."
            : "Hashing finished (" + ((data.processed || 0) - (data.failed || 0)) + " posts). Press Find duplicates.");
        }
      } catch {
        misses += 1;
        if (misses >= 8) { clearInterval(timer.current); setJob(null); setMessage("Lost contact with the job. It keeps running on the server."); }
      }
    }, 3000);
  }

  // Pick up the status, past removals and a running hash job after a reload.
  useEffect(() => {
    if (!isAdmin) return;
    loadStatus();
    api.get("/admin/backfill-active").then(({ data }) => {
      const j = data.find((x) => x.kind === "dupehash");
      if (j) follow(j.job_id);
    }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAdmin]);

  if (!isAdmin) return null;

  async function startHash() {
    setMessage("");
    try {
      const { data: pre } = await api.post("/admin/dupes/hash?dry_run=true", undefined, { timeout: 60000 });
      if (!pre.pending) { setMessage("Every post is already hashed."); return; }
      if (!window.confirm("Hash " + pre.pending + " posts (" + pre.images + " images, " + pre.videos + " videos) in the background? It runs one file at a time, uses no AI credits and changes no posts. Stop it any time.")) return;
      const { data } = await api.post("/admin/dupes/hash", undefined, { timeout: 60000 });
      follow(data.job_id, data.queued);
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t start hashing.");
    }
  }

  async function stop() {
    if (!job) return;
    try {
      await api.post("/admin/backfill-stop/" + job.id);
      setJob((j) => j && { ...j, status: "stopping" });
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t stop the job.");
    }
  }

  async function find(value = strength) {
    setBusy(true);
    setMessage("");
    try {
      const { data } = await api.get("/admin/dupes/groups", { params: { threshold: value }, timeout: 120000 });
      setGroups(data.groups);
      setKeep(Object.fromEntries(data.groups.map((g) => [g.key, g.keep_id])));
      setSkip(new Set());
      setMessage(data.total_groups ? data.total_groups + " duplicate groups found." : "No duplicates found among hashed posts.");
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t load duplicates.");
    } finally {
      setBusy(false);
    }
  }

  const active = (groups || []).filter((g) => !skip.has(g.key));
  const removeCount = active.reduce((n, g) => n + g.items.filter((i) => i.id !== keep[g.key]).length, 0);

  async function remove() {
    if (!removeCount) return;
    if (!window.confirm("Remove " + removeCount + " duplicate copies and keep the ones you chose? They disappear from the site right away. A record is saved so you can restore them.")) return;
    setBusy(true);
    setMessage("");
    try {
      const body = {
        threshold: strength,
        groups: active.map((g) => ({ keep_id: keep[g.key], remove_ids: g.items.filter((i) => i.id !== keep[g.key]).map((i) => i.id) })),
      };
      const { data } = await api.post("/admin/dupes/remove", body, { timeout: 120000 });
      setMessage("Removed " + data.removed + " copies. You can restore them below.");
      await find();
      loadStatus();
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t remove the copies.");
    } finally {
      setBusy(false);
    }
  }

  async function dismiss(g) {
    try {
      await api.post("/admin/dupes/dismiss", { keys: [g.key] });
      setGroups((list) => list.filter((x) => x.key !== g.key));
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t hide the group.");
    }
  }

  async function restore(audit) {
    if (!window.confirm("Restore " + audit.restorable + " posts from this removal?")) return;
    try {
      const { data } = await api.post("/admin/dupes/restore", { audit_id: audit.audit_id });
      setMessage("Restored " + data.restored + " posts.");
      loadStatus();
      if (groups) find();
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t restore.");
    }
  }

  const pct = job?.total ? Math.min(100, Math.round(((job.processed || 0) / job.total) * 100)) : 0;

  return <section data-testid="duplicate-finder" className="mb-4">
    <div className="flex flex-wrap items-center gap-3">
      <button type="button" onClick={startHash} disabled={Boolean(job) || busy} className="kv-button">Hash media for duplicates</button>
      <button type="button" onClick={() => find()} disabled={Boolean(job) || busy} className="kv-button">Find duplicates</button>
      <select value={strength} onChange={(e) => { const v = Number(e.target.value); setStrength(v); if (groups) find(v); }} className="kv-input" style={{ width: "auto" }} aria-label="Match strength">
        {STRENGTHS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
      </select>
      <span role="status" className="text-sm">{message}</span>
    </div>
    {status && <p className="mt-2 text-xs opacity-80" data-testid="dupe-status">
      {status.hashed} of {status.total} posts hashed{status.pending ? ", " + status.pending + " waiting" : ""}{status.skipped ? ", " + status.skipped + " skipped (sets or unreadable)" : ""}.
    </p>}
    {job && <div className="mt-3 flex items-center gap-3" data-testid="dupe-progress">
      <Loader2 size={30} color="#0066FF" className="animate-spin" />
      <div className="text-sm">
        <div>Hashing… {job.processed || 0}/{job.total || 0} · {pct}%</div>
        <button type="button" onClick={stop} disabled={job.status === "stopping"} className="text-xs font-semibold text-[#FF6B6B] disabled:opacity-40">
          {job.status === "stopping" ? "Stopping…" : "Stop"}
        </button>
      </div>
    </div>}
    {groups && !job && groups.length > 0 && <div className="mt-3">
      <div className="mb-3 flex flex-wrap items-center gap-3 text-sm">
        <strong>{active.length} groups to review</strong>
        <span>{removeCount} copies will be removed</span>
        <button type="button" onClick={remove} disabled={!removeCount || busy} className="kv-button" style={{ background: "#B3261E" }}>Remove {removeCount} copies</button>
      </div>
      <div className="space-y-4">
        {groups.map((g) => <div key={g.key} className={"rounded border border-white/10 p-3" + (skip.has(g.key) ? " opacity-50" : "")} data-testid="dupe-group">
          <div className="mb-2 flex flex-wrap items-center gap-3 text-xs">
            <strong>{g.exact ? "Exact copies" : "Near duplicates"} · {g.count}</strong>
            <span className="opacity-70">Suggested keep: {g.reason.toLowerCase()}</span>
            <button type="button" className="underline" onClick={() => setSkip((s) => { const n = new Set(s); n.has(g.key) ? n.delete(g.key) : n.add(g.key); return n; })}>
              {skip.has(g.key) ? "Review this group" : "Skip for now"}
            </button>
            <button type="button" className="underline" onClick={() => dismiss(g)}>Not duplicates, hide</button>
          </div>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
            {g.items.map((i) => <label key={i.id} className={"block cursor-pointer text-[11px] rounded p-1" + (keep[g.key] === i.id ? " ring-2 ring-[#0066FF]" : "")}>
              <div className="relative aspect-square overflow-hidden rounded bg-black/40">
                <img src={i.thumb_url || i.url} alt={i.title} loading="lazy" className="h-full w-full object-contain" />
                <input type="radio" name={"keep-" + g.key} checked={keep[g.key] === i.id} onChange={() => setKeep((k) => ({ ...k, [g.key]: i.id }))} className="absolute left-1 top-1 h-5 w-5" aria-label={"Keep " + i.title} />
              </div>
              <div className="truncate font-semibold">{i.title}</div>
              <div>{keep[g.key] === i.id ? "Keeping this copy" : "Will be removed"}{i.suggested_keep ? " · suggested" : ""}</div>
              <div>{i.similarity == null ? "Linked match" : i.similarity + "% match"} · {i.media_type}</div>
              <div>{i.width && i.height ? i.width + "×" + i.height : "size unknown"} {bytes(i.size)}</div>
              <div className="truncate">{i.uploader ? "@" + i.uploader : "unknown uploader"} · {when(i.created_at)}</div>
            </label>)}
          </div>
        </div>)}
      </div>
    </div>}
    {audits.some((a) => a.restorable > 0) && <div className="mt-4 text-sm" data-testid="dupe-audits">
      <strong>Recent removals</strong>
      <ul className="mt-1 space-y-1">
        {audits.filter((a) => a.restorable > 0).map((a) => <li key={a.audit_id} className="flex flex-wrap items-center gap-3">
          <span>{when(a.created_at)} · {a.restorable} removed by {a.admin || "admin"}</span>
          <button type="button" className="underline" onClick={() => restore(a)}>Restore</button>
        </li>)}
      </ul>
    </div>}
  </section>;
}
