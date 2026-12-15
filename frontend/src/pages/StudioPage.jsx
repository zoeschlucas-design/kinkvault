import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useNavigationType, useParams, useSearchParams } from "react-router-dom";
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
  const location = useLocation();
  const navigationType = useNavigationType();
  const scrollKey = "studio-position:" + location.key;
  const collectionId = params.get("collection");
  const search = params.get("q") || "";
  const listView = params.get("view") === "list";
  const sort = SORTS.find(([key]) => key === params.get("sort"))?.[0] || "recent";
  const kind = KINDS.find(([key]) => key === params.get("kind"))?.[0] || "all";
  const requestedPage = Number(params.get("page"));
  const page = Number.isSafeInteger(requestedPage) && requestedPage > 0 && requestedPage <= 100000 ? requestedPage : 1;
  const setListing = (nextSort, nextKind, nextPage, options = {}) => {
    const query = {};
    if (nextSort !== "recent") query.sort = nextSort;
    if (nextKind !== "all") query.kind = nextKind;
    if (nextPage > 1) query.page = nextPage;
    const selected = options.collection === undefined ? collectionId : options.collection;
    const term = options.search ?? search;
    if (selected) query.collection = selected;
    if (term && !selected) query.q = term;
    if (options.list ?? listView) query.view = "list";
    setParams(query);
    window.scrollTo({ top: 0 });
  };
  const [collections, setCollections] = useState([]);
  const [collection, setCollection] = useState(null);
  const [mediaCounts, setMediaCounts] = useState({});
  const [filteredTotal, setFilteredTotal] = useState(0);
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
      signal: request.signal, params: { sort, media_type: kind, limit: PAGE, skip: (page - 1) * PAGE,
        collection: collectionId || undefined, q: search || undefined, browse: !collectionId && !search },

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
      setCollection(data.collection || null);
      setCollections(data.collections || []);
      setMediaCounts(data.media_counts || {});
      setFilteredTotal(data.filtered_total ?? data.total ?? 0);
      setItems(data.items || []);
      setState("ready");
      document.title = data.studio.name + " — Studios — KinkVault";
    }).catch((e) => {
      if (!request.signal.aborted) setState(e?.response?.status === 404 ? "missing" : "error");
    });
    return () => request.abort();
  }, [slug, sort, kind, page, reload, setParams, collectionId, search]);

  useEffect(() => {
    if (state !== "ready" || navigationType !== "POP") return undefined;
    try {
      const position = sessionStorage.getItem(scrollKey);
      if (position !== null) {
        sessionStorage.removeItem(scrollKey);
        const frame = requestAnimationFrame(() => window.scrollTo({ top: Number(position) }));
        return () => cancelAnimationFrame(frame);
      }
    } catch { /* Storage may be unavailable in private browsing. */ }
    return undefined;
  }, [state, navigationType, scrollKey]);

  const rememberPosition = (event) => {
    if (!event.target.closest("a")) return;
    try { sessionStorage.setItem(scrollKey, String(window.scrollY)); }
    catch { /* Navigation still works when storage is unavailable. */ }
  };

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
      {collection ? (
        <section className="mb-4">
          <button type="button" className="kv-button" onClick={() => setListing(sort, "all", 1, { collection: null })}>
            Back to {studio.name}
          </button>
          <h2 className="mt-3 text-xl font-semibold">{collection.name}</h2>
        </section>
      ) : (
        <>
          <form className="flex flex-wrap gap-2 mb-4" key={search} onSubmit={(event) => {
            event.preventDefault();
            const term = new FormData(event.currentTarget).get("search").trim();
            setListing(sort, kind, 1, { search: term });
          }}>
            <input name="search" type="search" maxLength={120} defaultValue={search}
              aria-label="Search this studio" placeholder="Search titles and tags"
              className="kv-input flex-1 min-w-0" />
            <button type="submit" className="kv-button">Search</button>
            {search && <button type="button" className="kv-button" onClick={() => setListing(sort, kind, 1, { search: "" })}>Clear</button>}
          </form>
          {collections.length > 0 && (
            <details className="mb-4 rounded-xl border border-white/10 p-3">
              <summary className="cursor-pointer font-semibold">Collections ({collections.length})</summary>
              <div className="mt-3 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
                {collections.map((group) => (
                  <button key={group.id} type="button" className="rounded-lg border border-white/10 p-3 text-left"
                    onClick={() => setListing(sort, group.videos ? "video" : "photo", 1, { collection: group.id })}>
                    <span className="block font-semibold">{group.name}</span>
                    <span className="text-xs opacity-70">{group.photos} photos · {group.videos} videos</span>
                  </button>
                ))}
              </div>
            </details>
          )}
        </>
      )}
      <div className="flex flex-wrap items-center gap-2 mb-4">
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Show photos or videos">
          {(collection ? KINDS.slice(1) : KINDS).map(([key, label]) => {
            const count = collection ? (key === "photo" ? collection.photos : collection.videos)
              : key === "all" || search ? null : (mediaCounts[key === "photo" ? "image" : "video"] || 0);
            const selected = kind === key || (collection && kind === "all" && key === (collection.videos ? "video" : "photo"));
            return <button key={key} type="button" onClick={() => setListing(sort, key, 1)}
              aria-pressed={selected} data-testid={"studio-kind-" + key}
              className={pageButton + (selected ? " bg-white text-black" : "")}>{label}{count !== null ? ` (${count})` : ""}</button>;
          })}
        </div>
        {!collection && <div className="flex flex-wrap gap-1.5" role="group" aria-label="Sort posts">
          {SORTS.map(([key, label]) => (
            <button key={key} type="button" onClick={() => setListing(key, kind, 1)} aria-pressed={sort === key}
              className={pageButton + (sort === key ? " bg-[#0066FF]" : "")}>{label}</button>
          ))}
        </div>}
        <button type="button" className="kv-button" onClick={() => setListing(sort, kind, page, { list: !listView })}>
          {listView ? "Grid view" : "List view"}
        </button>
        {search && <span className="text-xs opacity-70" role="status">{filteredTotal} results</span>}
      </div>
      {items.length ? (
        listView ? (
          <ul className="space-y-2" onClickCapture={rememberPosition}>
            {items.map((item) => (
              <li key={item.id}>
                <Link to={`/media/${item.id}`} className="flex items-center gap-3 rounded-lg border border-white/10 p-2">
                  {(item.thumb_url || item.media_type === "image") &&
                    <img src={mediaSrc(item.thumb_url || item.url)} className="h-12 w-16 rounded object-cover" loading="lazy" alt="" />}
                  <span className="min-w-0 break-words">
                    <span className="block font-semibold">{item.title || "Untitled"}</span>
                    <span className="text-xs opacity-70">{item.media_type === "video" ? "Video" : "Photo"}</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <div className={collection ? "grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2 sm:gap-3" :
            "columns-2 sm:columns-3 lg:columns-4 xl:columns-5 gap-2 sm:gap-3"}
            data-testid="studio-grid" onClickCapture={rememberPosition}>
            {items.map((it, i) => <MediaCard key={it.id} item={it} index={i} />)}
          </div>
        )
      ) : (
        <div className="border border-dashed border-[#1C1C1F] rounded-2xl py-20 text-center text-[#52525B] font-mono text-xs uppercase tracking-widest">{search ? "No matching posts" : kind === "photo" ? "No public photos" : kind === "video" ? "No public videos" : "No public posts yet"}</div>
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
