import { useEffect, useRef, useState } from "react";

import { Folder, ChevronRight, Loader2, CheckCircle2, XCircle, Clock, Cloud, Film, Image as ImageIcon, Download, Copy, Ban } from "lucide-react";

const ACTIVE_JOB = ["queued", "running", "cancelling"];
import { toast } from "sonner";
import api, { formatApiError } from "../lib/api";

export default function RemoteImport() {
  const [configured, setConfigured] = useState(null);
  const [editingConnection, setEditingConnection] = useState(false);
  const [connection, setConnection] = useState({protocol:"https",host:"",port:22,username:"",password:"",root:".",host_key:""});
  const [connecting,setConnecting] = useState(false);
  const [fingerprint,setFingerprint] = useState("");
  const [verified,setVerified] = useState(false);
  const [discovering,setDiscovering] = useState(false);
  const discover = async () => {
    setDiscovering(true); setVerified(false); setFingerprint("");
    try {
      const {data} = await api.get("/rapidseedbox/host-key",{params:{host:connection.host,port:Number(connection.port)}});
      setConnection(c=>({...c,host_key:data.host_key})); setFingerprint(data.fingerprint);
    } catch (err) { toast.error(formatApiError(err.response?.data?.detail) || `SSH discovery failed${err.response?.status ? ` (HTTP ${err.response.status})` : ""}`); }
    finally { setDiscovering(false); }
  };
  const connect = async (event) => {
    event.preventDefault();
    if (connection.protocol==="sftp" && (!verified || !fingerprint)) return toast.error("Verify the SSH fingerprint first");
    setConnecting(true);
    try {
      await api.post("/rapidseedbox/connect", {...connection,port:Number(connection.port)});
      setConfigured(true); setEditingConnection(false);
      setPath([{id:null,name:"RapidSeedbox"}]); setNode(null); setSelected(new Set());
      toast.success("RapidSeedbox connected");
    } catch { toast.error("Connection failed. Check credentials and verified SSH host key."); }
    finally { setConnecting(false); setConnection(c=>({...c,password:""})); }
  };
  const [path, setPath] = useState([{ id: null, name: "RapidSeedbox" }]);
  const [node, setNode] = useState(null);
  const [loading, setLoading] = useState(false);
  const [selected, setSelected] = useState(new Set());
  const [tags, setTags] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [jobId, setJobId] = useState(null);
  const [job, setJob] = useState(null);
  const timer = useRef(null);
  const [history, setHistory] = useState([]);
  const [publishing, setPublishing] = useState(false);
  const publishVideos = async () => {
    setPublishing(true);
    try {
      const {data} = await api.get("/rapidseedbox/publish-videos");
      if (!data.count) return toast.info("No private imported videos found");
      if (!window.confirm("Make " + data.count + " of your private RapidSeedbox videos public?")) return;
      const result = await api.post("/rapidseedbox/publish-videos");
      toast.success("Published " + result.data.published + " videos");
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Bulk publishing failed");
    } finally { setPublishing(false); }
  };
  const refreshJobs = () => api.get("/rapidseedbox/jobs").then(({data}) => setHistory(data)).catch(() => {});
  useEffect(() => { refreshJobs(); }, []);
  const [cancellingId, setCancellingId] = useState(null);
  const cancelJob = async (id) => {
    if (!window.confirm("Cancel this import? Files already imported stay in KinkVault.")) return;
    setCancellingId(id);
    try {
      const { data } = await api.post(`/rapidseedbox/jobs/${id}/cancel`);
      toast.success(data.status === "cancelling" ? "Stopping after the files in progress…" : "Import cancelled");
      refreshJobs();
      if (id === jobId) api.get(`/import-jobs/${id}`).then(({ data: j }) => setJob(j)).catch(() => {});
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Couldn't cancel import");
    } finally { setCancellingId(null); }
  };
  const resume = async (id) => { try { await api.post(`/rapidseedbox/jobs/${id}/resume`); setJob(null); setJobId(null); refreshJobs(); setTimeout(() => setJobId(id), 0); } catch { toast.error("Unable to resume job"); } };

  const folderId = path[path.length - 1].id;

  useEffect(() => {
    api.get("/rapidseedbox/status").then(({ data }) => setConfigured(data.configured)).catch(() => setConfigured(false));
  }, []);

  const browse = (fid) => {
    setLoading(true);
    api.get("/rapidseedbox/browse", { params: { folder_id: fid || undefined } })
      .then(({ data }) => setNode(data))
      .catch((err) => toast.error(formatApiError(err.response?.data?.detail) || "Couldn't open folder"))
      .finally(() => setLoading(false));
  };

  useEffect(() => { if (configured) browse(folderId); /* eslint-disable-next-line */ }, [configured, folderId]);

  const openFolder = (f) => { setSelected(new Set()); setPath((p) => [...p, { id: f.id, name: f.name }]); };
  const crumb = (i) => { setSelected(new Set()); setPath((p) => p.slice(0, i + 1)); };

  const toggle = (id) => setSelected((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const files = node?.files || [];
  const allSel = files.length > 0 && files.every((f) => selected.has(f.file_id));
  const toggleAll = () => setSelected(allSel ? new Set() : new Set(files.map((f) => f.file_id)));

  const doImport = async (overrideItems) => {
    if (submitting) return;
    const chosen = overrideItems || files.filter((f) => selected.has(f.file_id)).map((f) => ({ file_id: f.file_id, name: f.name, media_type: f.media_type, size: f.size, type: "file" }));
    if (!chosen.length) return toast.error("Select at least one file");
    setSubmitting(true);
    try {
      const { data } = await api.post("/rapidseedbox/import", { items: chosen, tags, private: false });
      toast.success(`Importing ${data.queued} file${data.queued === 1 ? "" : "s"} from RapidSeedbox…`);
      setJobId(data.job_id);
      setJob(null);
      setSelected(new Set());
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Import failed");
    } finally {
      setSubmitting(false);
    }
  };

  const importFolder = (f) => {
    if (!window.confirm(`Import every photo & video inside "${f.name}" (including subfolders)?`)) return;
    doImport([{ type: "folder", folder_id: f.id, name: f.name }]);
  };
  const importWholeCurrent = () => {
    if (!window.confirm("Import every photo & video in this entire folder, including all subfolders?")) return;
    doImport([{ type: "folder", folder_id: folderId, name: path[path.length - 1].name }]);
  };

  useEffect(() => {
    if (!jobId) return;
    const poll = () => api.get(`/import-jobs/${jobId}`).then(({ data }) => {
      setJob(data);
      if (["completed", "cancelled", "failed"].includes(data.status)) { clearInterval(timer.current); refreshJobs(); }
    }).catch(() => {});
    poll();
    timer.current = setInterval(poll, 1500);
    return () => clearInterval(timer.current);
  }, [jobId]);

  if (configured === false || editingConnection) {
    return <div className="kv-create-redesign kv-remote-import max-w-xl mx-auto px-5 py-8">
      <h1 className="text-2xl font-heading text-white mb-4">Connect RapidSeedbox</h1>
      <form onSubmit={connect} className="space-y-4">
        <label className="block">Connection method<select className="block w-full bg-[#141414] rounded-xl p-3" value={connection.protocol} onChange={e=>{setConnection(c=>({...c,protocol:e.target.value,host:"",host_key:""}));setVerified(false);setFingerprint("");}}><option value="https">HTTPS Downloads</option><option value="sftp">SFTP / SSH</option></select></label>
        { [["host",connection.protocol==="https"?"HTTPS Downloads URL":"Server IP address or hostname","text"],["port","SFTP port","number"],["username","Username","text"],["password","Password","password"],["root","Download directory","text"]].filter(([key])=>connection.protocol==="sftp" || !["port","root"].includes(key)).map(([key,label,type])=>
          <label key={key} className="block text-sm text-white">{label}
            <input required type={type} autoComplete={key==="password"?"new-password":"off"} value={connection[key]} onChange={e=>{setConnection(c=>({...c,[key]:e.target.value})); if(key==="host"||key==="port"){setVerified(false);setFingerprint("");}}} className="block w-full mt-1 bg-[#141414] border border-white/10 rounded-xl px-3 py-2"/>
          </label>) }
        {connection.protocol==="sftp" && <button type="button" disabled={discovering || !connection.host} onClick={discover} className="w-full border border-white/20 rounded-xl py-2">{discovering?"Retrieving…":"Retrieve SSH host key"}</button>}
        {connection.protocol==="sftp" && fingerprint && <div className="space-y-2 text-sm"><p className="break-all font-mono">{fingerprint}</p><p>Compare this fingerprint with the one provided by RapidSeedbox support before continuing.</p><label className="flex gap-2"><input type="checkbox" checked={verified} onChange={e=>setVerified(e.target.checked)}/> I verified this fingerprint independently.</label></div>}
        <button disabled={connecting || (connection.protocol==="sftp" && (!verified || discovering))} className="w-full bg-[#0066FF] rounded-xl py-3 text-white disabled:opacity-50">{connecting?"Testing connection…":"Test connection & save"}</button>
        {configured && <button type="button" onClick={()=>setEditingConnection(false)}>Cancel</button>}
      </form>
    </div>;
  }

  const done = job ? job.done + job.failed : 0;
  const pct = job && job.total ? Math.round((done / job.total) * 100) : 0;

  return (
    <div className="kv-create-redesign kv-remote-import max-w-4xl mx-auto px-4 sm:px-6 py-6 sm:py-10" data-testid="rapidseedbox-import-page">
      <h1 className="font-heading text-2xl sm:text-3xl text-white flex items-center gap-2"><Cloud size={24} className="text-[var(--kv-link)]" /> RapidSeedbox import</h1>
      <p className="text-[#A1A1AA] text-sm mt-2 mb-6">Browse your RapidSeedbox cloud and pull photos &amp; videos straight into your archive with live progress.</p>

      <button onClick={()=>setEditingConnection(true)} className="mb-4 text-sm text-[var(--kv-link)]">Connection settings</button>
      <button onClick={publishVideos} disabled={publishing} className="block mb-4 px-4 py-2 rounded-xl border border-white/20 text-sm text-white disabled:opacity-50">{publishing ? "Checking videos…" : "Publish All Imported Videos"}</button>
      {history.length > 0 && <div className="kv-remote-history mb-4 space-y-2" data-testid="rapidseedbox-history">{history.map(h => {
        const active = ACTIVE_JOB.includes(h.status);
        return <div key={h.job_id} className="p-3 rounded-xl border border-white/10 bg-[#0B0B0D] text-sm">
          <button onClick={() => setJobId(h.job_id)} className="w-full text-left min-w-0">
            <span className="flex items-center gap-2 text-white min-w-0"><Folder size={14} className="shrink-0 text-[var(--kv-link)]" /><span className="truncate" title={h.target_name}>{h.target_name || "RapidSeedbox import"}</span></span>
            <span className="block mt-1 font-mono text-xs text-[#A1A1AA]">{h.status} · {h.done}/{h.total}{h.skipped_duplicates ? ` · ${h.skipped_duplicates} duplicate${h.skipped_duplicates === 1 ? "" : "s"} skipped` : ""}{h.failed ? ` · ${h.failed} failed` : ""}</span>
            {active && h.current_file && <span className="block mt-1 text-xs text-[#f0a020] truncate" title={h.current_file}>Uploading: {h.current_file}</span>}
          </button>
          <div className="flex gap-2 mt-2">
            {active && h.status !== "cancelling" && <button onClick={() => cancelJob(h.job_id)} disabled={cancellingId === h.job_id} data-testid={`rapidseedbox-cancel-${h.job_id}`} className="min-h-[44px] px-4 rounded-xl border border-[#FF2A5F]/50 text-[#FF2A5F] disabled:opacity-50">{cancellingId === h.job_id ? "Cancelling…" : "Cancel"}</button>}
            {!active && h.done < h.total && <button onClick={() => resume(h.job_id)} className="min-h-[44px] px-4 rounded-xl border border-white/20 text-[var(--kv-link)]">Resume</button>}
          </div>
        </div>;
      })}</div>}
      {jobId && job && (
        <div className="kv-remote-job mb-6 p-4 rounded-2xl border border-white/10 bg-[#0B0B0D]" data-testid="rapidseedbox-job">
          <div className="flex items-center justify-between mb-2">
            <span className="font-mono text-xs text-white uppercase tracking-wider">{job.status === "completed" ? "Import complete" : job.status === "cancelled" ? "Cancelled" : job.status === "cancelling" ? "Cancelling…" : "Importing from RapidSeedbox…"}</span>
            <span className="font-mono text-xs text-[#A1A1AA]" data-testid="rapidseedbox-job-count">{done}/{job.total}{job.failed ? ` · ${job.failed} failed` : ""}</span>
          </div>
          {job.target_name && <p className="text-sm text-white truncate mb-1" title={job.target_name}><Folder size={14} className="inline mr-1 text-[var(--kv-link)]" />{job.target_name}</p>}
          {ACTIVE_JOB.includes(job.status) && job.current_file && <p className="text-xs text-[#f0a020] truncate mb-1" data-testid="rapidseedbox-current-file" title={job.current_file}>Uploading: {job.current_file}</p>}
          {job.skipped_duplicates > 0 && <p className="text-xs text-[#A1A1AA] mb-2" data-testid="rapidseedbox-duplicates">{job.skipped_duplicates} duplicate{job.skipped_duplicates === 1 ? "" : "s"} skipped (already in KinkVault)</p>}
          {ACTIVE_JOB.includes(job.status) && job.status !== "cancelling" && <button onClick={() => cancelJob(jobId)} disabled={cancellingId === jobId} data-testid="rapidseedbox-cancel" className="mb-3 min-h-[44px] w-full sm:w-auto px-4 rounded-xl border border-[#FF2A5F]/50 text-[#FF2A5F] text-sm disabled:opacity-50">{cancellingId === jobId ? "Cancelling…" : "Cancel import"}</button>}
          <div className="h-2 bg-[#1C1C1F] rounded-full overflow-hidden"><div className="h-full bg-[#0066FF] transition-all" style={{ width: `${pct}%` }} /></div>
          <div className="mt-3 max-h-60 overflow-auto space-y-1">
            {(job.items || []).map((it, i) => (
              <div key={i} className="flex items-center gap-2 text-xs">
                {it.status === "done" && it.duplicate ? <Copy size={14} className="text-[#A1A1AA] shrink-0" />
                  : it.status === "done" ? <CheckCircle2 size={14} className="text-[#3fb950] shrink-0" />
                  : it.status === "cancelled" ? <Ban size={14} className="text-[#52525B] shrink-0" />
                  : it.status === "failed" ? <XCircle size={14} className="text-[#FF2A5F] shrink-0" />
                  : it.status === "downloading" || it.status === "processing" ? <Loader2 size={14} className="animate-spin text-[#f0a020] shrink-0" />
                  : <Clock size={14} className="text-[#52525B] shrink-0" />}
                <span className={`truncate ${it.status === "done" ? "text-white" : it.status === "failed" ? "text-[#e57373]" : it.status.includes("load") || it.status === "processing" ? "text-white" : "text-[#52525B]"}`}>{it.title}</span>
                {it.status === "downloading" && typeof it.pct === "number" && (
                  <span className="ml-auto shrink-0 flex items-center gap-1.5" data-testid={`rapidseedbox-pct-${i}`}>
                    <span className="w-16 h-1 bg-[#1C1C1F] rounded-full overflow-hidden hidden sm:block"><span className="block h-full bg-[#f0a020]" style={{ width: `${it.pct}%` }} /></span>
                    <span className="font-mono text-[9px] text-[#f0a020] tabular-nums">{it.pct}%</span>
                  </span>
                )}
                {it.duplicate && <span className="ml-auto shrink-0 font-mono text-[9px] text-[#A1A1AA]">duplicate · skipped</span>}
                {it.status === "cancelled" && <span className="ml-auto shrink-0 font-mono text-[9px] text-[#52525B]">cancelled</span>}
                {it.status === "processing" && <span className="ml-auto shrink-0 font-mono text-[9px] text-[#f0a020]">processing…</span>}
                {it.status === "failed" && it.error && <span className="text-[#e57373]/60 font-mono text-[9px] truncate ml-auto shrink-0 max-w-[40%]" title={it.error}>{it.error}</span>}
              </div>
            ))}
          </div>
          {["completed", "cancelled"].includes(job.status) && (
            <button onClick={() => { setJobId(null); setJob(null); browse(folderId); }} data-testid="rapidseedbox-import-more" className="mt-3 text-xs text-[var(--kv-link)] hover:underline">Import more</button>
          )}
        </div>
      )}

      {/* breadcrumb */}
      <div className="flex items-center flex-wrap gap-1 mb-3 text-sm" data-testid="rapidseedbox-breadcrumb">
        {path.map((p, i) => (
          <span key={i} className="flex items-center gap-1">
            {i > 0 && <ChevronRight size={14} className="text-[#52525B]" />}
            <button onClick={() => crumb(i)} className={`${i === path.length - 1 ? "text-white" : "text-[#A1A1AA] hover:text-white"}`}>{p.name}</button>
          </span>
        ))}
      </div>

      <div className="rounded-2xl border border-white/10 bg-[#0B0B0D] overflow-hidden">
        {loading ? (
          <div className="py-16 flex justify-center"><Loader2 className="animate-spin text-[#0066FF]" /></div>
        ) : (
          <div className="divide-y divide-white/[0.05]">
            {(node?.folders || []).map((f) => (
              <div key={f.id} className="flex items-center gap-2 px-4 py-3 hover:bg-white/[0.03]">
                <button onClick={() => openFolder(f)} data-testid={`rapidseedbox-folder-${f.id}`} className="flex items-center gap-3 text-left flex-1 min-w-0">
                  <Folder size={18} className="text-[var(--kv-link)] shrink-0" />
                  <span className="text-white text-sm truncate flex-1">{f.name}</span>
                </button>
                <button onClick={() => importFolder(f)} disabled={submitting} data-testid={`rapidseedbox-import-folder-${f.id}`} title="Import this whole folder (incl. subfolders)" className="shrink-0 flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[rgb(106_168_255_/_0.40)] text-[var(--kv-link)] text-[10px] font-mono uppercase tracking-wider hover:bg-[rgb(0_102_255_/_0.10)]">
                  <Download size={12} /> All
                </button>
                <ChevronRight size={16} className="text-[#52525B] shrink-0" />
              </div>
            ))}
            {(node?.folders?.length || 0) > 0 && (
              <button onClick={importWholeCurrent} disabled={submitting} data-testid="rapidseedbox-import-whole-folder" className="w-full flex items-center justify-center gap-2 px-4 py-3 text-[11px] font-mono uppercase tracking-wider text-[var(--kv-link)] hover:bg-[rgb(0_102_255_/_0.05)] border-b border-white/[0.05]">
                <Download size={13} /> Import this entire folder &amp; all subfolders
              </button>
            )}
            {files.length > 0 && (
              <div className="flex items-center justify-between px-4 py-2 bg-white/[0.02]">
                <button onClick={toggleAll} data-testid="rapidseedbox-select-all" className="font-mono text-[10px] uppercase tracking-wider text-[var(--kv-link)]">{allSel ? "Deselect all" : "Select all"}</button>
                <span className="font-mono text-[10px] text-[#52525B]">{selected.size} selected</span>
              </div>
            )}
            {files.map((f) => (
              <label key={f.file_id} data-testid={`rapidseedbox-file-${f.file_id}`} className="flex items-center gap-3 px-4 py-3 hover:bg-white/[0.03] cursor-pointer">
                <input type="checkbox" checked={selected.has(f.file_id)} onChange={() => toggle(f.file_id)} className="accent-[var(--kv-link)]" />
                {f.media_type === "video" ? <Film size={18} className="text-[#A855F7] shrink-0" /> : <ImageIcon size={18} className="text-[#31A24C] shrink-0" />}
                <span className="text-white text-sm truncate flex-1">{f.name}</span>
                {f.size ? <span className="font-mono text-[10px] text-[#52525B]">{(f.size / 1048576).toFixed(1)} MB</span> : null}
              </label>
            ))}
            {!loading && (node?.folders?.length || 0) === 0 && files.length === 0 && (
              <div className="py-16 text-center text-[#52525B] text-sm" data-testid="rapidseedbox-empty">This folder has no photos or videos.</div>
            )}
          </div>
        )}
      </div>

      {files.length > 0 && (
        <div className="mt-5 flex flex-col sm:flex-row sm:items-center gap-3" data-testid="rapidseedbox-import-bar">
          <input value={tags} onChange={(e) => setTags(e.target.value)} placeholder="Add tags (comma separated)…" data-testid="rapidseedbox-tags" className="flex-1 bg-[#141414] border border-white/10 rounded-xl px-3 py-2 text-sm text-white placeholder:text-[#52525B]" />
          <button onClick={() => doImport()} disabled={submitting || selected.size === 0} data-testid="rapidseedbox-import-btn" className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-[#0066FF] text-white font-semibold disabled:opacity-40">
            {submitting ? <Loader2 size={15} className="animate-spin" /> : <Download size={15} />} Import {selected.size || ""}
          </button>
        </div>
      )}
    </div>
  );
}
