import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import api, { formatApiError, mediaSrc } from "../lib/api";

const MAX_SELECTION = 200;

export default function StudioManager() {
  const [studios, setStudios] = useState([]);
  const [studio, setStudio] = useState("");
  const [mediaType, setMediaType] = useState("all");
  const [scope, setScope] = useState("available");
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [pages, setPages] = useState([null]);
  const [page, setPage] = useState({ items: [], next: null });
  const [selected, setSelected] = useState(new Set());
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const before = pages.at(-1);
  const activeStudio = studios.find((entry) => entry.id === studio);

  useEffect(() => {
    const controller = new AbortController();
    api.get("/admin/studios", { signal: controller.signal }).then(({ data }) => {
      setStudios(data);
      setStudio((current) => current || data[0]?.id || "");
    }).catch((err) => {
      if (!controller.signal.aborted) setError(formatApiError(err.response?.data?.detail));
    });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!studio) return undefined;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    api.get("/admin/studio-media", {
      params: { studio, media_type: mediaType, scope, q: query, before },
      signal: controller.signal,
    }).then(({ data }) => setPage(data)).catch((err) => {
      if (!controller.signal.aborted) {
        setPage({ items: [], next: null });
        setError(formatApiError(err.response?.data?.detail));
      }
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [studio, mediaType, scope, query, before, refresh]);

  const resetView = () => {
    setPages([null]);
    setSelected(new Set());
    setPage({ items: [], next: null });
  };

  const select = (ids) => {
    const next = new Set(selected);
    if (ids.every((id) => next.has(id))) ids.forEach((id) => next.delete(id));
    else ids.forEach((id) => next.add(id));
    if (next.size > MAX_SELECTION) return toast.error(`Select up to ${MAX_SELECTION} items at a time.`);
    setSelected(next);
  };

  const assign = async () => {
    setBusy(true);
    try {
      const { data } = await api.post("/admin/studio-media", { media_ids: [...selected] }, { params: { studio } });
      toast.success(`Added ${data.added} to ${activeStudio.name}.` +
        (data.matched < data.selected ? ` ${data.selected - data.matched} were unavailable.` : ""));
      resetView();
      setRefresh((value) => value + 1);
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail));
    } finally {
      setBusy(false);
    }
  };

  const selectable = page.items.filter((item) => !item.assigned).map((item) => item.id);
  return <section className="space-y-4" data-testid="studio-manager">
    <div className="flex flex-wrap items-end gap-3">
      <label className="flex flex-col gap-1 text-sm">Studio
        <select className="kv-input" value={studio} disabled={busy} onChange={(event) => { resetView(); setStudio(event.target.value); }}>
          <option value="" disabled>Select a studio</option>
          {studios.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
        </select>
      </label>
    </div>
    {!activeStudio && !error && <p>Select a known studio to manage its media.</p>}
    {activeStudio && <>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-sm">Media type
          <select className="kv-input" value={mediaType} disabled={busy} onChange={(event) => { resetView(); setMediaType(event.target.value); }}>
            <option value="all">All media</option><option value="image">Photos</option><option value="video">Videos</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">Show
          <select className="kv-input" value={scope} disabled={busy} onChange={(event) => { resetView(); setScope(event.target.value); }}>
            <option value="available">Available to add</option><option value="assigned">In this studio</option>
          </select>
        </label>
        <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => {
          event.preventDefault();
          if (query !== search.trim()) { resetView(); setQuery(search.trim()); }
        }}>
          <label className="flex flex-col gap-1 text-sm">Search title
            <input className="kv-input" maxLength={100} value={search} onChange={(event) => setSearch(event.target.value)} />
          </label>
          <button className="kv-button" disabled={busy}>Search</button>
        </form>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button className="kv-button" disabled={busy || loading || !selectable.length} onClick={() => select(selectable)}>
          {selectable.length > 0 && selectable.every((id) => selected.has(id)) ? "Deselect page" : "Select page"}
        </button>
        <button className="kv-button" disabled={busy || !selected.size} onClick={assign}>Add {selected.size || ""} to {activeStudio.name}</button>
        <button className="kv-button" disabled={busy || !selected.size} onClick={() => setSelected(new Set())}>Clear selection</button>
      </div>
      {loading && <p role="status">Loading media…</p>}
      {!loading && !error && !page.items.length && <p>No media matches these filters.</p>}
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-4 gap-3">
        {page.items.map((item) => <article key={item.id} className="rounded-xl border border-white/10 p-2 min-w-0">
          {item.thumbnail && <img src={mediaSrc(item.thumbnail)} alt="" loading="lazy" className="w-full aspect-video object-cover rounded-md mb-2" />}
          <label className="flex items-start gap-2 text-sm break-all">
            <input type="checkbox" disabled={busy || loading || item.assigned} checked={item.assigned || selected.has(item.id)} onChange={() => select([item.id])} />
            {item.title}
          </label>
          <div className="flex justify-between gap-2 text-xs opacity-75">
            <span>{item.media_type === "video" ? "Video" : "Photo"}{item.assigned && " · In studio"}</span>
            <Link to={`/media/${item.id}`}>Open</Link>
          </div>
        </article>)}
      </div>
      <div className="flex items-center gap-3">
        <button className="kv-button" disabled={busy || loading || pages.length < 2} onClick={() => setPages((values) => values.slice(0, -1))}>Previous</button>
        <span>Page {pages.length}</span>
        <button className="kv-button" disabled={busy || loading || !page.next} onClick={() => setPages((values) => [...values, page.next])}>Next</button>
      </div>
    </>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
