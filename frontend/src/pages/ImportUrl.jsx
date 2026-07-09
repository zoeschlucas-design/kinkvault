import { useState } from "react";
import { useNavigate } from "react-router-dom";
import api, { formatApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Loader2, Search, Film, Image as ImageIcon, Check, ChevronDown, Download, Link2, ShieldCheck, Trash2, Globe, EyeOff, Eye } from "lucide-react";
import { toast } from "sonner";

function fmtDur(s) {
  if (!s) return null;
  const m = Math.floor(s / 60), sec = Math.round(s % 60);
  return `${m}:${sec.toString().padStart(2, "0")}`;
}

const POPULAR = ["xhamster", "pornhub", "xvideos", "redtube", "spankbang", "youporn", "reddit", "youtube", "vimeo", "+1800 more"];

export default function ImportUrl() {
  const nav = useNavigate();
  const { user } = useAuth();
  const [url, setUrl] = useState("");
  const [showConnect, setShowConnect] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  const [cookies, setCookies] = useState("");
  const [tags, setTags] = useState("");
  const [privateImport, setPrivateImport] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [items, setItems] = useState([]);
  const [source, setSource] = useState("");
  const [selected, setSelected] = useState(new Set());
  const [importing, setImporting] = useState(false);

  const scan = async (e) => {
    e?.preventDefault();
    if (!url.trim()) return toast.error("Paste a URL to scan");
    setScanning(true);
    setItems([]);
    setSelected(new Set());
    try {
      const { data } = await api.post("/scrape/preview", { url, limit: 30, cookies: cookies || null });
      if (data.status !== "ok") {
        toast.error(data.reason || "Nothing found");
        return;
      }
      setItems(data.items);
      setSource(data.source || url);
      // auto-select everything for single-video URLs
      if (data.items.length === 1) setSelected(new Set([data.items[0].index]));
      toast.success(`Found ${data.count} item${data.count === 1 ? "" : "s"}`);
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Scan failed");
    } finally {
      setScanning(false);
    }
  };

  const toggle = (idx) => {
    setSelected((prev) => {
      const n = new Set(prev);
      n.has(idx) ? n.delete(idx) : n.add(idx);
      return n;
    });
  };

  const allSelected = items.length > 0 && selected.size === items.length;
  const toggleAll = () => setSelected(allSelected ? new Set() : new Set(items.map((i) => i.index)));

  const doImport = async () => {
    const chosen = items.filter((i) => selected.has(i.index));
    if (chosen.length === 0) return toast.error("Select at least one item");
    setImporting(true);
    try {
      const { data } = await api.post("/scrape/import", { items: chosen, tags, cookies: cookies || null, private: privateImport });
      toast.success(`Importing ${data.queued} item${data.queued === 1 ? "" : "s"} — ${privateImport ? "saved as private drafts for review." : "they'll appear shortly with auto-tags."}`);
      setTimeout(() => nav(privateImport && user ? `/u/${user.username}` : "/explore"), 1200);
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Import failed");
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="max-w-[1200px] mx-auto px-4 sm:px-6 py-10 pb-28 md:pb-10" data-testid="import-url-page">
      <div className="flex items-center gap-3 mb-2">
        <Link2 className="text-[#e50000]" size={30} />
        <h1 className="font-heading text-4xl sm:text-5xl uppercase tracking-tighter text-white">Import from <span className="text-[#e50000]">URL</span></h1>
      </div>
      <p className="text-[#a0a0a0] text-sm mb-3 max-w-2xl">Paste a link to a video, or to a channel / model / playlist / tag page. We'll pull the media into a grid — pick what you want, and it's auto-tagged on import.</p>

      <div className="flex flex-wrap items-center gap-1.5 mb-8" data-testid="import-url-supported">
        <Globe size={12} className="text-[#555]" />
        {POPULAR.map((s) => (
          <span key={s} className="font-mono text-[9px] uppercase tracking-wider text-[#666] border border-[#1a1a1a] bg-[#0d0d0d] px-2 py-0.5">{s}</span>
        ))}
      </div>

      <form onSubmit={scan} className="space-y-3 mb-6">
        <div className="flex gap-2">
          <input
            data-testid="import-url-input"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://…  (a video page, or a channel / model / playlist)"
            className="flex-1 bg-[#111] border border-[#222] text-white px-4 py-3 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none font-mono text-sm"
          />
          <button data-testid="import-url-scan-btn" disabled={scanning} className="bg-[#e50000] text-white font-heading uppercase tracking-widest text-xs px-6 hover:bg-[#ff1a1a] transition-colors disabled:opacity-50 flex items-center gap-2">
            {scanning ? <Loader2 className="animate-spin" size={16} /> : <Search size={16} />} Scan
          </button>
        </div>

        <button type="button" onClick={() => setShowConnect((s) => !s)} data-testid="import-url-connect-toggle" className="flex items-center gap-1.5 text-[#a0a0a0] hover:text-white font-mono text-[11px] uppercase tracking-wider transition-colors">
          <ChevronDown size={13} className={`transition-transform ${showConnect ? "rotate-180" : ""}`} />
          {cookies.trim() ? <span className="flex items-center gap-1.5 text-[#3fb950]"><ShieldCheck size={13} /> Cookies attached</span> : "Age-restricted or login-only? Add cookies (optional)"}
        </button>

        {showConnect && (
          <div className="border border-[#222] bg-[#0a0a0a] p-4 space-y-3" data-testid="import-url-connect-panel">
            <div className="flex items-center gap-2 text-[#cdcdcd] text-sm font-heading uppercase tracking-widest">
              <ShieldCheck size={15} className="text-[#e50000]" /> Cookies (cookies.txt)
            </div>
            <p className="text-[#a0a0a0] text-xs">Some sites gate content behind a login or age check. Export your browser cookies for that site in Netscape <span className="font-mono text-[#cdcdcd]">cookies.txt</span> format and paste them here. Cookies are used only for this scan/import and never stored on our servers.</p>
            <textarea
              data-testid="import-url-cookies"
              value={cookies}
              onChange={(e) => setCookies(e.target.value)}
              placeholder="# Netscape HTTP Cookie File&#10;.example.com  TRUE  /  TRUE  0000000000  name  value"
              rows={4}
              className="w-full bg-[#111] border border-[#222] text-white px-3 py-2 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none font-mono text-[11px] resize-none"
            />
            <div className="flex items-center gap-2">
              {cookies.trim() && <button type="button" data-testid="import-url-clear-cookies" onClick={() => setCookies("")} className="border border-[#222] text-[#a0a0a0] font-heading uppercase tracking-widest text-[11px] px-4 py-2 hover:text-[#e50000] hover:border-[#e50000] transition-colors flex items-center gap-1.5"><Trash2 size={13} /> Clear</button>}
            </div>
            <button type="button" onClick={() => setShowHelp((h) => !h)} data-testid="import-url-help-toggle" className="flex items-center gap-1.5 text-[#555] hover:text-[#a0a0a0] font-mono text-[10px] uppercase tracking-wider transition-colors">
              <ChevronDown size={12} className={`transition-transform ${showHelp ? "rotate-180" : ""}`} /> How do I export cookies.txt?
            </button>
            {showHelp && (
              <ol className="text-[#a0a0a0] text-[11px] leading-relaxed list-decimal pl-4 space-y-1">
                <li>Install a browser extension like <span className="font-mono text-[#cdcdcd]">Get cookies.txt LOCALLY</span> (Chrome/Firefox).</li>
                <li>Log in to the site in your browser and make sure you can view the content.</li>
                <li>Open the extension on that site's tab and click <span className="text-[#cdcdcd]">Export</span> / copy.</li>
                <li>Paste the whole text above. Keep it private — it's like a password.</li>
              </ol>
            )}
          </div>
        )}
      </form>

      {scanning && (
        <div className="flex flex-col items-center justify-center py-24 text-[#555]" data-testid="import-url-loading">
          <Loader2 className="animate-spin text-[#e50000] mb-3" size={32} />
          <p className="font-mono text-xs uppercase tracking-widest">Scanning for media…</p>
        </div>
      )}

      {items.length > 0 && (
        <>
          <div className="flex flex-wrap items-center gap-3 mb-4 border-y border-[#222] py-3">
            <button data-testid="import-url-select-all" onClick={toggleAll} className="font-heading uppercase tracking-widest text-[11px] border border-[#222] text-[#cdcdcd] hover:border-[#e50000] hover:text-white transition-colors px-3 py-2">
              {allSelected ? "Deselect all" : "Select all"}
            </button>
            <span data-testid="import-url-selected-count" className="font-mono text-xs text-[#a0a0a0]">{selected.size} / {items.length} selected</span>
            <input
              data-testid="import-url-tags"
              value={tags}
              onChange={(e) => setTags(e.target.value)}
              placeholder="Tags for all imports (comma separated)"
              className="flex-1 min-w-[200px] bg-[#111] border border-[#222] text-white px-3 py-2 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none font-mono text-xs"
            />
            <button
              type="button"
              data-testid="import-url-private-toggle"
              onClick={() => setPrivateImport((p) => !p)}
              aria-pressed={privateImport}
              title={privateImport ? "Imports are saved as private drafts you review before publishing" : "Imports go live publicly right away"}
              className={`flex items-center gap-1.5 font-heading uppercase tracking-widest text-[11px] border px-3 py-2 transition-colors ${privateImport ? "border-[#e50000] text-[#e50000] bg-[#1a0000]" : "border-[#222] text-[#a0a0a0] hover:text-white hover:border-[#444]"}`}
            >
              {privateImport ? <EyeOff size={13} /> : <Eye size={13} />} {privateImport ? "Private drafts" : "Public"}
            </button>
            <button data-testid="import-url-import-btn" onClick={doImport} disabled={importing || selected.size === 0} className="bg-[#e50000] text-white font-heading uppercase tracking-widest text-xs px-5 py-2.5 hover:bg-[#ff1a1a] transition-colors disabled:opacity-50 flex items-center gap-2">
              {importing ? <Loader2 className="animate-spin" size={15} /> : <Download size={15} />} Import {selected.size > 0 ? selected.size : ""}
            </button>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-3" data-testid="import-url-grid">
            {items.map((it) => {
              const sel = selected.has(it.index);
              return (
                <button
                  key={it.source_id}
                  onClick={() => toggle(it.index)}
                  data-testid={`import-url-item-${it.index}`}
                  className={`relative group text-left border bg-black aspect-[3/4] overflow-hidden transition-all ${sel ? "border-[#e50000] ring-1 ring-[#e50000]" : "border-[#222] hover:border-[#555]"}`}
                >
                  {it.thumbnail ? (
                    <img src={it.thumbnail} alt={it.title} className="w-full h-full object-cover" loading="lazy" referrerPolicy="no-referrer" />
                  ) : (
                    <div className="w-full h-full flex items-center justify-center text-[#333]">
                      {it.media_type === "image" ? <ImageIcon size={32} /> : <Film size={32} />}
                    </div>
                  )}
                  <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 to-transparent p-2 pt-6">
                    <p className="text-white text-[11px] font-semibold line-clamp-2 leading-tight">{it.title || "Untitled"}</p>
                    {it.uploader && <p className="text-[#888] font-mono text-[9px] truncate mt-0.5">{it.uploader}</p>}
                  </div>
                  <div className="absolute top-2 left-2 bg-black/70 text-white px-1.5 py-0.5 font-mono text-[9px] flex items-center gap-1">
                    {it.media_type === "image" ? <ImageIcon size={10} /> : <Film size={10} />} {it.media_type === "image" ? "IMG" : "VID"}
                  </div>
                  {fmtDur(it.duration) && (
                    <div className="absolute bottom-2 right-2 bg-black/70 text-white px-1.5 py-0.5 font-mono text-[9px]">{fmtDur(it.duration)}</div>
                  )}
                  <div className={`absolute top-2 right-2 w-6 h-6 flex items-center justify-center border transition-all ${sel ? "bg-[#e50000] border-[#e50000]" : "bg-black/60 border-[#555] group-hover:border-white"}`}>
                    {sel && <Check size={14} className="text-white" />}
                  </div>
                </button>
              );
            })}
          </div>
        </>
      )}

      {!scanning && items.length === 0 && (
        <div className="border border-dashed border-[#222] py-20 text-center" data-testid="import-url-empty">
          <Link2 className="text-[#222] mx-auto mb-3" size={40} />
          <p className="text-[#555] font-mono text-xs uppercase tracking-widest">Paste a URL above to see its media here</p>
        </div>
      )}
    </div>
  );
}
