import { useEffect, useState, useCallback } from "react";
import { useSearchParams, Link } from "react-router-dom";
import api from "../lib/api";
import MediaCard from "../components/MediaCard";
import { Loader2, Flame, Image as ImageIcon, Video, Clock, TrendingUp, Search } from "lucide-react";

export default function Explore() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") || "";
  const tag = params.get("tag") || "";
  const [searchInput, setSearchInput] = useState("");
  const [mediaType, setMediaType] = useState("");
  const [sort, setSort] = useState("recent");
  const [items, setItems] = useState([]);
  const [tags, setTags] = useState([]);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await api.get("/media", { params: { q, tag, media_type: mediaType, sort, limit: 80 } });
      setItems(data);
    } finally {
      setLoading(false);
    }
  }, [q, tag, mediaType, sort]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    api.get("/tags/popular", { params: { limit: 24 } }).then(({ data }) => setTags(data)).catch(() => {});
  }, [items.length]);

  const heading = q ? `Search · ${q}` : tag ? `#${tag}` : "Explore";

  return (
    <div className="min-h-screen">
      {!q && !tag && (
        <div className="border-b border-[#222] bg-[#0a0a0a] relative overflow-hidden">
          <div className="absolute inset-0 opacity-10" style={{ backgroundImage: "radial-gradient(circle at 80% 20%, #e50000, transparent 50%)" }} />
          <div className="max-w-[1600px] mx-auto px-4 sm:px-6 lg:px-8 py-16 sm:py-24 relative">
            <div className="font-mono text-[10px] tracking-[0.3em] text-[#e50000] mb-4 flex items-center gap-2">
              <Flame size={13} /> UNCENSORED · TAGGED · ENDLESS
            </div>
            <h1 className="font-heading text-5xl sm:text-7xl uppercase tracking-tighter text-white leading-[0.9] max-w-3xl">
              The wall of <span className="text-[#e50000]">kink</span>.
            </h1>
            <p className="text-[#a0a0a0] mt-5 max-w-lg text-sm sm:text-base">
              Upload, tag and discover gay fetish photos &amp; videos shared by the community. Search any kink — it's all indexed.
            </p>
            <form
              onSubmit={(e) => { e.preventDefault(); if (searchInput.trim()) setParams({ q: searchInput.trim() }); }}
              className="mt-8 max-w-2xl"
            >
              <div className="relative">
                <Search className="absolute left-4 top-1/2 -translate-y-1/2 text-[#555]" size={20} />
                <input
                  data-testid="hero-search-input"
                  value={searchInput}
                  onChange={(e) => setSearchInput(e.target.value)}
                  placeholder="Search files by title, tag or kink…"
                  className="w-full bg-[#111] border border-[#222] text-white text-base pl-12 pr-32 py-4 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none font-mono"
                />
                <button
                  data-testid="hero-search-btn"
                  type="submit"
                  className="absolute right-0 top-0 h-full bg-[#e50000] text-white font-heading uppercase tracking-widest text-sm px-6 hover:bg-[#ff1a1a] transition-colors"
                >
                  Search
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <div className="max-w-[1600px] mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <div className="flex flex-wrap items-center justify-between gap-4 mb-6">
          <div className="flex items-center gap-3">
            <h2 data-testid="feed-heading" className="font-heading text-2xl sm:text-3xl uppercase tracking-tight text-white">{heading}</h2>
            {(q || tag) && (
              <button data-testid="clear-search-btn" onClick={() => setParams({})} className="font-mono text-[10px] uppercase tracking-wider text-[#a0a0a0] hover:text-[#e50000] border border-[#222] hover:border-[#e50000] px-3 py-1.5 transition-colors">
                Clear ✕
              </button>
            )}
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <Filter active={mediaType === ""} onClick={() => setMediaType("")} testid="filter-all">All</Filter>
            <Filter active={mediaType === "image"} onClick={() => setMediaType("image")} testid="filter-images"><ImageIcon size={13} /> Photos</Filter>
            <Filter active={mediaType === "video"} onClick={() => setMediaType("video")} testid="filter-videos"><Video size={13} /> Videos</Filter>
            <span className="w-px h-5 bg-[#222] mx-1" />
            <Filter active={sort === "recent"} onClick={() => setSort("recent")} testid="sort-recent"><Clock size={13} /> New</Filter>
            <Filter active={sort === "popular"} onClick={() => setSort("popular")} testid="sort-popular"><TrendingUp size={13} /> Hot</Filter>
          </div>
        </div>

        {tags.length > 0 && (
          <div className="flex flex-wrap gap-2 mb-8">
            {tags.map((t) => (
              <button
                key={t.tag}
                data-testid={`tag-pill-${t.tag}`}
                onClick={() => setParams({ tag: t.tag })}
                className={`inline-flex items-center gap-1.5 border px-3 py-1 font-mono text-[10px] uppercase tracking-wider transition-colors ${
                  tag === t.tag ? "border-[#e50000] text-[#e50000] bg-[#1a0000]" : "border-[#222] bg-[#111] text-[#a0a0a0] hover:text-white hover:border-[#444]"
                }`}
              >
                #{t.tag} <span className="text-[#555]">{t.count}</span>
              </button>
            ))}
          </div>
        )}

        {loading ? (
          <div className="flex justify-center py-32"><Loader2 className="animate-spin text-[#e50000]" size={32} /></div>
        ) : items.length === 0 ? (
          <div className="text-center py-32">
            <p className="font-heading text-3xl uppercase text-[#333] mb-3">Nothing here yet</p>
            <p className="text-[#555] text-sm mb-6">Be the first to drop something.</p>
            <Link to="/upload" className="inline-block bg-[#e50000] text-white font-heading uppercase tracking-widest text-sm px-8 py-3 hover:bg-[#ff1a1a] transition-colors">Upload Media</Link>
          </div>
        ) : (
          <div className="columns-2 sm:columns-3 lg:columns-4 xl:columns-5 gap-2 sm:gap-3" data-testid="media-grid">
            {items.map((item, i) => <MediaCard key={item.id} item={item} index={i} />)}
          </div>
        )}
      </div>
    </div>
  );
}

function Filter({ active, onClick, children, testid }) {
  return (
    <button
      data-testid={testid}
      onClick={onClick}
      className={`flex items-center gap-1.5 px-3 py-2 font-heading uppercase tracking-widest text-xs transition-colors border ${
        active ? "bg-white text-black border-white" : "bg-transparent text-[#a0a0a0] border-[#222] hover:text-white hover:border-[#444]"
      }`}
    >
      {children}
    </button>
  );
}
