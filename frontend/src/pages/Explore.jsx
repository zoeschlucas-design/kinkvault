import { useEffect, useState, useCallback, useRef } from "react";
import { useSearchParams, useLocation, useNavigate, Link } from "react-router-dom";
import api, { mediaSrc } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import MediaCard from "../components/MediaCard";
import FeedFYP from "../components/FeedFYP";
import SearchBox from "../components/SearchBox";
import SmartCollections from "../components/SmartCollections";
import { Loader2, Image as ImageIcon, Video, Clock, TrendingUp, Globe, Users, Hash, Sparkles, LayoutGrid, ChevronDown, BadgeCheck, Shuffle, Star, Layers, Gem, SlidersHorizontal } from "lucide-react";

const PAGE = 24;
// Remembers the grid + scroll position per filter-set so returning from a
// media page restores instantly instead of refetching and losing your place.
const SCROLL_CACHE = {};
let cacheViewer = null;
function rememberGrid(key, value) {
  delete SCROLL_CACHE[key];
  SCROLL_CACHE[key] = value;
  while (Object.keys(SCROLL_CACHE).length > 4) delete SCROLL_CACHE[Object.keys(SCROLL_CACHE)[0]];
}
export function WindowedMediaGrid({items, testId = "media-grid"}) {
  const ref = useRef(null);
  const [range,setRange] = useState(null);
  useEffect(()=>{
    const el=ref.current;
    if(!el)return;
    let frame=0;
    const measure=()=>{
      frame=0;
      const css=getComputedStyle(el);
      const cols=css.gridTemplateColumns.split(" ").length || 3;
      const gap=parseFloat(css.rowGap)||0;
      const width=(el.clientWidth-(parseFloat(css.columnGap)||0)*(cols-1))/cols;
      const tile=el.querySelector(".kv-gallery-card");
      const step=(tile?.getBoundingClientRect().height || width*4/3)+gap;
      if(step<=0)return;
      const top=el.getBoundingClientRect().top;
      const rows=Math.ceil(items.length/cols);
      const first=Math.min(rows,Math.max(0,Math.floor(-top/step)-4));
      const last=Math.min(rows,Math.max(first,Math.ceil((window.innerHeight-top)/step)+4));
      setRange(old=>old&&old.first===first&&old.last===last&&old.cols===cols&&Math.abs(old.step-step)<0.1?old:{first,last,cols,step});
    };
    const schedule=()=>{if(!frame)frame=requestAnimationFrame(measure)};
    measure();
    window.addEventListener("scroll",schedule,{passive:true});
    window.addEventListener("resize",schedule);
    const observer=typeof ResizeObserver!=="undefined"?new ResizeObserver(schedule):null;
    observer?.observe(el);
    return()=>{cancelAnimationFrame(frame);observer?.disconnect();window.removeEventListener("scroll",schedule);window.removeEventListener("resize",schedule)};
  },[items.length]);
  const start=range?range.first*range.cols:0;
  const end=range?range.last*range.cols:24;
  return <div ref={ref} className="aurora-media-grid" data-testid={testId} style={range?{paddingTop:range.first*range.step,paddingBottom:Math.max(0,Math.ceil(items.length/range.cols)-range.last)*range.step}:undefined}>
    {items.slice(start,end).map(item=><MediaCard key={item.id} item={item}/>)}
  </div>;
}

export default function Explore() {
  const { user } = useAuth();
  const viewer = user?.id || "guest";
  return <ExploreGrid key={viewer} viewer={viewer} />;
}

function ExploreGrid({ viewer }) {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const [randomBusy, setRandomBusy] = useState(false);
  const [randomError, setRandomError] = useState("");
  const randomRequest = useRef(null);
  useEffect(() => () => randomRequest.current?.abort(), []);
  const discoverRandom = async (hidden=false) => {
    if (randomRequest.current) return;
    const controller = new AbortController();
    randomRequest.current = controller;
    setRandomBusy(true); setRandomError("");
    try {
      const {data: months} = await api.get("/archive/months", {signal:controller.signal});
      const valid = months.filter(m => Number.isInteger(m.count) && m.count > 0);
      const total = valid.reduce((sum,m)=>sum+m.count,0);
      let pick = Math.floor(Math.random()*total);
      const month = valid.find(m=>{if(pick<m.count)return true;pick-=m.count;return false;});
      if (!month) throw new Error("empty");
      const {data} = await api.get("/archive/items",{signal:controller.signal,params:{year:month.year,month:month.month,sort:"desc",skip:pick,limit:hidden?12:1}});
      const candidates = data.filter(p=>p.id && !p.is_private);
      const ranked = hidden ? candidates.filter(p=>Number.isFinite(p.views_count)).sort((a,b)=>a.views_count-b.views_count) : candidates;
      const item = ranked[0];
      if (!item) throw new Error("empty");
      if (!controller.signal.aborted) navigate(`/media/${encodeURIComponent(item.id)}`);
    } catch { if (!controller.signal.aborted) setRandomError("Could not find an item. Try again."); }
    finally { if (randomRequest.current===controller) randomRequest.current=null; if(!controller.signal.aborted)setRandomBusy(false); }
  };
  const { hash, key: locationKey } = useLocation();
  const searchArea = useRef(null);
  const [showFilters, setShowFilters] = useState(false);
  useEffect(() => {
    if (hash === "#archive-search") searchArea.current?.querySelector("input")?.focus();
  }, [hash, locationKey]);
  const { user } = useAuth();
  const q = params.get("q") || "";
  const tag = params.get("tag") || "";
  const feed = params.get("feed") === "following" ? "following" : "all";
  const viewMode = params.get("view") === "fyp" ? "fyp" : "grid";
  const verifiedOnly = params.get("verified") === "1";
  const [mediaType, setMediaType] = useState("");
  const changeFilter = (key, value) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next);
  };
  const setFeed = (value) => changeFilter("feed", value === "following" ? value : "");
  const setViewMode = (value) => changeFilter("view", value === "fyp" ? value : "");
  const [sort, setSort] = useState(() => sessionStorage.getItem("ex_sort") || "recent");
  const [sortInit, setSortInit] = useState(false);
  const [items, setItems] = useState([]);
  const [tags, setTags] = useState([]);
  const [showTags, setShowTags] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [retry, setRetry] = useState(0);
  const sentinel = useRef(null);
  const request = useRef(null);
  const offset = useRef(0);
  const paginating = useRef(false);
  const showFYP = viewMode === "fyp" && !(q || tag) && hash !== "#archive-search";

  const buildParams = useCallback((skip) => ({
    q, tag, media_type: mediaType, sort, skip, limit: PAGE,
    following: feed === "following",
    ...(verifiedOnly ? { verified: true } : {}),
  }), [q, tag, mediaType, sort, feed, verifiedOnly]);

  const cacheKey = JSON.stringify([viewer, buildParams(0)]);

  // Restore a cached grid + scroll on mount (e.g. returning from a media page);
  // otherwise fetch. Filter changes produce a new cacheKey and fetch fresh.
  useEffect(() => {
    if (showFYP) return;
    const controller = new AbortController();
    request.current = controller;
    paginating.current = false;
    setLoadingMore(false);
    setLoadError(null);
    if(cacheViewer!==viewer){Object.keys(SCROLL_CACHE).forEach(k=>delete SCROLL_CACHE[k]);cacheViewer=viewer;}
    const cached = SCROLL_CACHE[cacheKey];
    if (cached && cached.items?.length) {
      setItems(cached.items);
      setHasMore(cached.hasMore);
      offset.current = cached.offset;
      setLoading(false);
      requestAnimationFrame(() => requestAnimationFrame(() => {
        if (!controller.signal.aborted) window.scrollTo(0, cached.scrollY || 0);
      }));
    } else {
      setItems([]);
      setHasMore(true);
      setLoading(true);
      offset.current = 0;
      api.get("/media", { params: buildParams(0), signal: controller.signal })
        .then(({ data }) => {
          if (controller.signal.aborted) return;
          offset.current = data.length;
          setItems(data);
          setHasMore(data.length === PAGE);
          rememberGrid(cacheKey,{ items: data, hasMore: data.length === PAGE, offset: offset.current });
        })
        .catch(() => { if (!controller.signal.aborted) setLoadError("initial"); })
        .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }
    return () => controller.abort();
    // viewer is part of cacheKey and changing it remounts the grid (key={viewer}), so it is not listed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [buildParams, cacheKey, retry, showFYP]);
  useEffect(() => {
    const onScroll = () => { if(SCROLL_CACHE[cacheKey]) SCROLL_CACHE[cacheKey].scrollY = window.scrollY; };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [cacheKey]);

  useEffect(() => {
    if (user && !sortInit) { setSortInit(true); }
  }, [user, sortInit]);
  useEffect(() => { sessionStorage.setItem("ex_sort", sort); }, [sort]);
  useEffect(() => {
    api.get("/tags/popular", { params: { limit: 24 } }).then(({ data }) => setTags(data)).catch(() => {});
  }, []);

  const loadMore = useCallback(async () => {
    const signal = request.current?.signal;
    if (!signal || signal.aborted || paginating.current || loading || !hasMore || loadError === "initial") return;
    paginating.current = true;
    setLoadingMore(true);
    setLoadError(null);
    try {
      const { data } = await api.get("/media", { params: buildParams(offset.current), signal });
      if (signal.aborted) return;
      offset.current += data.length;
      const merged = [...new Map([...items, ...data].map((item) => [item.id, item])).values()];
      setItems(merged);
      setHasMore(data.length === PAGE);
      rememberGrid(cacheKey,{ ...SCROLL_CACHE[cacheKey], items: merged, hasMore: data.length === PAGE, offset: offset.current });
    } catch {
      if (!signal.aborted) setLoadError("more");
    } finally {
      if (!signal.aborted) {
        paginating.current = false;
        setLoadingMore(false);
      }
    }
  }, [loading, hasMore, loadError, buildParams, cacheKey, items]);

  useEffect(() => {
    const el = sentinel.current;
    if (!el || loadError) return;
    const obs = new IntersectionObserver((entries) => {
      if (entries[0].isIntersecting) loadMore();
    }, { rootMargin: "600px" });
    obs.observe(el);
    return () => obs.disconnect();
  }, [loadError, loadMore]);

  const heading = q ? `Search · ${q}` : tag ? `#${tag}` : feed === "following" ? "Following" : "Explore";
  const searching = !!(q || tag);

  if (showFYP) {
    return (
      <div className="bg-black">
        <div className="sticky top-0 z-20 flex items-center justify-center gap-1.5 sm:gap-2 py-2 px-16 sm:px-6 border-b border-[#1C1C1F] bg-black/95 backdrop-blur flex-wrap">
          <Filter active onClick={() => {}} testid="view-fyp"><Sparkles size={13} /> For You</Filter>
          <Filter active={false} onClick={() => setViewMode("grid")} testid="view-grid"><LayoutGrid size={13} /> Grid</Filter>
          {user && (
            <>
              <span className="w-px h-5 bg-[#1C1C1F] mx-1" />
              <Filter active={feed === "all"} onClick={() => setFeed("all")} testid="fyp-tab-all"><Globe size={13} /> All</Filter>
              <Filter active={feed === "following"} onClick={() => setFeed("following")} testid="fyp-tab-following"><Users size={13} /> Following</Filter>
            </>
          )}
          <span className="w-px h-5 bg-[#1C1C1F] mx-1" />
          <Filter active={mediaType === ""} onClick={() => setMediaType("")} testid="fyp-filter-all">All</Filter>
          <Filter active={mediaType === "video"} onClick={() => setMediaType("video")} testid="fyp-filter-videos"><Video size={13} /> Videos</Filter>
          <Filter active={mediaType === "image"} onClick={() => setMediaType("image")} testid="fyp-filter-images"><ImageIcon size={13} /> Photos</Filter>
        </div>
        <FeedFYP key={`${feed}-${mediaType}`} mediaType={mediaType} following={feed === "following"} />
      </div>
    );
  }

  const heroSrc = (() => { const it = items.find((i) => i.thumb_url); return it ? mediaSrc(it.thumb_url) : null; })();
  const showSearch = searching || hash === "#archive-search";
  return (
    <div className="kv-explore nv-explore mx-explore">
      <header className="mx-hero">
        {heroSrc && <img src={heroSrc} alt="" aria-hidden="true" className="mx-hero-img" decoding="async" fetchPriority="high" />}
        <div className="mx-hero-fade" aria-hidden="true" />
        <div className="mx-hero-copy">
          <h1 className="mx-title">Explore</h1>
          <p className="mx-sub">Discover new uploads, members and collections.</p>
        </div>
      </header>
      {showSearch && (
        <div id="archive-search" ref={searchArea} className="kv-explore-search nv-slim-search mx-explore-search">
          <SearchBox key={q} variant="hero" initialValue={q} />
        </div>
      )}
      <div className="kv-explore-results">
        {!searching && (
          <nav className="nv-quick-tiles mx-quick" aria-label="Explore sections">
            <button type="button" aria-pressed={sort === "trending"} onClick={() => setSort("trending")} data-testid="explore-quick-trending"><TrendingUp size={22} aria-hidden="true" /><span>Trending</span></button>
            <button type="button" aria-pressed={sort === "popular"} onClick={() => setSort("popular")} data-testid="explore-quick-popular"><Star size={22} aria-hidden="true" /><span>Popular</span></button>
            <button type="button" aria-pressed={sort === "recent"} onClick={() => setSort("recent")} data-testid="explore-quick-recent"><Clock size={22} aria-hidden="true" /><span>Recent</span></button>
            <Link to="/members" data-testid="explore-quick-members"><Users size={22} aria-hidden="true" /><span>Members</span></Link>
            <Link to="/concepts" data-testid="explore-quick-collections"><Layers size={22} aria-hidden="true" /><span>Collections</span></Link>
          </nav>
        )}
        {randomError && <p role="status" className="text-sm mb-3">{randomError}</p>}

        {!searching && feed === "all" && <><ExploreCategories /><SmartCollections /></>}
        <div className="kv-explore-toolbar mx-section-head">
          <div className="flex items-center gap-3">
            <h2 data-testid="feed-heading" className="kv-results-title">{heading === "Explore" ? ({ recent: "New Uploads", trending: "Trending", popular: "Popular", foryou: "For You" }[sort] || "New Uploads") : heading}</h2>
            {(q || tag) && (
              <button data-testid="clear-search-btn" onClick={() => setParams({})} className="font-mono text-[10px] uppercase tracking-wider text-[#A1A1AA] hover:text-[var(--kv-link)] border border-white/10 hover:border-[var(--kv-link)] px-3 py-1.5 rounded-full transition-colors">
                Clear ✕
              </button>
            )}
          </div>
          {!searching && (
            <div className="mx-head-actions">
              <button type="button" className="mx-filter-btn" aria-expanded={showFilters} aria-controls="explore-filters" aria-label="Feed filters" onClick={() => setShowFilters((v) => !v)} data-testid="explore-filters-toggle"><SlidersHorizontal size={16} aria-hidden="true" /></button>
              <Link to="/archive" className="nv-see-all" data-testid="explore-see-all">See All</Link>
            </div>
          )}
          {(searching || showFilters) && (
            <div id="explore-filters" className="mx-filters">
              {!searching && (
                <div className="nv-pill-row nv-explore-shortcuts" role="group" aria-label="Feed and discovery shortcuts">
                  {user && (
                    <>
                      <Tab active={feed === "all"} onClick={() => setFeed("all")} testid="feed-tab-all"><Globe size={15} /> Everyone</Tab>
                      <Tab active={feed === "following"} onClick={() => setFeed("following")} testid="feed-tab-following"><Users size={15} /> Following</Tab>
                    </>
                  )}
                  <button type="button" className="nv-pill" disabled={randomBusy} onClick={() => discoverRandom(false)} data-testid="explore-random">{randomBusy ? <Loader2 size={15} className="animate-spin" /> : <Shuffle size={15} />} Random</button>
                  <button type="button" className="nv-pill" disabled={randomBusy} onClick={() => discoverRandom(true)} data-testid="explore-hidden-gems"><Gem size={15} /> Hidden gems</button>
                  <Link to="/explore?view=fyp" className="nv-pill" data-testid="explore-swipe-feed"><Sparkles size={15} /> Swipe feed</Link>
                </div>
              )}
          <div className="flex items-center gap-2 flex-wrap">
            {!searching && <Filter active={false} onClick={() => setViewMode("fyp")} testid="view-fyp-from-grid"><Sparkles size={13} /> Swipe view</Filter>}
            <Filter active={verifiedOnly} onClick={() => changeFilter("verified", verifiedOnly ? "" : "1")} testid="filter-verified"><BadgeCheck size={14} /> Verified only</Filter>
            <FilterSelect
              label="Type"
              value={mediaType}
              onChange={setMediaType}
              options={[
                { id: "", label: "All media", icon: LayoutGrid, testid: "filter-all" },
                { id: "image", label: "Photos", icon: ImageIcon, testid: "filter-images" },
                { id: "video", label: "Videos", icon: Video, testid: "filter-videos" },
              ]}
            />
            <FilterSelect
              label="Sort"
              value={sort}
              onChange={setSort}
              options={[
                ...(user ? [{ id: "foryou", label: "For You", icon: Sparkles, testid: "sort-foryou" }] : []),
                { id: "recent", label: "Newest", icon: Clock, testid: "sort-recent" },
                { id: "trending", label: "Trending this week", icon: TrendingUp, testid: "sort-trending" },
                { id: "popular", label: "All-time popular", icon: TrendingUp, testid: "sort-popular" },
              ]}
            />
          </div>
            </div>
          )}
        </div>

        {tags.length > 0 && feed === "all" && (
          <div className="mb-8">
            <button
              data-testid="toggle-tags-btn"
              onClick={() => setShowTags((s) => !s)}
              className="flex items-center gap-2 font-mono text-[10px] uppercase tracking-widest text-[#A1A1AA] hover:text-[#0066FF] transition-colors mb-3"
            >
              <Hash size={12} /> {showTags ? "Hide tags" : "Browse tags"}
            </button>
            {showTags && (
              <div className="flex flex-wrap gap-2 fade-up">
                {tags.map((t) => (
                  <button
                    key={t.tag}
                    data-testid={`tag-pill-${t.tag}`}
                    onClick={() => setParams({ tag: t.tag })}
                    className={`inline-flex items-center gap-1.5 border px-3 py-1 font-mono text-[10px] uppercase tracking-wider transition-colors ${
                      tag === t.tag ? "border-[#0066FF] text-[#0066FF] bg-[#0A2540]" : "border-[#1C1C1F] bg-[#141414] text-[#A1A1AA] hover:text-white hover:border-[#2A2A2E]"
                    }`}
                  >
                    #{t.tag} <span className="text-[#52525B]">{t.count}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        {loading ? (
          <div className="flex justify-center py-32"><Loader2 className="animate-spin text-[#0066FF]" size={32} /></div>
        ) : loadError === "initial" ? (
          <p role="status" className="text-center py-20">Couldn’t load Explore. <button type="button" className="underline" onClick={() => setRetry((value) => value + 1)}>Try again</button></p>
        ) : items.length === 0 ? (
          <div className="text-center py-32">
            {verifiedOnly ? (
              <div data-testid="verified-empty">
                <p className="text-xl font-semibold text-slate-100 mb-3">No verified archives here yet</p>
                <p className="text-slate-400 text-sm mb-6">Nothing from verified archivists matches these filters.</p>
                <button data-testid="verified-empty-show-all" onClick={() => changeFilter("verified", "")} className="inline-block bg-[#0066FF] text-white font-heading uppercase tracking-widest text-sm px-8 py-3 rounded-full hover:bg-[#0055CC] transition-colors">Show everyone</button>
              </div>
            ) : feed === "following" ? (
              <>
                <p className="text-xl font-semibold text-slate-100 mb-3">Your feed is empty</p>
                <p className="text-slate-400 text-sm mb-6">Follow some creators to see their drops here.</p>
                <button onClick={() => setFeed("all")} className="inline-block bg-[#0066FF] text-white font-heading uppercase tracking-widest text-sm px-8 py-3 rounded-full hover:bg-[#0055CC] hover:shadow-[0_8px_30px_rgba(0,102,255,0.4)] transition-all">Explore creators</button>
              </>
            ) : (
              <>
                <p className="text-xl font-semibold text-slate-100 mb-3">No media yet</p>
                <p className="text-slate-400 text-sm mb-6">Share something with the community.</p>
                <Link to="/upload" className="inline-block bg-[#0066FF] text-white font-heading uppercase tracking-widest text-sm px-8 py-3 rounded-full hover:bg-[#0055CC] hover:shadow-[0_8px_30px_rgba(0,102,255,0.4)] transition-all">Upload Media</Link>
              </>
            )}
          </div>
        ) : (
          <>
            <WindowedMediaGrid items={items} />
            <div ref={sentinel} className="h-16 flex items-center justify-center mt-4" data-testid="infinite-sentinel">
              {loadingMore && <Loader2 className="animate-spin text-[#0066FF]" size={24} />}
              {loadError === "more" && <button type="button" className="underline" onClick={loadMore}>Retry loading more posts</button>}
              {!hasMore && (
                <span className="flex items-center gap-3 font-mono text-[10px] uppercase tracking-[0.3em] text-[#3a3a3e]">
                  <span className="h-px w-8 bg-[#D4AF37]/40" /> end of the archive <span className="h-px w-8 bg-[#D4AF37]/40" />
                </span>
              )}
            </div>
          </>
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
      aria-pressed={active}
      className={`flex items-center gap-1.5 px-4 py-2 rounded-full font-heading uppercase tracking-widest text-xs transition-all border ${
        active ? "bg-white text-black border-white shadow-[0_4px_16px_rgba(255,255,255,0.15)]" : "bg-white/[0.03] text-[#A1A1AA] border-white/10 hover:text-white hover:border-white/25 hover:-translate-y-0.5"
      }`}
    >
      {children}
    </button>
  );
}

function FilterSelect({ label, value, onChange, options }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const current = options.find((o) => o.id === value) || options[0];
  const CurIcon = current?.icon;
  useEffect(() => {
    const onDoc = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);
  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        data-testid={`filter-select-${label.toLowerCase()}`}
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-2 rounded-full bg-white/[0.04] border border-white/[0.08] px-4 py-2 font-heading uppercase tracking-widest text-xs text-white hover:border-[#0066FF] transition-colors"
        style={open ? { borderColor: "#0066FF" } : undefined}
      >
        <span className="text-[#52525B]">{label}:</span>
        {CurIcon && <CurIcon size={13} className="text-[#0066FF]" />}
        <span>{current?.label}</span>
        <ChevronDown size={14} className={`text-[#52525B] transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div className="absolute right-0 top-full mt-2 z-40 min-w-[170px] bg-[#0A0A0A] border border-white/10 rounded-xl shadow-[0_20px_50px_rgba(0,0,0,0.7)] overflow-hidden py-1 animate-in fade-in slide-in-from-top-1 duration-150">
          {options.map((o) => {
            const Icon = o.icon;
            const active = o.id === value;
            return (
              <button
                key={o.testid}
                type="button"
                data-testid={o.testid}
                onClick={() => { onChange(o.id); setOpen(false); }}
                className={`w-full flex items-center gap-2.5 px-4 py-2.5 text-left font-heading uppercase tracking-widest text-[11px] transition-colors ${
                  active ? "text-white bg-white/[0.06]" : "text-[#A1A1AA] hover:text-white hover:bg-white/[0.04]"
                }`}
              >
                {Icon && <Icon size={13} style={{ color: active ? "#0066FF" : "#52525B" }} />} {o.label}
                {active && <span className="ml-auto w-1.5 h-1.5 rounded-full bg-[#0066FF] shadow-[0_0_8px_#0066FF]" />}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

function Tab({ active, onClick, children, testid }) {
  return (
    <button
      data-testid={testid}
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={"nv-pill" + (active ? " is-active" : "")}
    >
      {children}
    </button>
  );
}

// Categories row: the most-used concepts, each shown with its newest real upload as the cover.
function ExploreCategories() {
  const [cats, setCats] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    api.get("/concepts", { signal: controller.signal })
      .then(async ({ data }) => {
        const top = ((data && data.concepts) || []).filter((c) => c.count > 0).slice(0, 8);
        const covers = await Promise.all(top.map((c) => api.get("/media", { params: { tag: c.key, limit: 1 }, signal: controller.signal })
          .then(({ data: list }) => (Array.isArray(list) && list[0] && list[0].thumb_url ? mediaSrc(list[0].thumb_url) : null)).catch(() => null)));
        setCats(top.map((c, i) => ({ ...c, cover: covers[i] })));
      })
      .catch(() => setCats([]));
    return () => controller.abort();
  }, []);
  if (cats && !cats.length) return null;
  return (
    <section className="nv-section" aria-labelledby="explore-categories-title" data-testid="explore-categories">
      <div className="nv-section-head">
        <h2 id="explore-categories-title">Categories</h2>
        <Link to="/concepts" className="nv-see-all">See All</Link>
      </div>
      <div className="nv-cat-row">
        {(cats || Array.from({ length: 5 }, (_, i) => ({ key: "s" + i, skeleton: true }))).map((c) => c.skeleton
          ? <span key={c.key} className="nv-cat-tile nv-skeleton" aria-hidden="true" />
          : (
            <Link key={c.key} to={"/c/" + encodeURIComponent(c.key)} className="nv-cat-tile" data-testid={"explore-category-" + c.key}>
              {c.cover ? <img src={c.cover} alt="" loading="lazy" decoding="async" /> : <Hash size={22} aria-hidden="true" />}
              <span className="nv-cat-label">{c.label}<span className="sr-only">, {c.count.toLocaleString()} posts</span></span>
            </Link>
          ))}
      </div>
    </section>
  );
}
