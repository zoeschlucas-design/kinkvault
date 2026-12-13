import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import api, { mediaSrc } from "../lib/api";
import MediaCard from "../components/MediaCard";
import { Loader2, Film, ArrowLeft } from "lucide-react";

const PAGE = 60;
const SORTS = [["recent", "Newest"], ["popular", "Popular"], ["oldest", "Oldest"]];
const KINDS = [["all", "All"], ["photo", "Photos"], ["video", "Videos"]];

export default function StudioPage() {
  const { slug } = useParams();
  const [sort, setSort] = useState("recent");
  const [kind, setKind] = useState("all");
  const [studio, setStudio] = useState(null);
  const [items, setItems] = useState([]);
  const [state, setState] = useState("loading");
  const [hasMore, setHasMore] = useState(false);
  const [more, setMore] = useState(false);

  useEffect(() => {
    let live = true;
    setState("loading");
    setItems([]);
    api.get("/studios/" + encodeURIComponent(slug), { params: { sort, media_type: kind, limit: PAGE, skip: 0 } })
      .then(({ data }) => {
        if (!live) return;
        setStudio(data.studio); setItems(data.items || []); setHasMore(!!data.has_more); setState("ready");
        document.title = data.studio.name + " — Studios — KinkVault";
      })
      .catch((e) => { if (live) setState(e?.response?.status === 404 ? "missing" : "error"); });
    return () => { live = false; };
  }, [slug, sort, kind]);

  const loadMore = () => {
    setMore(true);
    api.get("/studios/" + encodeURIComponent(slug), { params: { sort, media_type: kind, skip: items.length, limit: PAGE } })
      .then(({ data }) => {
        const seen = new Set(items.map((i) => i.id));
        setItems((cur) => cur.concat((data.items || []).filter((i) => !seen.has(i.id))));
        setHasMore(!!data.has_more);
      })
      .catch(() => setHasMore(false))
      .finally(() => setMore(false));
  };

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
        <div className="relative h-full flex flex-col justify-end p-5 sm:p-8">
          <span className="mb-2 w-fit inline-flex items-center gap-1 text-[10px] font-mono uppercase tracking-widest text-[var(--kv-link)] bg-[rgb(0_102_255_/_0.15)] border border-[rgb(106_168_255_/_0.30)] px-2 py-0.5 rounded-full"><Film size={11} /> Studio</span>
          <h1 className="font-heading text-4xl sm:text-6xl uppercase tracking-tighter text-white drop-shadow-lg break-words">{studio.name}</h1>
          <p className="text-[#D4D4D8] text-sm mt-1">{studio.count} public post{studio.count === 1 ? "" : "s"}</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-1.5 mb-4">
      <div className="flex gap-1.5" role="group" aria-label="Show photos or videos">
        {KINDS.map(([key, label]) => (
          <button key={key} type="button" onClick={() => setKind(key)} aria-pressed={kind === key} data-testid={"studio-kind-" + key}
            className={"h-11 px-3.5 rounded-xl text-xs font-mono uppercase tracking-wider border transition-colors " + (kind === key ? "bg-white border-white text-black" : "bg-[#141414]/80 border-[#1C1C1F] text-[#A1A1AA] hover:text-white")}>{label}</button>
        ))}
      </div>
      <span className="hidden sm:block w-px h-6 bg-[#27272A] mx-1" aria-hidden="true" />
      <div className="flex gap-1.5" role="group" aria-label="Sort posts">
        {SORTS.map(([key, label]) => (
          <button key={key} type="button" onClick={() => setSort(key)} aria-pressed={sort === key}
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
      {hasMore && (
        <div className="flex justify-center mt-6">
          <button type="button" onClick={loadMore} disabled={more} data-testid="studio-more"
            className="h-11 px-5 rounded-xl bg-[#141414]/80 border border-[#1C1C1F] text-white text-xs font-mono uppercase tracking-wider disabled:opacity-50">{more ? "Loading…" : "Load more"}</button>
        </div>
      )}
    </div>
  );
}
