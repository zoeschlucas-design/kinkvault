import { useState, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import api, { formatApiError } from "../lib/api";
import { Loader2, Search, Film, Image as ImageIcon, Check, ChevronDown, Download, Twitter, KeyRound, ShieldCheck, Trash2 } from "lucide-react";
import { toast } from "sonner";

function fmtDur(s) {
  if (!s) return null;
  const m = Math.floor(s / 60), sec = Math.round(s % 60);
  return `${m}:${sec.toString().padStart(2, "0")}`;
}

export default function ImportX() {
  const nav = useNavigate();
  const [url, setUrl] = useState("");
  const [authToken, setAuthToken] = useState("");
  const [ct0, setCt0] = useState("");
  const [showConnect, setShowConnect] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  const [showCookiesTxt, setShowCookiesTxt] = useState(false);
  const [cookies, setCookies] = useState("");
  const [tags, setTags] = useState("");
  const [scanning, setScanning] = useState(false);
  const [items, setItems] = useState([]);
  const [selected, setSelected] = useState(new Set());
  const [importing, setImporting] = useState(false);

  useEffect(() => {
    setAuthToken(localStorage.getItem("kv_x_auth_token") || "");
    setCt0(localStorage.getItem("kv_x_ct0") || "");
  }, []);

  const connected = authToken.trim() && ct0.trim();

  const sessionPayload = () => ({
    cookies: cookies || null,
    auth_token: authToken.trim() || null,
    ct0: ct0.trim() || null,
  });

  const saveSession = () => {
    if (!authToken.trim() || !ct0.trim()) return toast.error("Enter both auth_token and ct0");
    localStorage.setItem("kv_x_auth_token", authToken.trim());
    localStorage.setItem("kv_x_ct0", ct0.trim());
    toast.success("X session saved on this device");
  };

  const clearSession = () => {
    localStorage.removeItem("kv_x_auth_token");
    localStorage.removeItem("kv_x_ct0");
    setAuthToken("");
    setCt0("");
    toast.success("X session cleared");
  };

  const scan = async (e) => {
    e?.preventDefault();
    if (!url.trim()) return toast.error("Enter an X profile URL or @handle");
    setScanning(true);
    setItems([]);
    setSelected(new Set());
    try {
      const { data } = await api.post("/scrape/x/preview", { url, limit: 30, ...sessionPayload() });
      if (data.status !== "ok") {
        toast.error(data.reason || "Nothing found");
        return;
      }
      setItems(data.items);
      toast.success(`Found ${data.count} media item${data.count === 1 ? "" : "s"}`);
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
  const toggleAll = () => {
    setSelected(allSelected ? new Set() : new Set(items.map((i) => i.index)));
  };

  const doImport = async () => {
    const chosen = items.filter((i) => selected.has(i.index));
    if (chosen.length === 0) return toast.error("Select at least one item");
    setImporting(true);
    try {
      const { data } = await api.post("/scrape/x/import", { items: chosen, tags, ...sessionPayload() });
      toast.success(`Importing ${data.queued} item${data.queued === 1 ? "" : "s"} — they'll appear shortly with auto-tags.`);
      setTimeout(() => nav("/"), 1500);
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Import failed");
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="max-w-[1200px] mx-auto px-4 sm:px-6 py-10 pb-28 md:pb-10" data-testid="import-x-page">
      <div className="flex items-center gap-3 mb-2">
        <Twitter className="text-[#e50000]" size={30} />
        <h1 className="font-heading text-4xl sm:text-5xl uppercase tracking-tighter text-white">Import from <span className="text-[#e50000]">X</span></h1>
      </div>
      <p className="text-[#a0a0a0] text-sm mb-8">Paste an X profile URL or <span className="font-mono text-[#cdcdcd]">@handle</span>. We'll pull its media into a grid — pick what you want, and it's auto-tagged on import.</p>

      <form onSubmit={scan} className="space-y-3 mb-6">
        <div className="flex gap-2">
          <input
            data-testid="import-x-url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://x.com/username   or   @username"
            className="flex-1 bg-[#111] border border-[#222] text-white px-4 py-3 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none font-mono text-sm"
          />
          <button data-testid="import-x-scan-btn" disabled={scanning} className="bg-[#e50000] text-white font-heading uppercase tracking-widest text-xs px-6 hover:bg-[#ff1a1a] transition-colors disabled:opacity-50 flex items-center gap-2">
            {scanning ? <Loader2 className="animate-spin" size={16} /> : <Search size={16} />} Scan
          </button>
        </div>

        <button type="button" onClick={() => setShowConnect((s) => !s)} data-testid="import-x-connect-toggle" className="flex items-center gap-1.5 text-[#a0a0a0] hover:text-white font-mono text-[11px] uppercase tracking-wider transition-colors">
          <ChevronDown size={13} className={`transition-transform ${showConnect ? "rotate-180" : ""}`} />
          {connected ? <span className="flex items-center gap-1.5 text-[#3fb950]"><ShieldCheck size={13} /> X session connected</span> : "Connect your X account (for private / age-restricted media)"}
        </button>

        {showConnect && (
          <div className="border border-[#222] bg-[#0a0a0a] p-4 space-y-3" data-testid="import-x-connect-panel">
            <div className="flex items-center gap-2 text-[#cdcdcd] text-sm font-heading uppercase tracking-widest">
              <KeyRound size={15} className="text-[#e50000]" /> X Session Login
            </div>
            <p className="text-[#a0a0a0] text-xs">Paste two values from your logged-in X account once — we'll keep your session on this device. No password needed.</p>
            <div className="grid sm:grid-cols-2 gap-3">
              <div>
                <label className="font-mono text-[10px] text-[#555] uppercase tracking-wider">auth_token</label>
                <input
                  data-testid="import-x-auth-token"
                  value={authToken}
                  onChange={(e) => setAuthToken(e.target.value)}
                  placeholder="auth_token cookie value"
                  className="w-full mt-1 bg-[#111] border border-[#222] text-white px-3 py-2 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none font-mono text-[11px]"
                />
              </div>
              <div>
                <label className="font-mono text-[10px] text-[#555] uppercase tracking-wider">ct0</label>
                <input
                  data-testid="import-x-ct0"
                  value={ct0}
                  onChange={(e) => setCt0(e.target.value)}
                  placeholder="ct0 cookie value"
                  className="w-full mt-1 bg-[#111] border border-[#222] text-white px-3 py-2 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none font-mono text-[11px]"
                />
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" data-testid="import-x-save-session" onClick={saveSession} className="bg-[#e50000] text-white font-heading uppercase tracking-widest text-[11px] px-4 py-2 hover:bg-[#ff1a1a] transition-colors flex items-center gap-1.5"><ShieldCheck size={13} /> Save session</button>
              {connected && <button type="button" data-testid="import-x-clear-session" onClick={clearSession} className="border border-[#222] text-[#a0a0a0] font-heading uppercase tracking-widest text-[11px] px-4 py-2 hover:text-[#e50000] hover:border-[#e50000] transition-colors flex items-center gap-1.5"><Trash2 size={13} /> Clear</button>}
            </div>

            <button type="button" onClick={() => setShowHelp((h) => !h)} data-testid="import-x-help-toggle" className="flex items-center gap-1.5 text-[#555] hover:text-[#a0a0a0] font-mono text-[10px] uppercase tracking-wider transition-colors">
              <ChevronDown size={12} className={`transition-transform ${showHelp ? "rotate-180" : ""}`} /> Where do I find auth_token and ct0?
            </button>
            {showHelp && (
              <ol className="text-[#a0a0a0] text-[11px] leading-relaxed list-decimal pl-4 space-y-1">
                <li>Open <span className="font-mono text-[#cdcdcd]">x.com</span> in your browser and make sure you're logged in.</li>
                <li>Open DevTools (<span className="font-mono">F12</span>) → <span className="font-mono">Application</span> tab → <span className="font-mono">Storage → Cookies → https://x.com</span>.</li>
                <li>Find the row named <span className="font-mono text-[#cdcdcd]">auth_token</span>, copy its Value into the field above.</li>
                <li>Do the same for the <span className="font-mono text-[#cdcdcd]">ct0</span> cookie.</li>
                <li>Click <span className="text-[#cdcdcd]">Save session</span>. That's it — keep these private, they're like a password.</li>
              </ol>
            )}

            <button type="button" onClick={() => setShowCookiesTxt((s) => !s)} data-testid="import-x-cookiestxt-toggle" className="flex items-center gap-1.5 text-[#555] hover:text-[#a0a0a0] font-mono text-[10px] uppercase tracking-wider transition-colors">
              <ChevronDown size={12} className={`transition-transform ${showCookiesTxt ? "rotate-180" : ""}`} /> Advanced: paste a full cookies.txt instead
            </button>
            {showCookiesTxt && (
              <textarea
                data-testid="import-x-cookies"
                value={cookies}
                onChange={(e) => setCookies(e.target.value)}
                placeholder="# Netscape HTTP Cookie File ..."
                rows={4}
                className="w-full bg-[#111] border border-[#222] text-white px-3 py-2 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none font-mono text-[11px] resize-none"
              />
            )}
          </div>
        )}
      </form>

      {scanning && (
        <div className="flex flex-col items-center justify-center py-24 text-[#555]" data-testid="import-x-loading">
          <Loader2 className="animate-spin text-[#e50000] mb-3" size={32} />
          <p className="font-mono text-xs uppercase tracking-widest">Scanning X for media…</p>
        </div>
      )}

      {items.length > 0 && (
        <>
          <div className="flex flex-wrap items-center gap-3 mb-4 border-y border-[#222] py-3">
            <button data-testid="import-x-select-all" onClick={toggleAll} className="font-heading uppercase tracking-widest text-[11px] border border-[#222] text-[#cdcdcd] hover:border-[#e50000] hover:text-white transition-colors px-3 py-2">
              {allSelected ? "Deselect all" : "Select all"}
            </button>
            <span data-testid="import-x-selected-count" className="font-mono text-xs text-[#a0a0a0]">{selected.size} / {items.length} selected</span>
            <input
              data-testid="import-x-tags"
              value={tags}
              onChange={(e) => setTags(e.target.value)}
              placeholder="Tags for all imports (comma separated)"
              className="flex-1 min-w-[200px] bg-[#111] border border-[#222] text-white px-3 py-2 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none font-mono text-xs"
            />
            <button data-testid="import-x-import-btn" onClick={doImport} disabled={importing || selected.size === 0} className="bg-[#e50000] text-white font-heading uppercase tracking-widest text-xs px-5 py-2.5 hover:bg-[#ff1a1a] transition-colors disabled:opacity-50 flex items-center gap-2">
              {importing ? <Loader2 className="animate-spin" size={15} /> : <Download size={15} />} Import {selected.size > 0 ? selected.size : ""}
            </button>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-3" data-testid="import-x-grid">
            {items.map((it) => {
              const sel = selected.has(it.index);
              return (
                <button
                  key={it.source_id}
                  onClick={() => toggle(it.index)}
                  data-testid={`import-x-item-${it.index}`}
                  className={`relative group text-left border bg-black aspect-[3/4] overflow-hidden transition-all ${sel ? "border-[#e50000] ring-1 ring-[#e50000]" : "border-[#222] hover:border-[#555]"}`}
                >
                  {it.thumbnail ? (
                    <img src={it.thumbnail} alt={it.title} className="w-full h-full object-cover" loading="lazy" />
                  ) : (
                    <div className="w-full h-full flex items-center justify-center text-[#333]">
                      {it.media_type === "video" ? <Film size={32} /> : <ImageIcon size={32} />}
                    </div>
                  )}
                  <div className="absolute top-2 left-2 bg-black/70 text-white px-1.5 py-0.5 font-mono text-[9px] flex items-center gap-1">
                    {it.media_type === "video" ? <Film size={10} /> : <ImageIcon size={10} />} {it.media_type === "video" ? "VID" : "IMG"}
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
        <div className="border border-dashed border-[#222] py-20 text-center" data-testid="import-x-empty">
          <Twitter className="text-[#222] mx-auto mb-3" size={40} />
          <p className="text-[#555] font-mono text-xs uppercase tracking-widest">Scan a profile to see its media here</p>
        </div>
      )}
    </div>
  );
}
