import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useNavigationType, useParams, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import api, { formatApiError, mediaSrc } from "../lib/api";
import MediaCard from "../components/MediaCard";
import { Loader2, Film, ArrowLeft, Pencil } from "lucide-react";
import { toast } from "sonner";
import { CollectionCards, CollectionDialog, collectionPath } from "./StudioCollectionControls";

const PAGE = 60;
const SORTS = [["recent", "Newest"], ["popular", "Popular"], ["oldest", "Oldest"], ["title", "A–Z"]];
const KINDS = [["all", "All"], ["photo", "Photos"], ["video", "Videos"]];

export default function StudioPage() {
  const { slug, collectionId: pathCollection } = useParams();
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const navigationType = useNavigationType();
  const scrollKey = "studio-position:" + location.key;
  const collectionId = pathCollection || params.get("collection");
  const search = params.get("q") || "";
  const listView = params.get("view") === "list";
  const sortOptions = collectionId ? [["sequence", "File order"], ...SORTS] : SORTS;
  const sort = sortOptions.find(([key]) => key === params.get("sort"))?.[0] || (collectionId ? "sequence" : "recent");
  const kind = KINDS.find(([key]) => key === params.get("kind"))?.[0] || "all";
  const requestedPage = Number(params.get("page"));
  const page = Number.isSafeInteger(requestedPage) && requestedPage > 0 && requestedPage <= 100000 ? requestedPage : 1;
  const setListing = (nextSort, nextKind, nextPage, options = {}) => {
    const query = {};
    if (nextSort !== (collectionId ? "sequence" : "recent")) query.sort = nextSort;
    if (nextKind !== "all") query.kind = nextKind;
    if (nextPage > 1) query.page = nextPage;
    const term = options.search ?? search;
    if (term) query.q = term;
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

  const [revision, setRevision] = useState(null);
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState(new Set());
  const [control, setControl] = useState(null);
  const [working, setWorking] = useState(false);
  const studioUrl = "/studios/" + encodeURIComponent(slug);

  useEffect(() => {
    setSelected(new Set());
    setSelecting(false);
    setControl(null);
  }, [slug, collectionId]);

  const manage = (mode, group = null) => setControl({ mode, group });
  const runCollectionAction = async (payload) => {
    if (working || revision === null) throw new Error("Wait for the studio to finish loading.");
    setWorking(true);
    try {
      const { data } = await api.post("/admin" + studioUrl + "/collections", { ...payload, revision });
      if (payload.action === "suggestions" || payload.action === "selection") return data;
      if (payload.action === "move_studio") {
        navigate(collectionPath(data.studio, data.id), { replace: true });
      } else if (collectionId && payload.action === "delete") {
        navigate(studioUrl, { replace: true });
      } else if (collectionId && payload.action === "merge" && payload.source === collectionId) {
        navigate(collectionPath(slug, data.id), { replace: true });
      } else {
        setRevision(data.revision);
        setReload((value) => value + 1);
      }
      setSelected(new Set());
      toast.success("Collection updated");
      return data;
    } catch (error) {
      if (error.response?.status === 409) setReload((value) => value + 1);
      throw new Error(formatApiError(error.response?.data?.detail) || "Could not update the collection.");
    } finally {
      setWorking(false);
    }
  };
  const quickAction = (payload) => runCollectionAction(payload).catch((error) => toast.error(error.message));
  const toggle = (id) => setSelected((current) => {
    const next = new Set(current);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    return next;
  });
  const selectResults = async () => {
    try {
      const data = await runCollectionAction({ action: "selection", id: collectionId, kind, q: search });
      setSelected(new Set(data.media));
    } catch (error) { toast.error(error.message); }
  };
  const checkbox = (item) => selecting && (
    <label className="inline-flex items-center gap-2 min-h-11 px-2 text-xs text-white" title={item.title}>
      <input type="checkbox" className="h-5 w-5" checked={selected.has(item.id)}
        onChange={() => toggle(item.id)} aria-label={"Select " + (item.title || "media")} />
      Select
    </label>
  );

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
    const endpoint = collectionId ? collectionPath(slug, collectionId) : studioUrl;
    api.get(endpoint, {
      signal: request.signal, params: { sort, media_type: kind, limit: PAGE, skip: (page - 1) * PAGE,
        q: search || undefined, browse: !collectionId },

    }).then(({ data }) => {
      if (request.signal.aborted) return;
      if (data.redirect) {
        navigate(collectionPath(data.redirect.studio, data.redirect.id), { replace: true });
        return;
      }
      if (collectionId && !pathCollection) {
        const next = new URLSearchParams(window.location.search);
        next.delete("collection");
        navigate({ pathname: endpoint, search: next.toString() }, { replace: true });
        return;
      }
      setRevision(data.revision ?? null);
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
      document.title = (data.collection?.name || data.studio.name) + " — Studios — KinkVault";
    }).catch((e) => {
      if (!request.signal.aborted) setState(e?.response?.status === 404 ? "missing" : "error");
    });
    return () => request.abort();
  }, [slug, sort, kind, page, reload, setParams, collectionId, search, pathCollection, navigate, studioUrl]);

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

  const back = <Link to={collectionId ? studioUrl : "/studios"} className="inline-flex items-center gap-1.5 min-h-[44px] text-[#A1A1AA] hover:text-white text-xs font-mono uppercase tracking-wider" data-testid="studio-back"><ArrowLeft size={14} /> {collectionId ? (studio?.name || "Back to studio") : "All studios"}</Link>;

  if (state === "loading") return <div className="flex justify-center py-32" role="status"><Loader2 className="animate-spin text-[#0066FF]" size={30} aria-label="Loading" /></div>;
  if (state !== "ready") return (
    <div className="max-w-[1200px] mx-auto px-4 sm:px-6 pt-16 pb-16 text-center" data-testid="studio-404">
      <p className="py-24 text-[#52525B] font-mono text-sm">{state === "missing" ? (collectionId ? "Collection not found." : "Studio not found.") : "This studio could not load. Try again."}</p>
      {back}
    </div>
  );

  const hero = items.find((i) => i.thumb_url || i.media_type === "image");
  const heroSrc = collection ? (collection.cover_url && mediaSrc(collection.cover_url)) : (hero ? mediaSrc(hero.thumb_url || hero.url) : null);

  return (
    <div className="max-w-[1200px] mx-auto px-4 sm:px-6 pt-14 pb-16" data-testid="studio-page">
      {back}
      <div className="relative rounded-3xl overflow-hidden mt-2 mb-6 h-44 sm:h-64 border border-white/10 bg-[#0B0B0D] shadow-[0_30px_80px_-30px_rgba(0,0,0,1)]" data-testid="studio-hero">
        {heroSrc && <img src={heroSrc} loading="lazy" decoding="async" alt="" className="absolute inset-0 w-full h-full object-cover scale-105" />}
        <div className="absolute inset-0 bg-gradient-to-t from-black via-black/55 to-black/10" />
        {isAdmin && (
          <button type="button" onClick={() => { if (collection) manage("edit", collection); else { setTarget(studio.name); setMsg(null); setPanel((v) => !v); } }} data-testid="studio-admin-toggle" aria-expanded={panel}
            className="absolute top-3 right-3 z-10 inline-flex items-center gap-1.5 h-11 px-3.5 rounded-xl bg-black/60 backdrop-blur border border-white/20 text-white text-xs font-mono uppercase tracking-wider"><Pencil size={14} /> {collection ? "Manage collection" : "Rename / Merge"}</button>
        )}
        <div className="relative h-full flex flex-col justify-end p-5 sm:p-8">
          <span className="mb-2 w-fit inline-flex items-center gap-1 text-[10px] font-mono uppercase tracking-widest text-[var(--kv-link)] bg-[rgb(0_102_255_/_0.15)] border border-[rgb(106_168_255_/_0.30)] px-2 py-0.5 rounded-full"><Film size={11} /> {collection ? studio.name : "Studio"}</span>
          <h1 className="font-heading text-4xl sm:text-6xl uppercase tracking-tighter text-white drop-shadow-lg break-words">{collection?.name || studio.name}</h1>
          <p className="text-[#D4D4D8] text-sm mt-1">{collection ? `${collection.photos} photos · ${collection.videos} videos · ${collection.total} total` : `${studio.count} public post${studio.count === 1 ? "" : "s"}`}</p>
        </div>
      </div>
      {isAdmin && !collection && panel && (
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
      {collection && collection.description && <p className="mb-5 whitespace-pre-wrap break-words text-[#D4D4D8]">{collection.description}</p>}
      {!collection && <>
        <section className="mb-8" aria-labelledby="studio-collections-heading">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 id="studio-collections-heading" className="text-xl font-heading text-white">Collections</h2>
            {isAdmin && <button type="button" className="kv-button" onClick={() => manage("create")}>Create collection</button>}
          </div>
          {collections.length ? <CollectionCards slug={slug} collections={collections}
            manage={isAdmin ? manage : null} onNavigate={rememberPosition} /> :
            <p className="text-sm text-[#A1A1AA]">No collections yet.</p>}
        </section>
        <h2 className="mb-3 text-xl font-heading text-white">All Media</h2>
      </>}
      <form className="flex flex-wrap gap-2 mb-4" key={search} onSubmit={(event) => {
        event.preventDefault();
        const term = new FormData(event.currentTarget).get("search").trim();
        setListing(sort, kind, 1, { search: term });
      }}>
        <input name="search" type="search" maxLength={120} defaultValue={search}
          aria-label={collection ? "Search this collection" : "Search this studio"} placeholder="Search titles, filenames and tags"
          className="kv-input flex-1 min-w-0" />
        <button type="submit" className="kv-button">Search</button>
        {search && <button type="button" className="kv-button" onClick={() => setListing(sort, kind, 1, { search: "" })}>Clear</button>}
      </form>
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
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Sort posts">
          {sortOptions.map(([key, label]) => (
            <button key={key} type="button" onClick={() => setListing(key, kind, 1)} aria-pressed={sort === key}
              className={pageButton + (sort === key ? " bg-[#0066FF]" : "")}>{label}</button>
          ))}
        </div>
        <button type="button" className="kv-button" onClick={() => setListing(sort, kind, page, { list: !listView })}>
          {listView ? "Grid view" : "List view"}
        </button>
        {search && <span className="text-xs opacity-70" role="status">{filteredTotal} results</span>}
      </div>
      {isAdmin && <div className="mb-4 flex flex-wrap items-center gap-2">
        <button type="button" className="kv-button" aria-pressed={selecting} onClick={() => {
          if (selecting) setSelected(new Set());
          setSelecting(!selecting);
        }}>{selecting ? "Exit selection" : "Select media"}</button>
        {selecting && <>
          <button type="button" className="kv-button" disabled={working || !filteredTotal} onClick={selectResults}>Select all results</button>
          <button type="button" className="kv-button" disabled={!items.length} onClick={() =>
            setSelected((current) => new Set([...current, ...items.map((item) => item.id)]))}>Select page</button>
          <span role="status" className="text-sm">{selected.size} selected</span>
          {selected.size > 0 && <>
            <button type="button" className="kv-button" onClick={() => setSelected(new Set())}>Clear selection</button>
            <button type="button" className="kv-button" onClick={() => manage("create")}>Create from selection</button>
            <button type="button" className="kv-button" disabled={!collections.length} onClick={() => manage("add")}>Add to collection</button>
            <button type="button" className="kv-button" disabled={!collections.length} onClick={() => manage("move")}>Move to collection</button>
            {collection && <>
              <button type="button" className="kv-button" disabled={working} onClick={() =>
                quickAction({ action: "remove", id: collection.id, media: [...selected] })}>Remove selected</button>
              <button type="button" className="kv-button" disabled={working} onClick={() =>
                quickAction({ action: "unlock", id: collection.id, media: [...selected] })}>Unlock assignments</button>
            </>}
            <button type="button" className="kv-button" onClick={() => manage("suggestions")}>AI suggestions</button>
          </>}
        </>}
      </div>}
      {control && <CollectionDialog key={control.mode + (control.group?.id || "")} control={control} close={() => setControl(null)}
        collections={collections} selected={selected} items={collection?.id === control.group?.id ? items : []}
        run={runCollectionAction} pending={working} onEdit={manage} />}
      {items.length ? (
        listView ? (
          <ul className="space-y-2" onClickCapture={rememberPosition}>
            {items.map((item) => (
              <li key={item.id}>
                {checkbox(item)}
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
            {items.map((it) => <div className="break-inside-avoid" key={it.id}>{checkbox(it)}<MediaCard item={it} /></div>)}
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
