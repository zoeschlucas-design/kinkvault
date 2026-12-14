import { toast } from "sonner";
import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import api, { formatApiError } from "../lib/api";

const KINDS = {
  "data-config": "AI Data Config", ai: "AI tagging", "ai-retag": "Batch backfill (re-tag)", titles: "Titles", thumbnails: "Thumbnails",
  "video-conversion": "Video conversion", "archive-processing": "Archive Processing", "archive-covers": "Archive covers", "studio-detection": "Detect Studio", "upload-media": "Upload processing", "media-analysis": "Post analysis",
  untitled: "Name untitled posts", enhance: "Super-resolution", pixelscan: "Pixelated scan", pixeldelete: "Pixelated delete",
  dupehash: "Duplicate hashing", categoryresort: "Category re-sort",
};
const STATES = {
  queued: "Queued", running: "Running", retrying: "Waiting to retry", done: "Done", stopped: "Stopped", stopping: "Stopping",
  interrupted: "Interrupted by a restart", restarting: "Paused by a restart, resumes by itself", paused: "Paused: cost cap reached",
};

function when(value) {
  if (!value) return "";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleString();
}

// Admin: every background job with its status, failures and what can be done next.
export default function JobsPanel() {
  const { user } = useAuth();
  const [data, setData] = useState(null);
  const [processors, setProcessors] = useState(null);
  const [processorError, setProcessorError] = useState(false);
  const [open, setOpen] = useState(false);
  const [failures, setFailures] = useState({}); // job id -> items
  const [message, setMessage] = useState("");
  const [form, setForm] = useState(null);
  const timer = useRef(null);
  const isAdmin = user?.role === "admin";

  const load = useCallback(async () => {
    try {
      const { data: res } = await api.get("/admin/jobs");
      setData(res);
      setForm((f) => f || res.settings);
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t load jobs.");
    }
  }, []);

  useEffect(() => {
    if (!isAdmin || !open) return undefined;
    load();
    timer.current = setInterval(() => { if (document.visibilityState !== "hidden") load(); }, 10000);
    return () => clearInterval(timer.current);
  }, [isAdmin, open, load]);

  useEffect(() => {
    if (!isAdmin || !open) return undefined;
    let cancelled = false;
    let busy = false;
    const refresh = async () => {
      if (document.visibilityState === "hidden") return;
      if (busy) return;
      busy = true;
      try {
        const { data: result } = await api.get("/admin/processors");
        if (!cancelled) { setProcessors(result); setProcessorError(false); }
      } catch {
        if (!cancelled) setProcessorError(true);
      } finally { busy = false; }
    };
    refresh();
    const interval = setInterval(refresh, 30000);
    return () => { cancelled = true; clearInterval(interval); };
  }, [isAdmin, open]);

  if (!isAdmin) return null;

  async function call(fn, ok) {
    setMessage("");
    try {
      const res = await fn();
      setMessage(ok(res.data));
      load();
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "That didn’t work.");
    }
  }

  const stop = (j) => call(() => api.post("/admin/backfill-stop/" + j.job_id), () => "Stopping…");
  const stopQueuedUploads = () => {
    if (!window.confirm("Stop all queued upload-processing jobs? Uploaded files will be kept. Jobs already underway will continue.")) return;
    call(() => api.post("/admin/jobs/stop-queued-uploads"), (d) => "Stopped " + d.stopped + " queued upload jobs.");
  };
  const stopOtherJobs = () => {
    if (!window.confirm("Stop queued and running background jobs, including KSI Reindex? Archive Processing and its covers will continue. Saved progress will be kept.")) return;
    call(() => api.post("/admin/jobs/stop-other-jobs"), (d) =>
      "Stop requested for " + d.requested + " jobs. " + d.stopped + " queued jobs stopped.");
  };
  const resume = (j) => {
    let extra = 0;
    if (j.state === "paused") {
      const ask = window.prompt("This job hit its cost cap. How many more dollars may it spend (estimate)?", "5");
      if (ask === null) return;
      extra = Math.max(0, Number(ask) || 0);
    }
    call(() => api.post("/admin/jobs/" + j.job_id + "/resume", { extra_cost_usd: extra }), (d) => d.queued == null ? "Queued for media selection." : "Resumed with " + d.queued + " items left.");
  };
  const retry = (j) => {
    if (!window.confirm("Run the " + j.failed_items + " failed items again as a new job? Items that already worked are not repeated.")) return;
    call(() => api.post("/admin/jobs/" + j.job_id + "/retry-failed", { include_permanent: false }), (d) => (d.queued ? "Retrying " + d.queued + " items." : "No retryable items."));
  };
  async function showFailures(j) {
    if (failures[j.job_id]) { setFailures((f) => { const n = { ...f }; delete n[j.job_id]; return n; }); return; }
    try {
      const { data: res } = await api.get("/admin/jobs/" + j.job_id + "/failures");
      setFailures((f) => ({ ...f, [j.job_id]: res.items }));
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t load failures.");
    }
  }
  const save = () => call(() => api.post("/admin/jobs/settings", form), () => "Job settings saved.");

  const running = (data?.jobs || []).some((j) => j.state === "running" || j.state === "retrying");

  return <section data-testid="jobs-panel" className="mb-4">
    <button type="button" className="kv-button" onClick={() => setOpen((o) => !o)}>{open ? "Hide background jobs" : "Background jobs"}</button>
    {open && <div className="mt-3">
      <span role="status" className="text-sm">{message}</span>
      <div className="my-3 rounded border border-white/10 p-3 text-xs">
        <h3 className="mb-2 font-semibold text-sm">Processor resources</h3>
        {processorError && <p role="status">Latest refresh failed. Previous readings may be stale.</p>}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
          {["web", "ai", "media"].map((role) => {
            const sample = role === "web" ? processors?.local : processors?.remote?.find((m) => m.role === role);
            const age = Date.now() - Date.parse(sample?.received_at || "");
            const fresh = role === "web" ? !!sample && !processorError : !!sample?.available && age >= 0 && age <= 600000 && !processorError;
            const jobs = (processors?.jobs || []).filter((j) => j.execution_processor === role);
            const slots = sample?.slots || (sample?.slot ? [sample.slot] : []);
            const dispatch = processors?.dispatch?.find((entry) => entry.role === role);
            const percent = (v) => Number.isFinite(v) ? v.toFixed(1) + "%" : "Unavailable";
            return <div key={role} className="rounded border border-white/10 p-2">
              <strong>{role === "web" ? "Web" : role === "ai" ? "AI" : "Media"}</strong>
              <p>{fresh ? "Recent reading" : sample ? "Stale or unavailable" : "No reading yet"}</p>
              <p>{role === "web" ? "CPU" : "Process CPU"}: {percent(sample?.cpu_percent)}</p>
              {role !== "web" && <p>Process RSS: {Number.isFinite(sample?.memory_rss_bytes) ? (sample.memory_rss_bytes / 1048576).toFixed(1) + " MiB" : "Unavailable"}</p>}
              <p>System memory: {percent(role === "web" ? sample?.memory_percent : sample?.system_memory_percent)}</p>
              <p>Reported running jobs: {processors ? jobs.length : "Unavailable"}</p>
              {role !== "web" && Array.isArray(sample?.slots) &&
                <p>{fresh ? "Occupied slots" : "Last reported occupied slots"}: {slots.length}/{role === "ai" ? 3 : 1}</p>}
              {slots.filter((slot) => slot.started_at).map((slot) => <div key={slot.job_id || slot.kind || slot.started_at} className="mt-2">
                <p>{fresh ? "Execution slot" : "Last reported slot"}: {slot.kind === "ksi-reindex" ? "KSI reindex" : KINDS[slot.kind] || slot.kind || "Checking for work"}</p>
                {slot.job_id && <p className="break-all">Job ID: {slot.job_id}</p>}
                <p>Slot taken: {when(slot.started_at)}</p>
                {slot.total > 0 && <p>Processed: {slot.processed || 0}/{slot.total}</p>}
                {slot.last_item_at && Date.parse(slot.last_item_at) >= Date.parse(slot.started_at) &&
                  <p>Last item processed: {when(slot.last_item_at)}</p>}
                {slot.updated_at && <p>Last job update: {when(slot.updated_at)}</p>}
              </div>)}
              {dispatch?.reason && <p>Dispatch: {dispatch.reason}</p>}
              {role !== "web" && (processors?.counts?.[role]?.queued > 0 || dispatch?.stage === "failed") &&
                <button type="button" className="underline" onClick={() => call(
                  () => api.post("/admin/processors/" + role + "/retry"),
                  (result) => result.queued ? "Processor retry queued." : "Processor will retry on the scheduled check."
                )}>Retry processor</button>}
              {sample?.received_at && <p>Sample received: {when(sample.received_at)}</p>}
            </div>;
          })}
        </div>
        <p className="mt-2 opacity-70">Remote readings are collected only for active processors. Missing readings do not establish offline status. Process CPU may exceed 100%; RSS excludes child processes.</p>
      </div>
      {running && <div className="my-2"><Loader2 size={30} color="#0066FF" className="animate-spin" /></div>}
      {form && <div className="my-3 flex flex-wrap items-end gap-3 text-xs">
        <label className="block">Max attempts per item<input type="number" min="1" max="20" className="kv-input block" style={{ width: 90 }} value={form.max_attempts} onChange={(e) => setForm({ ...form, max_attempts: Number(e.target.value) })} /></label>
        <label className="block">Items at once<input type="number" min="1" max="8" className="kv-input block" style={{ width: 90 }} value={form.max_concurrent_items} onChange={(e) => setForm({ ...form, max_concurrent_items: Number(e.target.value) })} /></label>
        <label className="block">Cost cap per job, USD (0 = none)<input type="number" min="0" step="0.5" className="kv-input block" style={{ width: 110 }} value={form.cost_cap_usd} onChange={(e) => setForm({ ...form, cost_cap_usd: Number(e.target.value) })} /></label>
        <button type="button" className="kv-button" onClick={save}>Save</button>
        {data && <span className="opacity-80">Estimated AI spend, last 24 h: about {"$"}{data.cost_last_24h_usd.toFixed(2)}</span>}
      </div>}
      {data && <button type="button" className="kv-button my-2" onClick={stopQueuedUploads}>Stop queued uploads</button>}
      {data && <button type="button" className="kv-button my-2" onClick={stopOtherJobs}>Stop other jobs</button>}
      <div className="space-y-2">
        {(data?.jobs || []).map((j) => <div key={j.job_id} className="rounded border border-white/10 p-3 text-sm" data-testid="job-row">
          <div className="flex flex-wrap items-center gap-3">
            <strong>{KINDS[j.kind] || j.kind}</strong>
            <span>{STATES[j.state] || j.state}</span>
            <span>Executor: {j.execution_claimed ? (j.execution_processor || "Unknown") : "Unclaimed"} · Target: {j.target_processor || "Unknown"}</span>
            <span>{j.state === "queued" && !j.total ? "Awaiting processor" : j.processed + "/" + j.total}{j.failed ? " · " + j.failed + " failed" : ""}{j.recovered ? " · " + j.recovered + " recovered" : ""}</span>
            {j.est_cost_usd > 0 && <span>about {"$"}{j.est_cost_usd.toFixed(2)}</span>}
            <span className="text-xs opacity-70">{when(j.created_at)}</span>
            {(["queued", "running", "retrying"].includes(j.state)) && <button type="button" className="text-xs font-semibold text-[#FF6B6B]" onClick={() => stop(j)}>Stop</button>}
            {!["queued", "running", "retrying"].includes(j.state) && (j.pending > 0 || j.needs_selection) && j.resumable && <button type="button" className="underline" onClick={() => resume(j)}>{j.needs_selection ? "Resume" : "Resume (" + j.pending + " left)"}</button>}
            {j.failed_items > 0 && !["queued", "running", "retrying"].includes(j.state) && <button type="button" className="underline" onClick={() => retry(j)}>Retry failed ({j.failed_items})</button>}
            {j.failed_items > 0 && <button type="button" className="underline" onClick={() => showFailures(j)}>{failures[j.job_id] ? "Hide failures" : "View failures"}</button>}
          </div>
          {failures[j.job_id] && <ul className="mt-2 space-y-1 text-xs">
            {failures[j.job_id].map((f) => <li key={f.id}>{f.title} · {f.media_type} · {f.reason || "failed"} · {f.attempts} tries{f.permanent ? " · broken file" : f.gave_up ? " · gave up" : ""}</li>)}
          </ul>}
        </div>)}
        {data && data.jobs.length === 0 && <p className="text-sm">No background jobs yet.</p>}
      </div>
    </div>}
  </section>;
}

function ResourceIntelligence({snapshot, error}) {
  const [history, setHistory] = useState(null);
  const [analysis, setAnalysis] = useState(null);
  const [database, setDatabase] = useState(null);
  const [plans, setPlans] = useState(null);
  const [planning, setPlanning] = useState(false);
  const inspectPlans = async () => {
    setPlanning(true); setPolicyError("");
    try {const {data} = await api.get("/admin/kri/index-plans"); setPlans(data);}
    catch {setPolicyError("Query plans unavailable.");}
    finally {setPlanning(false);}
  };
  const inspectDatabase = async () => {
    try {const {data} = await api.get("/admin/kri/database"); setDatabase(data);}
    catch {setPolicyError("Database diagnostics unavailable.");}
  };
  const [analyzing, setAnalyzing] = useState(false);
  const analyzeAI = async () => {
    setAnalyzing(true); setPolicyError("");
    try {const {data} = await api.post("/admin/kri/analyze"); setAnalysis(data);}
    catch(e) {setPolicyError(e.response?.data?.detail || "AI analysis unavailable.");}
    finally {setAnalyzing(false);}
  };
  const [settings, setSettings] = useState(null);
  const [saving, setSaving] = useState(false);
  const [policyError, setPolicyError] = useState("");
  useEffect(() => {
    let live = true;
    api.get("/admin/kri/settings").then(({data}) => {if(live) setSettings(data);}).catch(() => {if(live) setPolicyError("Unable to load resource settings.");});
    return () => {live = false;};
  }, []);
  const loadHistory = async () => {
    try {const {data} = await api.get("/admin/kri/history"); setHistory(data);}
    catch {setPolicyError("Unable to load resource history.");}
  };
  const toggleQuiet = async () => {
    setSaving(true); setPolicyError("");
    try {const {data} = await api.post("/admin/kri/settings", {pause_bulk: settings.pause_bulk, quiet_hours_only: !settings.quiet_hours_only}); setSettings(data);}
    catch {setPolicyError("Unable to save scheduling settings.");}
    finally {setSaving(false);}
  };
  const toggleBulk = async () => {
    setSaving(true); setPolicyError("");
    try { const {data} = await api.post("/admin/kri/settings", {pause_bulk: !settings.pause_bulk}); setSettings(data); }
    catch { setPolicyError("Unable to save resource settings."); }
    finally {setSaving(false);}
  };
  const roles = [
    {id:"web", label:"Main", color:"#3b82f6"},
    {id:"ai", label:"AI", color:"#a78bfa"},
    {id:"media", label:"Media", color:"#14b8a6"}
  ].map(role => {
    const m = role.id === "web" ? snapshot?.local : snapshot?.remote?.find(x => x.role === role.id);
    const age = Date.now() - Date.parse(m?.received_at || "");
    return {...role, m, fresh: !error && !!m && (role.id === "web" || (m.available && age >= 0 && age <= 600000))};
  });
  const metrics = [{label:"CPU", key:"host_cpu_percent"}, {label:"Memory", key:"host_memory_percent"}];
  const pressure = roles.filter(r => r.fresh && (r.m.host_cpu_percent >= 85 || r.m.host_memory_percent >= 80));
  return <div className="rounded-2xl border border-white/10 p-4 space-y-4" data-testid="resource-intelligence">
    <h4 className="font-semibold">KSI Resource Intelligence</h4>
    <div className="flex flex-wrap gap-4 text-xs">{roles.map(r => <span key={r.id}><span style={{color:r.color}}>●</span> {r.label}</span>)}</div>
    {metrics.map(metric => <div key={metric.key} className="space-y-1">
      <div className="text-sm font-medium">{metric.label} {(() => {
        const key = metric.key === "host_cpu_percent" ? "logical_cpus" : "memory_total_bytes";
        if (!roles.every(r => r.fresh && Number.isFinite(r.m[key]) && r.m[key]>0 && Number.isFinite(r.m[metric.key]))) return "· combined unavailable";
        const capacity = roles.reduce((sum,r)=>sum+r.m[key],0);
        return "· reported-host weighted "+(roles.reduce((sum,r)=>sum+r.m[key]*r.m[metric.key],0)/capacity).toFixed(1)+"%";
      })()}</div>
      <div className="flex h-5 gap-1 rounded-lg overflow-hidden">
        {roles.map(r => {
          const v = r.fresh && Number.isFinite(r.m[metric.key]) ? Math.max(0,Math.min(100,r.m[metric.key])) : null;
          return <div key={r.id} className="flex-1 bg-white/10 relative" title={r.label+": "+(v===null?"Unavailable":v.toFixed(1)+"%")}>
            {v!==null && <div className="h-full" style={{background:r.color,width:v+"%"}}/>}
            <span className="absolute inset-0 text-center text-xs leading-5 font-semibold">{v===null?"—":v.toFixed(0)+"%"}</span>
          </div>;
        })}
      </div>
    </div>)}
    <p className="text-xs opacity-70">Each segment represents its own host utilization, not an equal share of total capacity. Missing or sleeping processors are not counted as zero. Weighted totals use reported host capacities, not verified container quotas. Host readings may differ from container limits.</p>
    <p className="text-sm">{pressure.length ? "High resource pressure: "+pressure.map(r=>r.label).join(", ")+". Background backfills use local concurrency throttling." : roles.every(r=>r.fresh && metrics.every(m=>Number.isFinite(r.m[m.key]))) ? "No high pressure detected in recent samples." : "Partial telemetry; resource pressure cannot be fully assessed."}</p>
    <div className="rounded-lg border border-white/10 p-3 text-sm space-y-1">
      <strong>Resource admission policy</strong>
      <div><button className="kv-button" disabled={!settings || saving} onClick={toggleBulk}>{settings?.pause_bulk ? "Resume new bulk jobs" : "Pause new bulk jobs"}</button></div>
      <div><button className="kv-button" disabled={!settings || saving} onClick={toggleQuiet}>{settings?.quiet_hours_only ? "Disable quiet-hour scheduling" : "Enable quiet-hour scheduling"}</button></div>
      <p className="text-xs opacity-70">Optional: admit new distributed jobs during the three lowest-pressure observed UTC hours when enough history exists. May delay bulk work.</p>
      {policyError && <p role="status">{policyError}</p>}
      <p className="text-xs opacity-70">Applies to new distributed claims; active jobs continue at reduced concurrency. Allow up to 15 seconds for policy refresh.</p>
      <p>Database round trip: {!error && Number.isFinite(snapshot?.resource_policy?.db_ms) ? snapshot.resource_policy.db_ms.toFixed(0)+" ms" : "Unavailable"}</p>
      <p>{error || !snapshot?.resource_policy ? "Policy sample unavailable" : snapshot.resource_policy.limited ? snapshot.resource_policy.reason || "Main backend pressure detected" : "Main backend pressure normal"}</p>
      <p className="text-xs opacity-70">Each processor independently defers new bulk jobs under CPU, memory or database latency pressure. Existing backfills reduce concurrency. Database ping is not a query targeting measurement.</p>
    </div>
    <div className="space-y-2">
      <button className="kv-button" onClick={loadHistory}>Analyze resource history</button>
      <button className="kv-button" onClick={inspectDatabase}>Inspect database counters</button>
      <button className="kv-button" disabled={planning} onClick={inspectPlans}>{planning ? "Inspecting…" : "Inspect MongoDB query plans"}</button>
      {plans && <div className="text-xs space-y-1"><p>{plans.scope}</p>{plans.plans.map(p => <p key={p.query}>{p.query}: {p.available === false ? "Unavailable" : `${p.stages.join(", ") || "Unknown stage"} · ${p.indexes.join(", ") || "No index reported"}`}</p>)}</div>}
      {database && <div className="text-xs space-y-1"><p>{database.scope}</p>{database.available && <p>Keys examined: {database.keys_examined} · Documents examined: {database.documents_examined ?? "—"} · Returned: {database.documents_returned}</p>}</div>}
      <p className="text-xs opacity-70">Cost controls: no automatic scaling; idle remote processors are not polled solely for metrics; AI analysis is rate limited. Actual billing is not connected.</p>
      <button className="kv-button" disabled={analyzing} onClick={analyzeAI}>{analyzing ? "Analyzing…" : "Generate AI recommendations"}</button>
      <p className="text-xs opacity-70">Optional Workers AI inference, limited to one request per 15 minutes. Provider usage charges may apply. Recommendations only.</p>
      {analysis && <div className="text-sm whitespace-pre-wrap">{analysis.recommendation}</div>}
      {history && <div className="text-xs space-y-2">
        <p>{history.samples.length} retained samples (up to 288).</p>
        {history.recommendations.map(x=><p key={x}>{x}</p>)}
        {history.observed_quiet_hours.map(x=><p key={x.hour_utc}>{String(x.hour_utc).padStart(2,"0")}:00 UTC — {(100*x.pressure_fraction).toFixed(0)}% samples under pressure ({x.samples} samples)</p>)}
        <p>Observed patterns guide optional quiet-hour scheduling; not an AI forecast.</p>
      </div>}
    </div>
    <p className="text-xs opacity-70">Adaptive rules: limit at 85% CPU, 80% memory or 500 ms database round trip; restore below 70% CPU and memory and 250 ms database round trip. AI recommendations are available on demand.</p>
  </div>;
}

export function InfrastructureHealth() {
  const { user } = useAuth();
  const [snapshot, setSnapshot] = useState(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    if (user?.role !== "admin") return;
    let stopped = false, busy = false;
    const refresh = async () => {
      if (document.visibilityState === "hidden") return;
      if (busy) return;
      busy = true;
      try {
        const { data } = await api.get("/admin/processors");
        if (!stopped) { setSnapshot(data); setError(false); }
      } catch { if (!stopped) setError(true); }
      finally { busy = false; }
    };
    refresh();
    const timer = setInterval(refresh, 30000);
    return () => { stopped = true; clearInterval(timer); };
  }, [user?.role]);
  if (user?.role !== "admin") return null;
  const fmt = (v, suffix = "%") => Number.isFinite(v) ? v.toFixed(1) + suffix : "Unavailable";
  return <section className="space-y-3" data-testid="infrastructure-health">
    <h3 className="font-semibold uppercase tracking-wider text-sm">Infrastructure health</h3>
    <ResourceIntelligence snapshot={snapshot} error={error}/>
    <CpuDiagnostics />
    <p className="text-xs opacity-70">Separate backend resources and job ownership. Remote samples are collected before claims and during active work; idle containers may sleep.</p>
    {error && <p role="status" className="text-sm text-red-400">Refresh failed; readings may be stale.</p>}
    <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
      {["web", "ai", "media"].map(role => {
        const local = role === "web";
        const m = local ? snapshot?.local : snapshot?.remote?.find(x => x.role === role);
        const age = Date.now() - Date.parse(m?.received_at || "");
        const fresh = !error && (local ? !!m : !!m?.available && age >= 0 && age <= 600000);
        const counts = snapshot?.counts?.[role];
        const dispatch = snapshot?.dispatch?.find(entry => entry.role === role);
        return <article key={role} className="rounded-2xl border border-white/10 p-4 space-y-3">
          <h4 className="font-semibold">{local ? "Main Backend" : role === "ai" ? "AI Backend" : "Media Backend"}</h4>
          <p className="text-xs opacity-70">{local ? "Website, accounts and API" : role === "ai" ? "Tagging, naming and descriptions" : "Upscaling and media processing"}</p>
          <p className="text-xs">{fresh ? "Recent telemetry" : m ? "Stale / unavailable telemetry" : "No sample yet"}</p>
          <div className="grid grid-cols-2 gap-3">
            <div><p className="text-xs opacity-70">{local ? "Host CPU" : "Process CPU"}</p><strong>{fresh ? fmt(m?.cpu_percent) : "—"}</strong></div>
            <div><p className="text-xs opacity-70">System memory</p><strong>{fresh ? fmt(local ? m?.memory_percent : m?.system_memory_percent) : "—"}</strong></div>
            <div><p className="text-xs opacity-70">Claimed jobs</p><strong>{counts?.active ?? "—"}</strong></div>
            <div><p className="text-xs opacity-70">Ready jobs</p><strong>{counts?.queued ?? "—"}</strong></div>
            {!local && <div><p className="text-xs opacity-70">Process RAM</p><strong>{fresh && Number.isFinite(m?.memory_rss_bytes) ? fmt(m.memory_rss_bytes / 1048576, " MiB") : "—"}</strong></div>}
            <div><p className="text-xs opacity-70">Completed jobs</p><strong>{counts?.completed ?? "—"}</strong></div>
          </div>
          {dispatch && <p className="text-xs" data-testid={`processor-dispatch-${role}`}>Last dispatch: {dispatch.stage.replaceAll("_", " ")} · {when(dispatch.at)}{dispatch.reason ? ` · ${dispatch.reason.replaceAll("_", " ")}` : ""}{dispatch.http_status ? ` (HTTP ${dispatch.http_status})` : ""}</p>}
          {dispatch?.failures >= 6 && <button type="button" className="kv-button text-xs" onClick={async () => {
            try {
              const { data } = await api.post(`/admin/processors/${role}/retry`);
              if (data.queued) toast.success("Processor wakeup queued");
              else toast.info("Scheduled dispatch will retry");
            } catch { toast.error("Could not restart processor dispatch"); }
          }}>Retry processor dispatch</button>}
          {m?.received_at && <p className="text-xs opacity-70">Last sample: {when(m.received_at)}</p>}
        </article>;
      })}
    </div>
    <p className="text-xs opacity-70">Ready jobs are database dispatch records, not Cloudflare queue depth. Process CPU can exceed 100%; host and process readings cannot be added together. Completed counts cover retained job history.</p>
  </section>;
}

function CpuDiagnostics() {
  const [open, setOpen] = useState(false);
  const [sample, setSample] = useState(null);
  const [history, setHistory] = useState([]);
  const [error, setError] = useState(false);
  useEffect(() => {
    if (!open) return;
    let stopped = false, busy = false;
    const refresh = async () => {
      if (document.visibilityState === "hidden") return;
      if (busy || document.hidden) return;
      busy = true;
      try {
        const { data } = await api.get("/admin/cpu-diagnostics");
        if (!stopped) {
          setSample(data); setError(false);
          setHistory(old => [...old, data].slice(-30));
        }
      } catch { if (!stopped) setError(true); }
      finally { busy = false; }
    };
    refresh();
    const timer = setInterval(refresh, 15000);
    return () => { stopped = true; clearInterval(timer); };
  }, [open]);
  const pct = v => Number.isFinite(v) ? v.toFixed(1) + "%" : "—";
  return <div className="rounded-2xl border border-white/10 p-4 space-y-3">
    <button className="kv-button" onClick={() => setOpen(v => !v)}>{open ? "Close CPU diagnostics" : "Inspect CPU usage"}</button>
    {open && <>
      <p className="text-xs opacity-70">Main backend process tree · sampled every 15 seconds while visible. Process CPU is measured per logical core.</p>
      {error && <p role="status">Refresh failed; last sample may be stale.</p>}
      {!sample && !error && <p role="status">Waiting for first CPU sample…</p>}
      {sample && <>
        <div className="grid grid-cols-3 gap-2 text-sm">
          <div>Host CPU<br/><strong>{pct(sample.host_cpu)}</strong></div>
          <div>Application CPU<br/><strong>{pct(sample.application_cpu)}</strong></div>
          <div>Child CPU<br/><strong>{pct(sample.child_cpu)}</strong></div>
        </div>
        <div className="flex items-end gap-1 h-12" aria-label="Recent host CPU history">
          {history.map((h,i) => <div key={i} title={pct(h.host_cpu)} className="flex-1 bg-blue-500 rounded-t" style={{height: Math.max(1, Math.min(100,h.host_cpu))+"%"}} />)}
        </div>
        <div className="overflow-x-auto"><table className="w-full text-xs text-left">
          <thead><tr><th>Process</th><th>PID</th><th>CPU</th><th>RAM</th></tr></thead>
          <tbody>{sample.processes.map(p => <tr key={p.pid} className="border-t border-white/10"><td className="py-2">{p.name}{p.application ? " (app)" : ""}</td><td>{p.pid}</td><td>{pct(p.cpu_percent)}</td><td>{(p.rss_bytes/1048576).toFixed(1)} MiB</td></tr>)}</tbody>
        </table></div>
        <p className="text-xs opacity-70">Sampled {sample.sampled_processes} processes; top 12 shown. Last sample: {when(sample.sampled_at)}. Other host processes are not included.</p>
      </>}
    </>}
  </div>;
}
