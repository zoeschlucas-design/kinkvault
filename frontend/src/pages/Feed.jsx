import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import api, { avatarSrc } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import PostCard from "../components/PostCard";
import { RightRail } from "../components/Layout";
import { Loader2, ImagePlus, Link2, Sparkles, Film } from "lucide-react";

const PAGE = 8;

function RecommendedRow() {
  const [recs, setRecs] = useState([]);
  useEffect(() => {
    api.get("/recommendations", { params: { limit: 12 } }).then(({ data }) => setRecs(data || [])).catch(() => {});
  }, []);
  if (recs.length === 0) return null;
  return (
    <div data-testid="feed-recommendations" className="bg-[#242526] border border-[#393A3D] rounded-xl p-3 sm:p-4 mb-4">
      <h3 className="text-[#E4E6EB] font-semibold text-[15px] mb-3 flex items-center gap-2">
        <Sparkles size={17} className="text-[#1877F2]" /> Recommended for you
      </h3>
      <div className="flex gap-3 overflow-x-auto pb-1 custom-scrollbar -mx-1 px-1">
        {recs.map((m) => (
          <Link key={m.id} to={`/media/${m.id}`} data-testid={`rec-item-${m.id}`} className="group shrink-0 w-[130px]">
            <div className="relative w-[130px] h-[170px] rounded-lg overflow-hidden bg-[#18191A] border border-[#393A3D]">
              <img src={m.thumb_url || m.url} alt={m.title || ""} loading="lazy" className="w-full h-full object-cover transition-transform group-hover:scale-105" />
              {m.media_type === "video" && (
                <div className="absolute top-1.5 left-1.5 bg-black/70 rounded px-1 py-0.5 flex items-center gap-1"><Film size={10} className="text-white" /></div>
              )}
            </div>
            <p className="text-[12px] text-[#E4E6EB] mt-1.5 line-clamp-2 leading-tight group-hover:text-white">{m.title || "Untitled"}</p>
          </Link>
        ))}
      </div>
    </div>
  );
}

function Composer() {
  const { user } = useAuth();
  const nav = useNavigate();
  if (!user) {
    return (
      <div data-testid="feed-guest-cta" className="bg-[#242526] border border-[#393A3D] rounded-xl p-5 mb-4 text-center">
        <p className="text-[#E4E6EB] font-semibold text-lg mb-1">Welcome to KinkVault</p>
        <p className="text-[#B0B3B8] text-sm mb-4">Join to upload, follow creators and build your feed.</p>
        <div className="flex gap-2 justify-center">
          <Link to="/register" className="px-5 py-2 rounded-md bg-[#1877F2] hover:bg-[#166FE5] text-white font-semibold text-sm transition-colors">Join now</Link>
          <Link to="/login" className="px-5 py-2 rounded-md bg-[#3A3B3C] hover:bg-[#4E4F50] text-[#E4E6EB] font-semibold text-sm transition-colors">Log in</Link>
        </div>
      </div>
    );
  }
  return (
    <div className="bg-[#242526] border border-[#393A3D] rounded-xl p-3 sm:p-4 mb-4">
      <div className="flex items-center gap-3">
        {user.avatar_url ? (
          <img src={avatarSrc(user.avatar_url)} alt="" className="w-10 h-10 rounded-full object-cover bg-[#3A3B3C]" />
        ) : (
          <div className="w-10 h-10 rounded-full bg-[#1877F2] flex items-center justify-center text-white font-semibold">{user.username?.[0]?.toUpperCase()}</div>
        )}
        <button data-testid="composer-open" onClick={() => nav("/upload")} className="flex-1 text-left px-4 py-2.5 rounded-full bg-[#3A3B3C] hover:bg-[#4E4F50] text-[#B0B3B8] transition-colors">
          What's your kink today, {user.display_name || user.username}?
        </button>
      </div>
      <div className="h-px bg-[#393A3D] my-3" />
      <div className="flex items-center justify-around">
        <button data-testid="composer-upload" onClick={() => nav("/upload")} className="flex items-center gap-2 px-3 py-1.5 rounded-md hover:bg-[#3A3B3C] text-[#B0B3B8] font-semibold text-sm transition-colors">
          <ImagePlus size={19} className="text-[#E60023]" /> Photo / Video
        </button>
        <button data-testid="composer-import" onClick={() => nav("/import")} className="flex items-center gap-2 px-3 py-1.5 rounded-md hover:bg-[#3A3B3C] text-[#B0B3B8] font-semibold text-sm transition-colors">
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
    <div className="flex justify-center gap-6 px-2 sm:px-4 py-4">
      <div className="w-full max-w-[600px]" data-testid="feed-column">
        <Composer />
        <RecommendedRow />
        {loading ? (
          <div className="flex justify-center py-24"><Loader2 className="animate-spin text-[#1877F2]" size={30} /></div>
        ) : items.length === 0 ? (
          <div className="bg-[#242526] border border-[#393A3D] rounded-xl p-10 text-center">
            <Sparkles size={30} className="text-[#1877F2] mx-auto mb-3" />
            <p className="text-[#E4E6EB] font-semibold text-lg mb-1">Your feed is empty</p>
            <p className="text-[#B0B3B8] text-sm mb-5">Be the first to drop something.</p>
            <Link to="/upload" className="inline-block px-6 py-2.5 rounded-md bg-[#1877F2] hover:bg-[#166FE5] text-white font-semibold text-sm transition-colors">Upload media</Link>
          </div>
        ) : (
          <>
            {items.map((item) => <PostCard key={item.id} item={item} />)}
            <div ref={sentinel} className="h-14 flex items-center justify-center">
              {loadingMore && <Loader2 className="animate-spin text-[#1877F2]" size={22} />}
              {!hasMore && !loadingMore && <span className="text-[#8A8D91] text-xs uppercase tracking-widest">— you're all caught up —</span>}
            </div>
          </>
        )}
      </div>
      <aside className="hidden xl:block w-[320px] shrink-0 sticky top-14 h-[calc(100vh-3.5rem)] overflow-y-auto custom-scrollbar">
        <RightRail />
      </aside>
    </div>
  );
}
