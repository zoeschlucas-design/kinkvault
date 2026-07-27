import { useEffect, useState, useCallback } from "react";
import { Link } from "react-router-dom";
import api, { mediaSrc, formatApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import {
  Trash2, Users, Film, ImageIcon, MessageCircle, Layers, Loader2, Shield, ShieldCheck,
  Star, EyeOff, Eye, Lock, LockOpen, Search, UserX, UserCheck, Crown, Ban, Hammer, Sparkles, Type, Files, CheckSquare, Square, RefreshCw,
  AlertTriangle, ExternalLink, Moon,
} from "lucide-react";
import { toast } from "sonner";
import { Switch } from "../components/ui/switch";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../components/ui/dialog";

const TABS = [
  { id: "overview", label: "Overview", icon: Layers },
  { id: "content", label: "Content", icon: Film },
  { id: "duplicates", label: "Duplicates", icon: Files },
  { id: "members", label: "Members", icon: Users },
];

export default function Admin() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const [tab, setTab] = useState("overview");
  const [stats, setStats] = useState(null);

  useEffect(() => { api.get("/admin/stats").then(({ data }) => setStats(data)).catch(() => {}); }, []);

  return (
    <div className="max-w-[1600px] mx-auto px-4 sm:px-6 lg:px-8 pt-20 pb-12">
      <div className="flex items-center gap-3 mb-1">
        <Shield className="text-[#1877F2]" size={28} />
        <h1 className="font-heading text-4xl uppercase tracking-tighter text-white">{isAdmin ? "Admin" : "Mod"} <span className="text-[#1877F2]">Control</span></h1>
      </div>
      <p className="text-[#B0B3B8] text-sm mb-8">{isAdmin ? "Full platform control & moderation." : "Content moderation tools."}</p>

      <div className="flex items-center gap-2 mb-8 border-b border-[#393A3D]">
        {TABS.map((t) => (
          <button key={t.id} data-testid={`admin-tab-${t.id}`} onClick={() => setTab(t.id)}
            className={`flex items-center gap-2 px-5 py-3 font-heading uppercase tracking-widest text-sm transition-colors border-b-2 -mb-px ${
              tab === t.id ? "text-white border-[#1877F2]" : "text-[#8A8D91] border-transparent hover:text-[#B0B3B8]"
            }`}>
            <t.icon size={15} /> {t.label}
          </button>
        ))}
      </div>

      {tab === "overview" && <Overview stats={stats} />}
      {tab === "content" && <Content />}
      {tab === "duplicates" && <Duplicates />}
      {tab === "members" && <Members isAdmin={isAdmin} currentUserId={user?.id} />}
    </div>
  );
}

function Overview({ stats }) {
  if (!stats) return <div className="flex justify-center py-20"><Loader2 className="animate-spin text-[#1877F2]" size={28} /></div>;
  const cards = [
    { label: "Users", value: stats.users, icon: Users },
    { label: "Admins", value: stats.admins, icon: Crown },
    { label: "Moderators", value: stats.moderators, icon: ShieldCheck },
    { label: "Banned", value: stats.banned, icon: Ban },
    { label: "Media", value: stats.media, icon: Layers },
    { label: "Videos", value: stats.videos, icon: Film },
    { label: "Photos", value: stats.images, icon: ImageIcon },
    { label: "Featured", value: stats.featured, icon: Star },
    { label: "Hidden", value: stats.hidden, icon: EyeOff },
    { label: "Comments", value: stats.comments, icon: MessageCircle },
  ];
  return (
    <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
      {cards.map((c) => (
        <div key={c.label} data-testid={`stat-${c.label.toLowerCase()}`} className="border border-[#393A3D] bg-[#242526] p-5">
          <c.icon className="text-[#1877F2] mb-3" size={20} />
          <p className="font-heading text-4xl text-white leading-none">{c.value ?? 0}</p>
          <p className="font-mono text-[10px] text-[#8A8D91] uppercase tracking-wider mt-1">{c.label}</p>
        </div>
      ))}
    </div>
  );
}

function Content() {
  const [media, setMedia] = useState([]);
  const [loading, setLoading] = useState(true);
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState("all");
  const [missing, setMissing] = useState(0);
  const [backfilling, setBackfilling] = useState(false);
  const [aiMissing, setAiMissing] = useState(0);
  const [aiBackfilling, setAiBackfilling] = useState(false);
  const [genericTitles, setGenericTitles] = useState(0);
  const [titleBackfilling, setTitleBackfilling] = useState(false);
  const [jobProgress, setJobProgress] = useState({ thumbs: null, ai: null, titles: null }); // {total, processed, failed}
  const [overnight, setOvernight] = useState(false);
  const [skippedItems, setSkippedItems] = useState({}); // {kind: [{id,title,media_type}]}
  const [skipModal, setSkipModal] = useState(null); // kind whose skipped list is open

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await api.get("/admin/media", { params: { q, filter, limit: 200 } });
      setMedia(data);
    } finally { setLoading(false); }
  }, [q, filter]);

  const loadMissing = useCallback(() => {
    api.get("/admin/thumbnails-missing").then(({ data }) => setMissing(data.missing)).catch(() => {});
    api.get("/admin/ai-missing").then(({ data }) => setAiMissing(data.missing)).catch(() => {});
    api.get("/admin/generic-titles-count").then(({ data }) => setGenericTitles(data.missing)).catch(() => {});
  }, []);

  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);
  useEffect(() => { loadMissing(); }, [loadMissing]);

  // Poll the server-side job doc for accurate live progress (no guessing).
  // Tolerant of transient network/Cloudflare hiccups — the job keeps running on
  // the server regardless, so a failed poll just retries.
  const pollJob = (jobId, kind, setActive, label) => {
    let fails = 0;
    const iv = setInterval(async () => {
      try {
        const { data } = await api.get(`/admin/backfill-status/${jobId}`);
        fails = 0;
        setJobProgress((p) => ({ ...p, [kind]: { total: data.total, processed: data.processed, failed: data.failed } }));
        if (data.status === "done") {
          clearInterval(iv);
          setActive(false);
          loadMissing();
          load();
          const ok = data.processed - data.failed;
          if (data.failed > 0) {
            setSkippedItems((s) => ({ ...s, [kind]: data.skipped || [] }));
            toast.info(`${label}: ${ok} done · ${data.failed} skipped — click "View skipped" to see which.`);
          } else {
            setSkippedItems((s) => ({ ...s, [kind]: [] }));
            toast.success(`${label} complete ✓ — ${ok} processed`);
          }
          setTimeout(() => setJobProgress((p) => ({ ...p, [kind]: null })), 2500);
        }
      } catch {
        fails += 1;
        // don't give up on a brief hiccup — the job is still running server-side
        if (fails >= 8) { clearInterval(iv); setActive(false); }
      }
    }, 4000);
  };

  const startJob = async (endpoint, kind, setActive, label, noneMsg) => {
    setActive(true);
    setSkippedItems((s) => ({ ...s, [kind]: [] }));
    setJobProgress((p) => ({ ...p, [kind]: { total: 0, processed: 0, failed: 0 } }));
    try {
      const url = overnight ? `${endpoint}?pace=1` : endpoint;
      const { data } = await api.post(url);
      if (data.queued === 0) {
        toast.info(noneMsg);
        setActive(false);
        setJobProgress((p) => ({ ...p, [kind]: null }));
        return;
      }
      toast.success(`${label}: processing ${data.queued} item(s) in the background${overnight ? " (overnight mode — slow & steady)" : ""}…`);
      setJobProgress((p) => ({ ...p, [kind]: { total: data.queued, processed: 0, failed: 0 } }));
      pollJob(data.job_id, kind, setActive, label);
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail));
      setActive(false);
      setJobProgress((p) => ({ ...p, [kind]: null }));
    }
  };

  const backfill = () => startJob("/admin/backfill-thumbnails", "thumbs", setBackfilling, "Thumbnails", "All media already have thumbnails ✓");
  const backfillAi = () => startJob("/admin/backfill-ai", "ai", setAiBackfilling, "AI tagging", "Everything's already AI-analyzed ✓");
  const backfillTitles = () => startJob("/admin/backfill-titles", "titles", setTitleBackfilling, "AI names", "No generic filenames found — all titled ✓");

  const act = async (id, fn) => {
    try { await fn(); } catch (err) { toast.error(formatApiError(err.response?.data?.detail)); }
  };
  const patch = (id, changes) => setMedia((m) => m.map((x) => (x.id === id ? { ...x, ...changes } : x)));

  const feature = (m) => act(m.id, async () => { await api.post(`/admin/media/${m.id}/feature`, { value: !m.featured }); patch(m.id, { featured: !m.featured }); toast.success(!m.featured ? "Featured" : "Unfeatured"); });
  const hide = (m) => act(m.id, async () => { await api.post(`/admin/media/${m.id}/hide`, { value: !m.hidden }); patch(m.id, { hidden: !m.hidden }); toast.success(!m.hidden ? "Hidden" : "Unhidden"); });
  const lock = (m) => act(m.id, async () => { await api.post(`/admin/media/${m.id}/lock-comments`, { value: !m.comments_locked }); patch(m.id, { comments_locked: !m.comments_locked }); toast.success(!m.comments_locked ? "Comments locked" : "Comments unlocked"); });
  const remove = (m) => { if (!window.confirm("Remove this content?")) return; act(m.id, async () => { await api.delete(`/media/${m.id}`); setMedia((x) => x.filter((i) => i.id !== m.id)); toast.success("Removed"); }); };

  const [purgingSkipped, setPurgingSkipped] = useState(false);
  const deleteAllSkipped = async (kind) => {
    const ids = (skippedItems[kind] || []).map((it) => it.id);
    if (ids.length === 0) return;
    if (!window.confirm(`Permanently remove all ${ids.length} skipped/corrupt file${ids.length === 1 ? "" : "s"}? This cannot be undone.`)) return;
    setPurgingSkipped(true);
    try {
      const { data } = await api.post("/admin/delete-media", { ids });
      const gone = new Set(ids);
      setMedia((x) => x.filter((i) => !gone.has(i.id)));
      setSkippedItems((s) => ({ ...s, [kind]: [] }));
      setSkipModal(null);
      toast.success(`Removed ${data.deleted} skipped file${data.deleted === 1 ? "" : "s"}`);
      load();
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Couldn't remove files");
    } finally {
      setPurgingSkipped(false);
    }
  };

  const FILTERS = [["all", "All"], ["image", "Photos"], ["video", "Videos"], ["featured", "Featured"], ["hidden", "Hidden"]];
  const KIND_LABELS = { ai: "AI tags", titles: "AI names", thumbs: "Thumbnails" };

  return (
    <div>
      <BackfillProgress
        jobs={[
          { key: "ai", active: aiBackfilling, prog: jobProgress.ai, label: "AI tagging", color: "#7c3aed" },
          { key: "titles", active: titleBackfilling, prog: jobProgress.titles, label: "AI names", color: "#0ea5e9" },
          { key: "thumbs", active: backfilling, prog: jobProgress.thumbs, label: "Thumbnails", color: "#1877F2" },
        ].filter((j) => j.active)}
      />
      <div className="flex flex-wrap items-center gap-3 mb-5">
        <div className="relative flex-1 min-w-[200px] max-w-md">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-[#8A8D91]" size={15} />
          <input data-testid="admin-content-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search title, author, tag…" className="w-full bg-[#3A3B3C] border border-[#393A3D] text-white text-sm pl-9 pr-3 py-2 focus:outline-none focus:border-[#1877F2] rounded-none font-mono" />
        </div>
        <div className="flex gap-1 flex-wrap">
          {FILTERS.map(([f, l]) => (
            <button key={f} data-testid={`admin-filter-${f}`} onClick={() => setFilter(f)} className={`px-3 py-2 font-mono text-[10px] uppercase tracking-wider border transition-colors ${filter === f ? "bg-white text-black border-white" : "border-[#393A3D] text-[#B0B3B8] hover:text-white"}`}>{l}</button>
          ))}
        </div>
        <label
          data-testid="overnight-toggle-label"
          title="Process slowly, one file at a time with pacing, to completely avoid Cloudflare/rate-limit throttling. Best for very large batches (leave it running)."
          className="flex items-center gap-2 px-3 py-2 border border-[#4E4F50] text-[10px] font-mono uppercase tracking-wider text-[#B0B3B8] cursor-pointer select-none rounded-none"
        >
          <Moon size={13} className={overnight ? "text-[#0ea5e9]" : "text-[#8A8D91]"} />
          Overnight
          <Switch data-testid="overnight-toggle" checked={overnight} onCheckedChange={setOvernight} />
        </label>
        <button
          data-testid="generate-thumbnails-btn"
          onClick={backfill}
          disabled={backfilling}
          title="Generate thumbnails for media missing one (e.g. older videos)"
          className="flex items-center gap-2 px-3 py-2 font-heading uppercase tracking-widest text-[10px] border border-[#1877F2] text-[#1877F2] hover:bg-[#1877F2] hover:text-white transition-colors disabled:opacity-50"
        >
          {backfilling ? <Loader2 size={13} className="animate-spin" /> : <ImageIcon size={13} />}
          {backfilling ? `Processing…${jobProgress.thumbs ? ` (${jobProgress.thumbs.processed}/${jobProgress.thumbs.total})` : ""}` : `Generate Thumbnails${missing > 0 ? ` (${missing})` : ""}`}
        </button>
        <button
          data-testid="generate-ai-btn"
          onClick={backfillAi}
          disabled={aiBackfilling}
          title="Run AI auto-tagging + categorization on media that hasn't been analyzed"
          className="flex items-center gap-2 px-3 py-2 font-heading uppercase tracking-widest text-[10px] border border-[#7c3aed] text-[#a78bfa] hover:bg-[#7c3aed] hover:text-white transition-colors disabled:opacity-50"
        >
          {aiBackfilling ? <Loader2 size={13} className="animate-spin" /> : <Sparkles size={13} />}
          {aiBackfilling ? `Analyzing…${jobProgress.ai ? ` (${jobProgress.ai.processed}/${jobProgress.ai.total})` : ""}` : `Generate AI Tags${aiMissing > 0 ? ` (${aiMissing})` : ""}`}
        </button>
        <button
          data-testid="generate-ai-names-btn"
          onClick={backfillTitles}
          disabled={titleBackfilling}
          title="Generate AI titles for files with generic / system-given names (IMG_1234, VID_0001, DSC…, 'Imported media', etc.)"
          className="flex items-center gap-2 px-3 py-2 font-heading uppercase tracking-widest text-[10px] border border-[#0ea5e9] text-[#7dd3fc] hover:bg-[#0ea5e9] hover:text-white transition-colors disabled:opacity-50"
        >
          {titleBackfilling ? <Loader2 size={13} className="animate-spin" /> : <Type size={13} />}
          {titleBackfilling ? `Naming…${jobProgress.titles ? ` (${jobProgress.titles.processed}/${jobProgress.titles.total})` : ""}` : `Generate AI Names${genericTitles > 0 ? ` (${genericTitles})` : ""}`}
        </button>
      </div>

      {["ai", "titles", "thumbs"].some((k) => skippedItems[k]?.length) && (
        <div className="flex flex-wrap items-center gap-3 mb-5 -mt-1" data-testid="skipped-bar">
          {["ai", "titles", "thumbs"].filter((k) => skippedItems[k]?.length).map((k) => (
            <button
              key={k}
              data-testid={`view-skipped-${k}`}
              onClick={() => setSkipModal(k)}
              className="flex items-center gap-2 px-3 py-2 border border-[#F1A817] text-[#F1A817] hover:bg-[#F1A817]/10 transition-colors text-[10px] font-mono uppercase tracking-wider"
            >
              <AlertTriangle size={13} /> {KIND_LABELS[k]}: {skippedItems[k].length} skipped — view
            </button>
          ))}
        </div>
      )}

      <Dialog open={!!skipModal} onOpenChange={(o) => !o && setSkipModal(null)}>
        <DialogContent className="bg-[#242526] border-[#393A3D] text-[#E4E6EB] max-w-lg" data-testid="skipped-modal">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <AlertTriangle size={18} className="text-[#F1A817]" /> Skipped files{skipModal ? ` — ${KIND_LABELS[skipModal]}` : ""}
            </DialogTitle>
          </DialogHeader>
          <p className="text-[#B0B3B8] text-sm">
            These files couldn't be processed — usually a corrupt upload or a format that can't be read.
            Open one to review or re-upload it. Re-running the job will retry them automatically.
          </p>
          <div className="max-h-[52vh] overflow-y-auto custom-scrollbar divide-y divide-[#393A3D] -mx-1 px-1">
            {(skippedItems[skipModal] || []).map((it) => (
              <div key={it.id} className="flex items-center justify-between gap-3 py-2.5" data-testid={`skipped-item-${it.id}`}>
                <div className="min-w-0">
                  <p className="text-sm text-[#E4E6EB] truncate">{it.title || "Untitled"}</p>
                  <p className="text-[11px] text-[#8A8D91] font-mono truncate">{it.media_type} · {it.id}</p>
                </div>
                <Link to={`/media/${it.id}`} target="_blank" rel="noreferrer" className="shrink-0 flex items-center gap-1 text-[#4599FF] text-xs hover:underline">
                  <ExternalLink size={13} /> Open
                </Link>
              </div>
            ))}
          </div>
          {(skippedItems[skipModal] || []).length > 0 && (
            <div className="flex items-center justify-between gap-3 pt-3 border-t border-[#393A3D]">
              <span className="text-[11px] text-[#8A8D91]">{(skippedItems[skipModal] || []).length} file{(skippedItems[skipModal] || []).length === 1 ? "" : "s"} couldn't be processed</span>
              <button
                data-testid="delete-all-skipped-btn"
                onClick={() => deleteAllSkipped(skipModal)}
                disabled={purgingSkipped}
                className="flex items-center gap-2 bg-[#E60023] hover:bg-[#ff1a3d] disabled:opacity-50 text-white text-xs font-semibold px-4 py-2 rounded-md transition-colors"
              >
                {purgingSkipped ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />} Remove all skipped files
              </button>
            </div>
          )}
        </DialogContent>
      </Dialog>

      {loading ? (
        <div className="flex justify-center py-20"><Loader2 className="animate-spin text-[#1877F2]" size={28} /></div>
      ) : media.length === 0 ? (
        <p className="text-[#8A8D91] font-mono text-sm py-10 text-center">No media found.</p>
      ) : (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3" data-testid="admin-media-grid">
          {media.map((m) => (
            <div key={m.id} className={`border bg-[#242526] ${m.hidden ? "border-[#553300] opacity-70" : m.featured ? "border-[#1877F2]" : "border-[#393A3D]"}`}>
              <Link to={`/media/${m.id}`} className="block relative">
                {m.media_type === "video" ? <video src={mediaSrc(m.url)} poster={m.thumb_url ? mediaSrc(m.thumb_url) : undefined} preload="none" className="w-full h-36 object-cover bg-[#242526]" muted /> : <img src={mediaSrc(m.thumb_url || m.url)} alt={m.title} className="w-full h-36 object-cover bg-[#242526]" />}
                <div className="absolute top-1 left-1 flex gap-1">
                  {m.featured && <span className="bg-[#1877F2] text-white p-1"><Star size={11} fill="white" /></span>}
                  {m.hidden && <span className="bg-[#553300] text-white p-1"><EyeOff size={11} /></span>}
                  {m.comments_locked && <span className="bg-black/70 text-white p-1"><Lock size={11} /></span>}
                </div>
              </Link>
              <div className="p-2">
                <p className="text-white text-xs font-semibold line-clamp-1">{m.title}</p>
                <Link to={`/u/${m.author_username}`} className="font-mono text-[9px] text-[#8A8D91] hover:text-[#1877F2]">@{m.author_username}</Link>
              </div>
              <div className="grid grid-cols-4 border-t border-[#393A3D]">
                <button data-testid={`admin-feature-${m.id}`} onClick={() => feature(m)} title="Feature" className={`flex items-center justify-center py-2 hover:bg-[#393A3D] transition-colors ${m.featured ? "text-[#1877F2]" : "text-[#8A8D91]"}`}><Star size={14} /></button>
                <button data-testid={`admin-hide-${m.id}`} onClick={() => hide(m)} title="Hide/Show" className={`flex items-center justify-center py-2 hover:bg-[#393A3D] transition-colors ${m.hidden ? "text-[#FFB300]" : "text-[#8A8D91]"}`}>{m.hidden ? <EyeOff size={14} /> : <Eye size={14} />}</button>
                <button data-testid={`admin-lock-${m.id}`} onClick={() => lock(m)} title="Lock comments" className={`flex items-center justify-center py-2 hover:bg-[#393A3D] transition-colors ${m.comments_locked ? "text-[#FFB300]" : "text-[#8A8D91]"}`}>{m.comments_locked ? <Lock size={14} /> : <LockOpen size={14} />}</button>
                <button data-testid={`admin-delete-${m.id}`} onClick={() => remove(m)} title="Delete" className="flex items-center justify-center py-2 text-[#8A8D91] hover:text-[#1877F2] hover:bg-[#393A3D] transition-colors"><Trash2 size={14} /></button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function fmtSize(b) {
  if (!b) return "—";
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(0)} KB`;
  if (b < 1024 * 1024 * 1024) return `${(b / 1024 / 1024).toFixed(1)} MB`;
  return `${(b / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

function Duplicates() {
  const [groups, setGroups] = useState([]);
  const [status, setStatus] = useState(null);
  const [scanning, setScanning] = useState(false);
  const [loading, setLoading] = useState(false);
  const [selected, setSelected] = useState(new Set());
  const [deleting, setDeleting] = useState(false);

  const loadStatus = useCallback(() => api.get("/admin/duplicates/status").then(({ data }) => setStatus(data)).catch(() => {}), []);
  const loadGroups = useCallback(async () => {
    setLoading(true);
    try { const { data } = await api.get("/admin/duplicates"); setGroups(data.groups); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { loadStatus(); loadGroups(); }, [loadStatus, loadGroups]);

  const scan = async () => {
    setScanning(true);
    try {
      const { data } = await api.post("/admin/duplicates/scan");
      if (data.queued === 0) {
        toast.info("Everything's already fingerprinted — refreshing results.");
        await loadGroups(); await loadStatus();
        setScanning(false);
        return;
      }
      toast.success(`Fingerprinting ${data.queued} file(s)… this runs in the background.`);
      let polls = 0;
      const iv = setInterval(async () => {
        polls += 1;
        try {
          const { data: s } = await api.get("/admin/duplicates/status");
          setStatus(s);
          if (s.pending === 0 || polls > 60) {
            clearInterval(iv);
            await loadGroups();
            setScanning(false);
            toast.success("Duplicate scan complete.");
          }
        } catch { clearInterval(iv); setScanning(false); }
      }, 3000);
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail));
      setScanning(false);
    }
  };

  const toggle = (id) => setSelected((p) => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const selectDupes = () => {
    const ids = new Set();
    groups.forEach((g) => g.items.forEach((it) => { if (!it.is_original) ids.add(it.id); }));
    setSelected(ids);
  };
  const clearSel = () => setSelected(new Set());

  const deleteSelected = async () => {
    if (selected.size === 0) return;
    if (!window.confirm(`Permanently delete ${selected.size} selected file(s)? This cannot be undone.`)) return;
    setDeleting(true);
    const ids = [...selected];
    let ok = 0;
    for (const id of ids) {
      try { await api.delete(`/media/${id}`); ok += 1; } catch (e) { console.error(`bulk delete failed for ${id}`, e); }
    }
    // drop deleted items; keep only groups that still have >1
    setGroups((gs) => gs
      .map((g) => ({ ...g, items: g.items.filter((it) => !selected.has(it.id)) }))
      .filter((g) => g.items.length > 1));
    setSelected(new Set());
    setDeleting(false);
    loadStatus();
    toast.success(`Deleted ${ok} file(s).`);
  };

  const totalDupes = groups.reduce((n, g) => n + (g.count - 1), 0);

  return (
    <div data-testid="admin-duplicates">
      <div className="flex flex-wrap items-center gap-3 mb-5">
        <button data-testid="dup-scan-btn" onClick={scan} disabled={scanning}
          className="flex items-center gap-2 px-4 py-2.5 font-heading uppercase tracking-widest text-[11px] border border-[#1877F2] text-[#1877F2] hover:bg-[#1877F2] hover:text-white transition-colors disabled:opacity-50">
          {scanning ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />}
          {scanning ? "Scanning…" : "Scan for duplicates"}
        </button>
        {status && (
          <span className="font-mono text-[11px] text-[#B0B3B8]" data-testid="dup-status">
            {status.hashed}/{status.total} fingerprinted{status.pending > 0 ? ` · ${status.pending} pending` : ""}
          </span>
        )}
        <div className="flex-1" />
        {groups.length > 0 && (
          <>
            <button data-testid="dup-select-dupes" onClick={selectDupes} className="font-heading uppercase tracking-widest text-[10px] border border-[#393A3D] text-[#E4E6EB] hover:border-[#1877F2] hover:text-white transition-colors px-3 py-2">Select all duplicates (keep oldest)</button>
            <button data-testid="dup-clear" onClick={clearSel} className="font-heading uppercase tracking-widest text-[10px] border border-[#393A3D] text-[#B0B3B8] hover:text-white transition-colors px-3 py-2">Clear</button>
            <button data-testid="dup-delete-selected" onClick={deleteSelected} disabled={deleting || selected.size === 0}
              className="flex items-center gap-2 px-4 py-2 font-heading uppercase tracking-widest text-[10px] bg-[#1877F2] text-white hover:bg-[#166FE5] transition-colors disabled:opacity-40">
              {deleting ? <Loader2 size={13} className="animate-spin" /> : <Trash2 size={13} />} Delete selected ({selected.size})
            </button>
          </>
        )}
      </div>

      {loading ? (
        <div className="flex justify-center py-20"><Loader2 className="animate-spin text-[#1877F2]" size={28} /></div>
      ) : groups.length === 0 ? (
        <div className="border border-dashed border-[#393A3D] py-20 text-center" data-testid="dup-empty">
          <Files className="text-[#393A3D] mx-auto mb-3" size={40} />
          <p className="text-[#8A8D91] font-mono text-xs uppercase tracking-widest">No duplicates found{status && status.pending > 0 ? " yet — finish scanning" : ""}</p>
        </div>
      ) : (
        <>
          <p className="font-mono text-xs text-[#B0B3B8] mb-4" data-testid="dup-summary">{groups.length} duplicate group(s) · {totalDupes} redundant file(s) can be removed</p>
          <div className="space-y-4">
            {groups.map((g) => (
              <div key={g.hash} data-testid={`dup-group-${g.hash.slice(0, 8)}`} className="border border-[#393A3D] bg-[#242526] p-3">
                <p className="font-mono text-[10px] text-[#8A8D91] mb-2 uppercase tracking-wider">{g.count} identical files · {g.hash.slice(0, 12)}</p>
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3">
                  {g.items.map((it) => {
                    const sel = selected.has(it.id);
                    return (
                      <div key={it.id} data-testid={`dup-item-${it.id}`} className={`relative border bg-black transition-all ${sel ? "border-[#1877F2] ring-1 ring-[#1877F2]" : it.is_original ? "border-[#2f7d32]" : "border-[#393A3D]"}`}>
                        <button onClick={() => toggle(it.id)} data-testid={`dup-check-${it.id}`} className="absolute top-2 left-2 z-10 text-white">
                          {sel ? <CheckSquare size={20} className="text-[#1877F2]" /> : <Square size={20} className="text-white/70" />}
                        </button>
                        {it.is_original && <span className="absolute top-2 right-2 z-10 bg-[#2f7d32] text-white px-1.5 py-0.5 font-mono text-[8px] uppercase tracking-wider">Oldest · keep</span>}
                        <Link to={`/media/${it.id}`} className="block">
                          <img src={mediaSrc(it.thumb_url || it.url)} alt={it.title} className="w-full h-32 object-cover bg-[#242526]" />
                        </Link>
                        <div className="p-2">
                          <p className="text-white text-xs font-semibold line-clamp-1">{it.title || "Untitled"}</p>
                          <p className="font-mono text-[9px] text-[#8A8D91]">@{it.author_username} · {fmtSize(it.size)} · {it.views} views</p>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

function Members({ isAdmin, currentUserId }) {
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [q, setQ] = useState("");
  const [roleFilter, setRoleFilter] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await api.get("/admin/users", { params: { q, role: roleFilter || undefined, limit: 500 } });
      setUsers(data);
    } finally { setLoading(false); }
  }, [q, roleFilter]);

  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);

  const patch = (id, changes) => setUsers((u) => u.map((x) => (x.id === id ? { ...x, ...changes } : x)));
  const act = async (fn) => { try { await fn(); } catch (err) { toast.error(formatApiError(err.response?.data?.detail)); } };

  const setRole = (u, role) => act(async () => { const { data } = await api.put(`/admin/users/${u.id}/role`, { role }); patch(u.id, { role: data.role }); toast.success(`@${u.username} is now ${role}`); });
  const ban = (u) => act(async () => { await api.post(`/admin/users/${u.id}/ban`, { value: !u.banned }); patch(u.id, { banned: !u.banned }); toast.success(!u.banned ? "Banned" : "Unbanned"); });
  const purge = (u) => { if (!window.confirm(`Remove ALL media uploaded by @${u.username}?`)) return; act(async () => { const { data } = await api.delete(`/admin/users/${u.id}/media`); patch(u.id, { media_count: 0 }); toast.success(`Removed ${data.removed} items`); }); };

  const ROLE_BADGE = { admin: "text-[#1877F2] border-[#1877F2]", moderator: "text-[#FFB300] border-[#FFB300]", user: "text-[#B0B3B8] border-[#4E4F50]" };

  return (
    <div>
      <div className="flex flex-wrap items-center gap-3 mb-5">
        <div className="relative flex-1 min-w-[200px] max-w-md">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-[#8A8D91]" size={15} />
          <input data-testid="admin-members-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search username or email…" className="w-full bg-[#3A3B3C] border border-[#393A3D] text-white text-sm pl-9 pr-3 py-2 focus:outline-none focus:border-[#1877F2] rounded-none font-mono" />
        </div>
        <div className="flex gap-1">
          {[["", "All"], ["user", "Users"], ["moderator", "Mods"], ["admin", "Admins"]].map(([r, l]) => (
            <button key={r} data-testid={`members-filter-${r || "all"}`} onClick={() => setRoleFilter(r)} className={`px-3 py-2 font-mono text-[10px] uppercase tracking-wider border transition-colors ${roleFilter === r ? "bg-white text-black border-white" : "border-[#393A3D] text-[#B0B3B8] hover:text-white"}`}>{l}</button>
          ))}
        </div>
      </div>

      {loading ? (
        <div className="flex justify-center py-20"><Loader2 className="animate-spin text-[#1877F2]" size={28} /></div>
      ) : (
        <div className="border border-[#393A3D]" data-testid="members-list">
          <div className="hidden sm:grid grid-cols-[2fr_1fr_auto_auto] gap-4 px-4 py-3 bg-[#242526] border-b border-[#393A3D] font-mono text-[9px] uppercase tracking-widest text-[#8A8D91]">
            <span>Member</span><span>Stats</span><span>Role</span><span>Actions</span>
          </div>
          {users.map((u) => (
            <div key={u.id} data-testid={`member-row-${u.username}`} className="grid grid-cols-1 sm:grid-cols-[2fr_1fr_auto_auto] gap-3 sm:gap-4 px-4 py-3 border-b border-[#393A3D] items-center hover:bg-[#242526] transition-colors">
              <div className="flex items-center gap-3 min-w-0">
                <div className={`w-9 h-9 flex items-center justify-center font-heading text-white text-sm shrink-0 ${u.banned ? "bg-[#553300]" : "bg-[#1877F2]"}`}>{u.username?.[0]?.toUpperCase()}</div>
                <div className="min-w-0">
                  <Link to={`/u/${u.username}`} className="text-white text-sm font-semibold hover:text-[#1877F2] truncate block">{u.display_name}</Link>
                  <p className="font-mono text-[10px] text-[#8A8D91] truncate">{u.email}</p>
                </div>
              </div>
              <div className="font-mono text-[10px] text-[#B0B3B8]">{u.media_count} posts · {u.followers} followers {u.banned && <span className="text-[#1877F2]">· BANNED</span>}</div>
              <div><span className={`inline-block border px-2 py-0.5 font-mono text-[9px] uppercase tracking-wider ${ROLE_BADGE[u.role]}`}>{u.role}</span></div>
              <div className="flex items-center gap-1 flex-wrap">
                {isAdmin ? (
                  <>
                    {u.role !== "admin" && <button data-testid={`promote-admin-${u.username}`} onClick={() => setRole(u, "admin")} title="Make admin" className="p-1.5 text-[#8A8D91] hover:text-[#1877F2] border border-[#393A3D] hover:border-[#1877F2] transition-colors"><Crown size={13} /></button>}
                    {u.role !== "moderator" && <button data-testid={`promote-mod-${u.username}`} onClick={() => setRole(u, "moderator")} title="Make moderator" className="p-1.5 text-[#8A8D91] hover:text-[#FFB300] border border-[#393A3D] hover:border-[#FFB300] transition-colors"><ShieldCheck size={13} /></button>}
                    {u.role !== "user" && u.id !== currentUserId && <button data-testid={`demote-${u.username}`} onClick={() => setRole(u, "user")} title="Demote to user" className="p-1.5 text-[#8A8D91] hover:text-white border border-[#393A3D] transition-colors"><UserCheck size={13} /></button>}
                    <button data-testid={`purge-${u.username}`} onClick={() => purge(u)} title="Remove all their media" className="p-1.5 text-[#8A8D91] hover:text-[#FFB300] border border-[#393A3D] transition-colors"><Hammer size={13} /></button>
                    {u.id !== currentUserId && <button data-testid={`ban-${u.username}`} onClick={() => ban(u)} title={u.banned ? "Unban" : "Ban"} className={`p-1.5 border border-[#393A3D] transition-colors ${u.banned ? "text-[#00FF66] hover:text-[#00FF66]" : "text-[#8A8D91] hover:text-[#1877F2]"}`}>{u.banned ? <UserCheck size={13} /> : <UserX size={13} />}</button>}
                  </>
                ) : (
                  <span className="font-mono text-[9px] text-[#4E4F50] uppercase">View only</span>
                )}
              </div>
            </div>
          ))}
          {users.length === 0 && <p className="text-[#8A8D91] font-mono text-sm py-10 text-center">No members found.</p>}
        </div>
      )}
    </div>
  );
}


function BackfillProgress({ jobs }) {
  if (!jobs || jobs.length === 0) return null;
  return (
    <div data-testid="backfill-progress-panel" className="fixed bottom-6 right-6 z-[80] w-[320px] max-w-[calc(100vw-2rem)] bg-[#242526] border border-[#393A3D] rounded-xl shadow-[0_12px_28px_rgba(0,0,0,0.5)] p-4 animate-in slide-in-from-bottom-4 fade-in duration-300">
      <div className="flex items-center gap-2 mb-3">
        <Loader2 size={15} className="animate-spin text-[#4599FF]" />
        <span className="text-[#E4E6EB] font-semibold text-sm">Processing in background…</span>
      </div>
      <div className="space-y-3">
        {jobs.map((j) => {
          const p = j.prog || { total: 0, processed: 0, failed: 0 };
          const total = Math.max(p.total || 0, 1);
          const done = Math.max(0, Math.min(total, p.processed || 0));
          const pct = Math.round((done / total) * 100);
          return (
            <div key={j.key} data-testid={`backfill-progress-${j.key}`}>
              <div className="flex items-center justify-between text-xs mb-1.5">
                <span className="text-[#E4E6EB] font-medium">{j.label}</span>
                <span className="text-[#B0B3B8] font-mono">
                  {p.processed || 0}/{p.total || 0} · {pct}%
                  {p.failed > 0 ? <span className="text-[#F1A817]"> · {p.failed} skipped</span> : null}
                </span>
              </div>
              <div className="h-2 rounded-full bg-[#18191A] overflow-hidden">
                <div className="h-full rounded-full transition-all duration-500" style={{ width: `${pct}%`, background: j.color }} />
              </div>
            </div>
          );
        })}
      </div>
      <p className="text-[#8A8D91] text-[11px] mt-3 leading-relaxed">You can leave this page — it keeps running on the server.</p>
    </div>
  );
}
