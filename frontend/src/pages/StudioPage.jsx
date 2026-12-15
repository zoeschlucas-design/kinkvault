import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import api, { mediaSrc } from "../lib/api";
import MediaCard from "../components/MediaCard";
import { Loader2, Film, ArrowLeft, Pencil } from "lucide-react";

const PAGE = 60;
const SORTS = [["recent", "Newest"], ["popular", "Popular"], ["oldest", "Oldest"], ["title", "A–Z"]];
const KINDS = [["all", "All"], ["photo", "Photos"], ["video", "Videos"]];

export default function StudioPage() {
  const { slug } = useParams();
  const [params, setParams] = useSearchParams();
  const sort = SORTS.find(([key]) => key === params.get("sort"))?.[0] || "recent";
  const kind = KINDS.find(([key]) => key === params.get("kind"))?.[0] || "all";
  const requestedPage = Number(params.get("page"));
  const page = Number.isSafeInteger(requestedPage) && requestedPage > 0 && requestedPage <= 100000 ? requestedPage : 1;
  const setListing = (nextSort, nextKind, nextPage) => {
    const query = {};
    if (nextSort !== "recent") query.sort = nextSort;
    if (nextKind !== "all") query.kind = nextKind;
    if (nextPage > 1) query.page = nextPage;
    setParams(query);
    window.scrollTo({ top: 0 });
  };
  const [studio, setStudio] = useState(null);
  const [items, setItems] = useState([]);
  const [state, setState] = useState("loading");
  const [pageCount, setPageCount] = useState(1);
  const { user } = useAuth();
  const navigate = useNavigate();
  const isAdmin = user?.role === "admin";
  const [panel, setPanel] = useState(false);
  const [target, setTarget] = useState("");
  const [includeLocked, setIncludeLocked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);
  const [reload, setReload] = useState(0);

  const submitMerge = async (e) => {
    e.preventDefault();
    const name = target.trim();
    if (!name || busy) return;
    setBusy(true); setMsg(null);
    try {
      const { data } = await api.post("/admin/studios/merge", { source_studio: studio.name, target_studio: name, include_locked: includeLocked });
      setPanel(false); setReload((n) => n + 1);
      navigate("/studios/" + encodeURIComponent(data.target.slug), { replace: true });
    } catch (err) {
      setMsg(err?.response?.data?.detail || "Could not update this studio. Try again.");
    } finally { setBusy(false); }
  };

  useEffect(() => {
    const request = new AbortController();
    setState("loading");
    setItems([]);
    api.get("/studios/" + encodeURIComponent(slug), {
      signal: request.signal, params: { sort, media_type: kind, limit: PAGE, skip: (page - 1) * PAGE },
    }).then(({ data }) => {
      if (request.signal.aborted) return;
      const pages = Math.max(1, Math.ceil((data.filtered_total ?? data.total ?? 0) / PAGE));
      if (page > pages) {
        setParams((current) => {
          const next = new URLSearchParams(current);
          if (pages === 1) next.delete("page");
          else next.set("page", pages);
          return next;
        }, { replace: true });
        return;
      }
      setPageCount(pages);
      setStudio(data.studio);
      setItems(data.items || []);
      setState("ready");
      document.title = data.studio.name + " — Studios — KinkVault";
    }).catch((e) => {
      if (!request.signal.aborted) setState(e?.response?.status === 404 ? "missing" : "error");
    });
    return () => request.abort();
  }, [slug, sort, kind, page, reload, setParams]);

  const nearby = [1, page - 1, page, page + 1, pageCount];
  const pages = [...new Set(nearby.filter((number) => number >= 1 && number <= pageCount))].sort((a, b) => a - b);
  const pageButton = "min-w-10 h-11 px-2.5 rounded-xl border border-white/10 text-xs font-mono text-white disabled:opacity-40";

  const back = <Link to="/studios" className="inline-flex items-center gap-1.5 min-h-[44px] text-[#A1A1AA] hover:text-white text-xs font-mono uppercase tracking-wider" data-testid="studio-back"><ArrowLeft size={14} /> All studios</Link>;

  if (state === "loading") return <div className="flex justify-center py-32" role="status"><Loader2 className="animate-spin text-[#0066FF]" size={30} aria-label="Loading" /></div>;
  if (state !== "ready") return (
    <div className="max-w-[1200px] mx-auto px-4 sm:px-6 pt-16 pb-16 text-center" data-testid="studio-404">
      <p className="py-24 text-[#52525B] font-mono text-sm">{state === "missing" ? "Studio not found." : "This studio could not load. Try again."}</p>
      {back}
    </div>
  );

  const hero = items.find((i) => i.thumb_url || i.media_type === "image");
  const heroSrc = hero ? mediaSrc(hero.thumb_url || hero.url) : null;

  return (
    <div className="max-w-[1200px] mx-auto px-4 sm:px-6 pt-14 pb-16" data-testid="studio-page">
      {back}
      <div className="relative rounded-3xl overflow-hidden mt-2 mb-6 h-44 sm:h-64 border border-white/10 bg-[#0B0B0D] shadow-[0_30px_80px_-30px_rgba(0,0,0,1)]" data-testid="studio-hero">
        {heroSrc && <img src={heroSrc} alt="" className="absolute inset-0 w-full h-full object-cover scale-105" />}
        <div className="absolute inset-0 bg-gradient-to-t from-black via-black/55 to-black/10" />
        {isAdmin && (
          <button type="button" onClick={() => { setTarget(studio.name); setMsg(null); setPanel((v) => !v); }} data-testid="studio-admin-toggle" aria-expanded={panel}
            className="absolute top-3 right-3 z-10 inline-flex items-center gap-1.5 h-11 px-3.5 rounded-xl bg-black/60 backdrop-blur border border-white/20 text-white text-xs font-mono uppercase tracking-wider"><Pencil size={14} /> Rename / Merge</button>
        )}
        <div className="relative h-full flex flex-col justify-end p-5 sm:p-8">
          <span className="mb-2 w-fit inline-flex items-center gap-1 text-[10px] font-mono uppercase tracking-widest text-[var(--kv-link)] bg-[rgb(0_102_255_/_0.15)] border border-[rgb(106_168_255_/_0.30)] px-2 py-0.5 rounded-full"><Film size={11} /> Studio</span>
          <h1 className="font-heading text-4xl sm:text-6xl uppercase tracking-tighter text-white drop-shadow-lg break-words">{studio.name}</h1>
          <p className="text-[#D4D4D8] text-sm mt-1">{studio.count} public post{studio.count === 1 ? "" : "s"}</p>
        </div>
      </div>
      {isAdmin && panel && (
        <form onSubmit={submitMerge} className="mb-4 p-4 rounded-2xl border border-white/10 bg-[#0B0B0D] space-y-3" data-testid="studio-admin-panel">
          <label className="block text-xs font-mono uppercase tracking-wider text-[#A1A1AA]" htmlFor="studio-target">New name, or another studio to merge into</label>
          <input id="studio-target" value={target} onChange={(e) => setTarget(e.target.value)} maxLength={60} autoComplete="off" autoCapitalize="none" enterKeyHint="done"
            className="w-full h-12 px-3 rounded-xl bg-[#141414] border border-[#27272A] text-white text-base focus:outline-none focus:border-[#0066FF]" data-testid="studio-target-input" />
          <p className="text-[11px] text-[#71717A]">If that name already belongs to another studio, these posts join it. Applies to every spelling of this studio, including private posts.</p>
          <label className="flex items-center gap-3 min-h-[44px] text-sm text-[#D4D4D8]">
            <input type="checkbox" checked={includeLocked} onChange={(e) => setIncludeLocked(e.target.checked)} className="w-5 h-5" data-testid="studio-include-locked" />
            Include posts with a locked studio
          </label>
          {msg && <p className="text-sm text-red-400" role="alert" data-testid="studio-admin-error">{msg}</p>}
          <div className="flex gap-2">
            <button type="submit" disabled={busy || !target.trim()} className="h-11 px-5 rounded-xl bg-[#0066FF] text-white text-xs font-mono uppercase tracking-wider disabled:opacity-50" data-testid="studio-admin-apply">{busy ? "Saving…" : "Apply"}</button>
            <button type="button" onClick={() => setPanel(false)} className="h-11 px-5 rounded-xl bg-[#141414] border border-[#1C1C1F] text-[#A1A1AA] text-xs font-mono uppercase tracking-wider">Cancel</button>
          </div>
        </form>
      )}
      <div className="flex flex-wrap items-center gap-1.5 mb-4">
      <div className="flex gap-1.5" role="group" aria-label="Show photos or videos">
        {KINDS.map(([key, label]) => (
          <button key={key} type="button" onClick={() => setListing(sort, key, 1)} aria-pressed={kind === key} data-testid={"studio-kind-" + key}
            className={"h-11 px-3.5 rounded-xl text-xs font-mono uppercase tracking-wider border transition-colors " + (kind === key ? "bg-white border-white text-black" : "bg-[#141414]/80 border-[#1C1C1F] text-[#A1A1AA] hover:text-white")}>{label}</button>
        ))}
      </div>
      <span className="hidden sm:block w-px h-6 bg-[#27272A] mx-1" aria-hidden="true" />
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Sort posts">
        {SORTS.map(([key, label]) => (
          <button key={key} type="button" onClick={() => setListing(key, kind, 1)} aria-pressed={sort === key}
            className={"h-11 px-3.5 rounded-xl text-xs font-mono uppercase tracking-wider border transition-colors " + (sort === key ? "bg-[#0066FF] border-[#0066FF] text-white" : "bg-[#141414]/80 border-[#1C1C1F] text-[#A1A1AA] hover:text-white")}>{label}</button>
        ))}
      </div>
      </div>
      {items.length ? (
        <div className="columns-2 sm:columns-3 lg:columns-4 xl:columns-5 gap-2 sm:gap-3" data-testid="studio-grid">
          {items.map((it, i) => <MediaCard key={it.id} item={it} index={i} />)}
        </div>
      ) : (
        <div className="border border-dashed border-[#1C1C1F] rounded-2xl py-20 text-center text-[#52525B] font-mono text-xs uppercase tracking-widest">{kind === "photo" ? "No public photos in this studio" : kind === "video" ? "No public videos in this studio" : "No public posts yet"}</div>
      )}
      {pageCount > 1 && (
        <nav className="flex flex-wrap items-center justify-center gap-1.5 mt-6" aria-label="Studio pages">
          <button type="button" className={pageButton} disabled={page === 1}
            onClick={() => setListing(sort, kind, page - 1)}>Previous</button>
          {pages.map((number, index) => (
            <span className="inline-flex items-center gap-1.5" key={number}>
              {index > 0 && number > pages[index - 1] + 1 && <span aria-hidden="true">…</span>}
              <button type="button" className={pageButton + (number === page ? " bg-[#0066FF]" : "")}
                aria-label={"Page " + number} aria-current={number === page ? "page" : undefined}
                onClick={() => { if (number !== page) setListing(sort, kind, number); }}>{number}</button>
            </span>
          ))}
          <button type="button" className={pageButton} disabled={page === pageCount}
            onClick={() => setListing(sort, kind, page + 1)}>Next</button>
        </nav>
      )}
    </div>
  );
}
