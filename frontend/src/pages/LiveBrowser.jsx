import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import api, { formatApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import {
  Loader2, ArrowLeft, ArrowRight, RotateCw, Globe, Image as ImageIcon, Film,
  Check, Download, EyeOff, Eye, X, MousePointerClick, Power, Keyboard,
} from "lucide-react";
import { toast } from "sonner";

const VW = 1280, VH = 800;
// keys that don't produce an `input`/`beforeinput` event, so we forward them via keydown
const NAV = {
  Tab: "Tab", ArrowUp: "ArrowUp", ArrowDown: "ArrowDown", ArrowLeft: "ArrowLeft", ArrowRight: "ArrowRight",
  Home: "Home", End: "End", Escape: "Escape", PageUp: "PageUp", PageDown: "PageDown", Delete: "Delete",
};

export default function LiveBrowser() {
  const nav = useNavigate();
  const { user } = useAuth();
  const [sid, setSid] = useState(null);
  const sidRef = useRef(null);
  const [frame, setFrame] = useState("");
  const [curUrl, setCurUrl] = useState("");
  const [addr, setAddr] = useState("");
  const [starting, setStarting] = useState(true);
  const [startErr, setStartErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [focused, setFocused] = useState(false);
  const imgRef = useRef(null);
  const kbdRef = useRef(null);
  const lastRef = useRef("");
  const pollRef = useRef(null);
  const inflight = useRef(false);

  // media grab drawer
  const [grabbing, setGrabbing] = useState(false);
  const [items, setItems] = useState(null); // null=closed, []=open
  const [selected, setSelected] = useState(new Set());
  const [tags, setTags] = useState("");
  const [priv, setPriv] = useState(true);
  const [importing, setImporting] = useState(false);

  const applyFrame = (d) => {
    if (!d) return;
    if (d.image) setFrame(`data:image/jpeg;base64,${d.image}`);
    if (d.url) { setCurUrl(d.url); setAddr(d.url); }
  };

  // ---- session lifecycle ----
  const startSession = useCallback(() => {
    let cancelled = false;
    setStarting(true);
    setStartErr("");
    api.post("/browser/start", { url: "https://www.google.com" })
      .then(({ data }) => {
        if (cancelled) { if (data.session_id) api.post("/browser/stop", { session_id: data.session_id }); return; }
        sidRef.current = data.session_id;
        setSid(data.session_id);
        applyFrame(data);
      })
      .catch((e) => {
        const msg = formatApiError(e.response?.data?.detail) || "Couldn't start the browser";
        setStartErr(msg);
      })
      .finally(() => { if (!cancelled) setStarting(false); });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    const cancel = startSession();
    return () => {
      cancel && cancel();
      if (pollRef.current) clearInterval(pollRef.current);
      if (sidRef.current) api.post("/browser/stop", { session_id: sidRef.current }).catch(() => {});
    };
  }, [startSession]);

  // ---- live frame polling ----
  useEffect(() => {
    if (!sid) return;
    pollRef.current = setInterval(async () => {
      if (inflight.current || document.hidden) return;
      inflight.current = true;
      try {
        const { data } = await api.post("/browser/frame", { session_id: sid });
        applyFrame(data);
      } catch { /* transient screenshot timeout — the next poll (900ms) recovers; intentionally quiet */ }
      finally { inflight.current = false; }
    }, 900);
    return () => clearInterval(pollRef.current);
  }, [sid]);

  const send = useCallback(async (path, body) => {
    if (!sid) return;
    inflight.current = true;
    try {
      const { data } = await api.post(path, { session_id: sid, ...body });
      applyFrame(data);
      return data;
    } catch (e) {
      toast.error(formatApiError(e.response?.data?.detail) || "Action failed");
    } finally {
      inflight.current = false;
    }
  }, [sid]);

  const go = async (e) => {
    e?.preventDefault();
    if (!addr.trim()) return;
    setBusy(true);
    await send("/browser/navigate", { url: addr.trim() });
    setBusy(false);
  };

  const onScreenClick = async (e) => {
    if (!imgRef.current) return;
    // focus the capture field FIRST (inside the user gesture) so the mobile keyboard opens
    if (kbdRef.current) { try { kbdRef.current.focus({ preventScroll: true }); } catch { /* noop */ } }
    setFocused(true);
    const r = imgRef.current.getBoundingClientRect();
    const x = ((e.clientX - r.left) / r.width) * VW;
    const y = ((e.clientY - r.top) / r.height) * VH;
    await send("/browser/click", { x: Math.max(0, Math.min(VW, x)), y: Math.max(0, Math.min(VH, y)) });
  };

  const openKeyboard = () => {
    if (kbdRef.current) { try { kbdRef.current.focus({ preventScroll: true }); } catch { /* noop */ } }
    setFocused(true);
  };

  const onWheel = (() => {
    let acc = 0, t = null;
    return (e) => {
      if (!focused) return;
      acc += e.deltaY;
      if (t) return;
      t = setTimeout(() => { const dy = acc; acc = 0; t = null; send("/browser/scroll", { dy }); }, 120);
    };
  })();

  // keyboard forwarding via a hidden capture field (works with hardware AND mobile soft keyboards).
  // We diff the field's value on every `input` event so predictive/IME keyboards work too.
  useEffect(() => {
    const el = kbdRef.current;
    if (!el || !sid) return;
    lastRef.current = el.value || "";

    const forwardDiff = () => {
      const nv = el.value;
      const ov = lastRef.current;
      if (nv === ov) return;
      let p = 0;
      const m = Math.min(nv.length, ov.length);
      while (p < m && nv[p] === ov[p]) p++;
      const del = ov.length - p;      // chars removed after the common prefix
      const ins = nv.slice(p);        // chars added after the common prefix
      lastRef.current = nv;
      for (let i = 0; i < del; i++) send("/browser/key", { key: "Backspace" });
      if (ins) {
        const parts = ins.split("\n");
        parts.forEach((seg, idx) => {
          if (seg) api.post("/browser/type", { session_id: sid, text: seg }).catch(() => {});
          if (idx < parts.length - 1) send("/browser/key", { key: "Enter" });
        });
      }
      // keep the buffer from growing without bound
      if (nv.length > 400) { el.value = ""; lastRef.current = ""; }
    };

    const onKeyDown = (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (NAV[e.key]) { e.preventDefault(); send("/browser/key", { key: NAV[e.key] }); }
      // Enter on a desktop hardware keyboard sometimes doesn't create a newline before input fires
      if (e.key === "Enter") { e.preventDefault(); send("/browser/key", { key: "Enter" }); }
      if (e.key === "Backspace" && el.value.length === 0) { e.preventDefault(); send("/browser/key", { key: "Backspace" }); }
    };
    const onFocus = () => setFocused(true);
    const onBlur = () => setFocused(false);

    el.addEventListener("input", forwardDiff);
    el.addEventListener("keydown", onKeyDown);
    el.addEventListener("focus", onFocus);
    el.addEventListener("blur", onBlur);
    return () => {
      el.removeEventListener("input", forwardDiff);
      el.removeEventListener("keydown", onKeyDown);
      el.removeEventListener("focus", onFocus);
      el.removeEventListener("blur", onBlur);
    };
  }, [sid, send]);

  // ---- grab media ----
  const grab = async () => {
    if (!sid) return;
    setGrabbing(true);
    try {
      const { data } = await api.post("/browser/scan", { session_id: sid });
      if (data.status !== "ok") { toast.error(data.reason || "No media found on this page"); setGrabbing(false); return; }
      const norm = data.items.map((it, i) => ({ ...it, key: `m${i}` }));
      setItems(norm);
      setSelected(new Set(norm.slice(0, 20).map((i) => i.key)));
      toast.success(`Found ${norm.length} item${norm.length === 1 ? "" : "s"} on this page`);
    } catch (e) {
      toast.error(formatApiError(e.response?.data?.detail) || "Couldn't scan the page");
    } finally { setGrabbing(false); }
  };

  const toggle = (k) => setSelected((p) => { const n = new Set(p); n.has(k) ? n.delete(k) : n.add(k); return n; });
  const allSel = items && items.length > 0 && selected.size === items.length;

  const doImport = async () => {
    const urls = (items || []).filter((i) => selected.has(i.key)).map((i) => i.url);
    if (urls.length === 0) return toast.error("Select at least one item");
    setImporting(true);
    try {
      const { data } = await api.post("/browser/import", { session_id: sid, urls, tags, private: priv });
      toast.success(`Importing ${data.queued} item${data.queued === 1 ? "" : "s"} — ${priv ? "saved as private drafts for review." : "they'll appear shortly with auto-tags."}`);
      setItems(null); setSelected(new Set());
      setTimeout(() => { if (priv && user) nav(`/u/${user.username}`); }, 1200);
    } catch (e) {
      toast.error(formatApiError(e.response?.data?.detail) || "Import failed");
    } finally { setImporting(false); }
  };

  return (
    <div className="max-w-[1360px] mx-auto px-2 sm:px-4 py-4" data-testid="live-browser-page">
      <div className="flex items-center gap-3 mb-3">
        <Globe className="text-[#0066FF]" size={26} />
        <div>
          <h1 className="text-[#FFFFFF] font-bold text-2xl leading-tight">Live browser</h1>
          <p className="text-[#A1A1AA] text-xs">Sign in to any site right here, then hit <b className="text-[#FFFFFF]">Grab media</b> to pull everything off the page you're viewing.</p>
        </div>
      </div>

      {/* browser chrome */}
      <div className="bg-[#0A0A0A] border border-[#1C1C1F] rounded-t-xl px-2 py-2 flex items-center gap-2">
        <button data-testid="live-browser-back" onClick={() => send("/browser/back", {})} className="w-9 h-9 rounded-full hover:bg-[#141414] flex items-center justify-center text-[#FFFFFF]"><ArrowLeft size={18} /></button>
        <button data-testid="live-browser-forward" onClick={() => send("/browser/forward", {})} className="w-9 h-9 rounded-full hover:bg-[#141414] flex items-center justify-center text-[#FFFFFF]"><ArrowRight size={18} /></button>
        <button data-testid="live-browser-reload" onClick={() => send("/browser/reload", {})} className="w-9 h-9 rounded-full hover:bg-[#141414] flex items-center justify-center text-[#FFFFFF]"><RotateCw size={16} /></button>
        <form onSubmit={go} className="flex-1 flex items-center gap-2 min-w-0">
          <input data-testid="live-browser-address" value={addr} onChange={(e) => setAddr(e.target.value)} placeholder="Search Google or type a URL" className="flex-1 min-w-0 bg-[#141414] rounded-full px-4 py-2 text-sm text-[#FFFFFF] placeholder:text-[#52525B] focus:outline-none focus:ring-1 focus:ring-[#0066FF]" />
          <button data-testid="live-browser-go" disabled={busy} className="shrink-0 bg-[#141414] hover:bg-[#2A2A2E] text-[#FFFFFF] text-sm font-semibold px-4 py-2 rounded-full transition-colors">{busy ? <Loader2 size={15} className="animate-spin" /> : "Go"}</button>
        </form>
        <button data-testid="live-browser-keyboard" onClick={openKeyboard} title="Open keyboard to type into the page" className={`shrink-0 flex items-center gap-2 border text-sm font-semibold px-3 py-2 rounded-full transition-colors ${focused ? "border-[#0066FF] text-[#0066FF] bg-[#0066FF]/10" : "border-[#1C1C1F] text-[#FFFFFF] hover:bg-[#141414]"}`}>
          <Keyboard size={16} /> <span className="hidden sm:inline">Keyboard</span>
        </button>
        <button data-testid="live-browser-grab" onClick={grab} disabled={grabbing || !sid} className="shrink-0 flex items-center gap-2 bg-[#0066FF] hover:bg-[#0055CC] disabled:opacity-50 text-white text-sm font-semibold px-4 py-2 rounded-full transition-colors">
          {grabbing ? <Loader2 size={15} className="animate-spin" /> : <Download size={15} />} <span className="hidden sm:inline">Grab media</span>
        </button>
      </div>

      {/* screen */}
      <div
        className={`relative bg-black border-x border-b border-[#1C1C1F] rounded-b-xl overflow-hidden ${focused ? "ring-2 ring-[#0066FF]" : ""}`}
        style={{ aspectRatio: `${VW} / ${VH}` }}
        onWheel={onWheel}
        tabIndex={0}
      >
        {/* hidden capture field: focusing it (on tap or via Keyboard button) opens the mobile keyboard;
            we forward its keystrokes to the remote page. pointer-events:none so taps still hit the image. */}
        <textarea
          ref={kbdRef}
          data-testid="live-browser-keyinput"
          autoCapitalize="off"
          autoCorrect="off"
          autoComplete="off"
          spellCheck={false}
          inputMode="text"
          aria-label="Keyboard input for the live page"
          className="absolute top-0 left-0 w-full h-full resize-none border-0 bg-transparent text-transparent caret-transparent"
          style={{ opacity: 0, pointerEvents: "none", fontSize: 16 }}
          onChange={() => {}}
        />
        {starting || (!frame && !startErr) ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center text-[#52525B] px-6 text-center">
            <Loader2 className="animate-spin text-[#0066FF] mb-3" size={34} />
            <p className="text-sm">{starting ? "Booting a fresh browser…" : "Loading…"}</p>
            <p className="text-xs text-[#6b6e73] mt-1">First launch after a deploy can take up to a minute.</p>
          </div>
        ) : startErr ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center text-center px-6" data-testid="live-browser-error">
            <Power className="text-[#E60023] mb-3" size={34} />
            <p className="text-[#FFFFFF] font-semibold mb-1">The live browser isn't ready yet</p>
            <p className="text-[#A1A1AA] text-sm max-w-md mb-4">{startErr}</p>
            <button data-testid="live-browser-retry" onClick={startSession} className="flex items-center gap-2 bg-[#0066FF] hover:bg-[#0055CC] text-white text-sm font-semibold px-5 py-2.5 rounded-full transition-colors">
              <RotateCw size={15} /> Retry
            </button>
          </div>
        ) : (
          <>
            <img
              ref={imgRef}
              data-testid="live-browser-screen"
              src={frame}
              alt="live browser"
              draggable={false}
              onClick={onScreenClick}
              className="w-full h-full object-contain select-none cursor-pointer"
            />
            {!focused && (
              <div className="absolute bottom-3 left-1/2 -translate-x-1/2 bg-black/70 text-white text-xs px-3 py-1.5 rounded-full flex items-center gap-1.5 pointer-events-none">
                <MousePointerClick size={13} /> Tap the page to click & type
              </div>
            )}
          </>
        )}
      </div>

      <p className="text-[#52525B] text-[11px] mt-2 flex items-center gap-1.5">
        <Power size={12} /> This is a private, throwaway browser running on our server. Your logins stay in this session only and it closes when you leave.
      </p>

      {/* grab drawer */}
      {items !== null && (
        <div className="fixed inset-0 z-[60] bg-black/70 flex items-end sm:items-center justify-center p-0 sm:p-4" data-testid="live-browser-grid-modal">
          <div className="bg-[#0A0A0A] border border-[#1C1C1F] w-full sm:max-w-4xl max-h-[88vh] rounded-t-2xl sm:rounded-2xl flex flex-col overflow-hidden">
            <div className="flex items-center justify-between gap-3 px-4 py-3 border-b border-[#1C1C1F]">
              <h3 className="text-[#FFFFFF] font-semibold flex items-center gap-2"><Download size={17} className="text-[#0066FF]" /> Grab media from this page</h3>
              <button onClick={() => setItems(null)} className="w-8 h-8 rounded-full hover:bg-[#141414] flex items-center justify-center text-[#FFFFFF]"><X size={18} /></button>
            </div>
            <div className="flex flex-wrap items-center gap-3 px-4 py-3 border-b border-[#1C1C1F]">
              <button data-testid="live-browser-select-all" onClick={() => setSelected(allSel ? new Set() : new Set(items.map((i) => i.key)))} className="text-xs font-semibold border border-[#1C1C1F] text-[#FFFFFF] hover:border-[#0066FF] px-3 py-2 rounded-md transition-colors">{allSel ? "Deselect all" : "Select all"}</button>
              <span className="text-xs text-[#A1A1AA]">{selected.size} / {items.length} selected</span>
              <input data-testid="live-browser-tags" value={tags} onChange={(e) => setTags(e.target.value)} placeholder="Tags (comma separated)" className="flex-1 min-w-[160px] bg-[#141414] rounded-md px-3 py-2 text-xs text-[#FFFFFF] placeholder:text-[#52525B] focus:outline-none" />
              <button data-testid="live-browser-private-toggle" onClick={() => setPriv((p) => !p)} className={`flex items-center gap-1.5 text-xs font-semibold border px-3 py-2 rounded-md transition-colors ${priv ? "border-[#0066FF] text-[#0066FF] bg-[#0066FF]/10" : "border-[#1C1C1F] text-[#A1A1AA]"}`}>{priv ? <EyeOff size={13} /> : <Eye size={13} />} {priv ? "Private drafts" : "Public"}</button>
              <button data-testid="live-browser-import" onClick={doImport} disabled={importing || selected.size === 0} className="bg-[#0066FF] hover:bg-[#0055CC] disabled:opacity-50 text-white text-sm font-semibold px-4 py-2 rounded-md flex items-center gap-2 transition-colors">{importing ? <Loader2 size={15} className="animate-spin" /> : <Download size={15} />} Import {selected.size || ""}</button>
            </div>
            <div className="overflow-y-auto p-4 custom-scrollbar">
              {items.length === 0 ? (
                <p className="text-[#52525B] text-sm text-center py-10">No images or videos found on this page.</p>
              ) : (
                <div className="grid grid-cols-3 sm:grid-cols-4 md:grid-cols-5 gap-3">
                  {items.map((it) => {
                    const sel = selected.has(it.key);
                    return (
                      <button key={it.key} onClick={() => toggle(it.key)} data-testid={`live-browser-item-${it.key}`} className={`relative group text-left rounded-lg overflow-hidden bg-black aspect-[3/4] border transition-all ${sel ? "border-[#0066FF] ring-1 ring-[#0066FF]" : "border-[#1C1C1F] hover:border-[#52525B]"}`}>
                        {it.thumb ? (
                          <img src={it.thumb} alt={it.name} loading="lazy" referrerPolicy="no-referrer" className="w-full h-full object-cover" />
                        ) : (
                          <div className="w-full h-full flex items-center justify-center text-[#141414]">{it.type === "image" ? <ImageIcon size={30} /> : <Film size={30} />}</div>
                        )}
                        <div className="absolute top-1.5 left-1.5 bg-black/70 text-white px-1.5 py-0.5 rounded text-[9px] font-mono flex items-center gap-1">{it.type === "image" ? <ImageIcon size={9} /> : <Film size={9} />} {it.type === "image" ? "IMG" : "VID"}</div>
                        <div className={`absolute top-1.5 right-1.5 w-6 h-6 rounded flex items-center justify-center border transition-all ${sel ? "bg-[#0066FF] border-[#0066FF]" : "bg-black/60 border-[#52525B] group-hover:border-white"}`}>{sel && <Check size={14} className="text-white" />}</div>
                        <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 to-transparent p-1.5 pt-5"><p className="text-white text-[10px] truncate">{it.name}</p></div>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
