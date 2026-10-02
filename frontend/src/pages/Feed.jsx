import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import api, { avatarSrc, mediaSrc } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import PostCard from "../components/PostCard";
import MediaRail from "../components/MediaRail";
import { RightRail } from "../components/Layout";
import { Loader2, ImagePlus, Link2, Sparkles, Flame, Clock, Play, Heart, Layers, ArrowRight, Network } from "lucide-react";

const PAGE = 8;
const FEED_CACHE = { items: null, hasMore: true, seen: [], scrollY: 0 };
const KIND_ACCENT = {
  material: "#00E5FF", footwear: "#F1A817", attire: "#A855F7", headwear: "#EC4899",
  body: "#31A24C", presentation: "#0066FF", environment: "#14B8A6", action: "#E60023", object: "#F97316",
};

function HeroSpotlight({ item }) {
  if (!item) return null;
  const img = mediaSrc(item.thumb_url || item.url);
  const isVideo = item.media_type === "video";
  return (
    <Link
      to={`/media/${item.id}`}
      data-testid="home-hero"
      className="relative block w-full overflow-hidden rounded-2xl sm:rounded-3xl border border-white/[0.08] group"
    >
      <div className="relative h-[300px] sm:h-[400px] lg:h-[440px]">
        <img src={img} alt={item.title || ""} className="absolute inset-0 w-full h-full object-cover transition-transform duration-[1200ms] ease-out group-hover:scale-105" />
        <div className="absolute inset-0 bg-gradient-to-r from-[#08090C] via-[#08090C]/70 to-transparent" />
        <div className="absolute inset-0 bg-gradient-to-t from-[#08090C] via-transparent to-transparent" />
        <div className="absolute inset-0 flex flex-col justify-end p-5 sm:p-8 lg:p-10 max-w-2xl">
          <div className="inline-flex items-center gap-2 mb-3 w-fit">
            <span className="w-1.5 h-1.5 rounded-full bg-[#00E5FF] shadow-[0_0_10px_#00E5FF] animate-pulse" />
            <span className="font-mono text-[10px] tracking-[0.25em] text-[#00E5FF] uppercase">Featured in the archive</span>
          </div>
          <h1 className="font-heading text-3xl sm:text-5xl lg:text-6xl text-white leading-[0.95] tracking-tight line-clamp-3 break-words [overflow-wrap:anywhere]">{item.title || "Untitled"}</h1>
          {(item.description || item.ai_caption) && (
            <p className="text-[#C9CAD1] text-sm sm:text-base mt-3 line-clamp-2 max-w-xl leading-relaxed">{item.description || item.ai_caption}</p>
          )}
          <div className="flex items-center gap-3 mt-5">
            <span className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#0066FF] group-hover:bg-[#0055CC] text-white font-bold text-sm transition-colors shadow-[0_6px_20px_rgba(0,102,255,0.45)]">
              {isVideo ? <Play size={16} fill="white" /> : <ArrowRight size={16} />} {isVideo ? "Play" : "Open"}
            </span>
            <span className="flex items-center gap-4 text-white/80 font-mono text-xs">
              <span className="flex items-center gap-1.5"><Heart size={13} /> {item.likes_count ?? 0}</span>
              {item.asset_count > 1 && <span className="flex items-center gap-1.5"><Layers size={13} /> {item.asset_count}</span>}
              <span className="truncate">@{item.author_username}</span>
            </span>
          </div>
        </div>
      </div>
    </Link>
  );
}

function HomeRails() {
  const { user } = useAuth();
  const [popular, setPopular] = useState([]);
  const [recent, setRecent] = useState([]);
  const [recs, setRecs] = useState([]);
  const [collections, setCollections] = useState([]);

  useEffect(() => {
    api.get("/media", { params: { sort: "popular", limit: 20 } }).then(({ data }) => setPopular(data || [])).catch(() => {});
    api.get("/media", { params: { sort: "recent", limit: 20 } }).then(({ data }) => setRecent(data || [])).catch(() => {});
    api.get("/home/collections", { params: { limit: 6, per: 14 } }).then(({ data }) => setCollections(data.collections || [])).catch(() => {});
    if (user) api.get("/recommendations", { params: { limit: 18 } }).then(({ data }) => setRecs(data || [])).catch(() => {});
  }, [user]);

  const hero = popular[0];
  const trending = popular.slice(1);
  const recItems = recs.length ? recs : recent.slice(0, 12);

  return (
    <div className="space-y-7">
      <HeroSpotlight item={hero} />
      {user && (
        <MediaRail
          title="Recommended for you"
          icon={Sparkles}
          accent="#00E5FF"
          items={recItems}
          testid="rail-recommended"
          cta={<Link to="/foryou" data-testid="rail-recommended-more" className="hidden sm:inline text-xs font-mono uppercase tracking-wider text-[#6B7280] hover:text-[#00E5FF] mr-1 transition-colors">See all</Link>}
        />
      )}
      <MediaRail
        title="Trending now"
        icon={Flame}
        accent="#FF2A5F"
        items={trending}
        testid="rail-trending"
        cta={<Link to="/explore?sort=popular" data-testid="rail-trending-more" className="hidden sm:inline text-xs font-mono uppercase tracking-wider text-[#6B7280] hover:text-white mr-1 transition-colors">See all</Link>}
      />
      <MediaRail
        title="Fresh in the archive"
        icon={Clock}
        accent="#0066FF"
        items={recent}
        testid="rail-fresh"
        cta={<Link to="/explore?sort=recent" data-testid="rail-fresh-more" className="hidden sm:inline text-xs font-mono uppercase tracking-wider text-[#6B7280] hover:text-white mr-1 transition-colors">See all</Link>}
      />
      {collections.map((col) => (
        <MediaRail
          key={col.key}
          title={col.label}
          icon={Network}
          accent={KIND_ACCENT[col.kind] || "#0066FF"}
          items={col.items}
          testid={`rail-concept-${col.key}`}
          cta={<Link to={`/c/${col.key}`} data-testid={`rail-concept-more-${col.key}`} className="hidden sm:inline text-xs font-mono uppercase tracking-wider text-[#6B7280] hover:text-white mr-1 transition-colors">See all</Link>}
        />
      ))}
    </div>
  );
}

function Composer() {
  const { user } = useAuth();
  const nav = useNavigate();
  if (!user) {
    return (
      <div data-testid="feed-guest-cta" className="bg-[#0F1117] border border-white/[0.07] rounded-2xl p-6 mb-4 text-center">
        <p className="text-[10px] font-mono uppercase tracking-[0.25em] text-[#00E5FF] mb-2">A living archive · 18+</p>
        <p className="text-[#FFFFFF] font-heading text-2xl tracking-tight mb-2">Queer erotic history, preserved</p>
        <p className="text-[#9CA3AF] text-sm mb-5 max-w-md mx-auto">KinkVault is a community-built archive of gay kink &amp; fetish culture — uploaded, understood and made searchable so it's never lost. Preservation, not just porn.</p>
        <div className="flex gap-2 justify-center">
          <Link to="/register" className="px-5 py-2 rounded-lg bg-[#0066FF] hover:bg-[#0055CC] text-white font-semibold text-sm transition-colors">Join the archive</Link>
          <Link to="/about" className="px-5 py-2 rounded-lg bg-white/[0.05] hover:bg-white/10 text-[#FFFFFF] font-semibold text-sm transition-colors">What is this?</Link>
        </div>
      </div>
    );
  }
  return (
    <div className="bg-[#0F1117] border border-white/[0.07] rounded-2xl p-3 sm:p-4 mb-4">
      <div className="flex items-center gap-3">
        {user.avatar_url ? (
          <img src={avatarSrc(user.avatar_url)} alt="" className="w-10 h-10 rounded-full object-cover bg-[#161922]" />
        ) : (
          <div className="w-10 h-10 rounded-full bg-[#0066FF] flex items-center justify-center text-white font-semibold">{user.username?.[0]?.toUpperCase()}</div>
        )}
        <button data-testid="composer-open" onClick={() => nav("/upload")} className="flex-1 text-left px-4 py-2.5 rounded-full bg-white/[0.05] hover:bg-white/10 text-[#9CA3AF] transition-colors">
          What's your kink today, {user.display_name || user.username}?
        </button>
      </div>
      <div className="h-px bg-white/[0.07] my-3" />
      <div className="flex items-center justify-around">
        <button data-testid="composer-upload" onClick={() => nav("/upload")} className="flex items-center gap-2 px-3 py-1.5 rounded-lg hover:bg-white/[0.05] text-[#9CA3AF] font-semibold text-sm transition-colors">
          <ImagePlus size={19} className="text-[#E60023]" /> Photo / Video
        </button>
        <button data-testid="composer-import" onClick={() => nav("/import")} className="flex items-center gap-2 px-3 py-1.5 rounded-lg hover:bg-white/[0.05] text-[#9CA3AF] font-semibold text-sm transition-colors">
          <Link2 size={19} className="text-[#A855F7]" /> Import URL
        </button>
      </div>
    </div>
  );
}

export default function Feed() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(true);
  const seenRef = useRef(new Set());
  const sentinel = useRef(null);

  const fetchBatch = useCallback(async (reset) => {
    const exclude = reset ? "" : Array.from(seenRef.current).slice(-200).join(",");
    const { data } = await api.get("/feed", { params: { exclude, limit: PAGE } });
    return data;
  }, []);

  useEffect(() => {
    let alive = true;
    if (FEED_CACHE.items && FEED_CACHE.items.length) {
      seenRef.current = new Set(FEED_CACHE.seen);
      setItems(FEED_CACHE.items);
      setHasMore(FEED_CACHE.hasMore);
      setLoading(false);
      requestAnimationFrame(() => requestAnimationFrame(() => window.scrollTo(0, FEED_CACHE.scrollY || 0)));
      return () => { alive = false; };
    }
    setLoading(true);
    seenRef.current = new Set();
    fetchBatch(true).then((data) => {
      if (!alive) return;
      data.forEach((d) => seenRef.current.add(d.id));
      setItems(data);
      setHasMore(data.length === PAGE);
    }).finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [fetchBatch]);

  useEffect(() => {
    if (items.length) { FEED_CACHE.items = items; FEED_CACHE.hasMore = hasMore; FEED_CACHE.seen = Array.from(seenRef.current); }
  }, [items, hasMore]);
  useEffect(() => {
    const onScroll = () => { FEED_CACHE.scrollY = window.scrollY; };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const loadMore = useCallback(async () => {
    if (loadingMore || loading || !hasMore) return;
    setLoadingMore(true);
    try {
      const data = await fetchBatch(false);
      const fresh = data.filter((d) => !seenRef.current.has(d.id));
      fresh.forEach((d) => seenRef.current.add(d.id));
      setItems((prev) => [...prev, ...fresh]);
      setHasMore(data.length === PAGE && fresh.length > 0);
    } finally {
      setLoadingMore(false);
    }
  }, [loadingMore, loading, hasMore, fetchBatch]);

  useEffect(() => {
    const el = sentinel.current;
    if (!el) return;
    const obs = new IntersectionObserver((e) => { if (e[0].isIntersecting) loadMore(); }, { rootMargin: "800px" });
    obs.observe(el);
    return () => obs.disconnect();
  }, [loadMore]);

  return (
    <div className="max-w-[1180px] mx-auto px-2 sm:px-4 py-5 space-y-8">
      <HomeRails />

      <div className="flex items-center gap-3">
        <span className="font-mono text-[10px] tracking-[0.3em] text-[#00E5FF] uppercase">Latest from the community</span>
        <span className="h-px flex-1 bg-gradient-to-r from-white/15 to-transparent" />
      </div>

      <div className="flex justify-center gap-6">
        <div className="w-full max-w-[600px]" data-testid="feed-column">
          <Composer />
          {loading ? (
            <div className="flex justify-center py-24"><Loader2 className="animate-spin text-[#0066FF]" size={30} /></div>
          ) : items.length === 0 ? (
            <div className="bg-[#0F1117] border border-white/[0.07] rounded-2xl p-10 text-center">
              <Sparkles size={30} className="text-[#0066FF] mx-auto mb-3" />
              <p className="text-[#FFFFFF] font-semibold text-lg mb-1">Your feed is empty</p>
              <p className="text-[#9CA3AF] text-sm mb-5">Be the first to drop something.</p>
              <Link to="/upload" className="inline-block px-6 py-2.5 rounded-lg bg-[#0066FF] hover:bg-[#0055CC] text-white font-semibold text-sm transition-colors">Upload media</Link>
            </div>
          ) : (
            <>
              {items.map((item) => <PostCard key={item.id} item={item} />)}
              <div ref={sentinel} className="h-14 flex items-center justify-center">
                {loadingMore && <Loader2 className="animate-spin text-[#0066FF]" size={22} />}
                {!hasMore && !loadingMore && <span className="text-[#6B7280] text-xs uppercase tracking-widest">— you're all caught up —</span>}
              </div>
            </>
          )}
        </div>
        <aside className="hidden xl:block w-[320px] shrink-0 sticky top-16 h-[calc(100vh-4rem)] overflow-y-auto custom-scrollbar">
          <RightRail />
        </aside>
      </div>
    </div>
  );
}
