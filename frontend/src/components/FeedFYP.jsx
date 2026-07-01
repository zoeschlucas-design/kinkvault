import { useEffect, useRef, useState, useCallback } from "react";
import { Link, useNavigate } from "react-router-dom";
import api, { mediaSrc, avatarSrc } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Heart, MessageCircle, Eye, Volume2, VolumeX, Share2, Loader2, Play } from "lucide-react";
import { toast } from "sonner";

const PAGE = 8;

export default function FeedFYP({ mediaType = "", following = false }) {
  const { user } = useAuth();
  const nav = useNavigate();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(true);
  const [muted, setMuted] = useState(true);
  const [active, setActive] = useState(0);
  const scrollRef = useRef(null);
  const seenRef = useRef(new Set());

  const fetchBatch = useCallback(async (reset) => {
    const exclude = reset ? "" : Array.from(seenRef.current).slice(-200).join(",");
    const { data } = await api.get("/feed", { params: { exclude, limit: PAGE, media_type: mediaType, following } });
    return data;
  }, [mediaType, following]);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    seenRef.current = new Set();
    fetchBatch(true).then((data) => {
      if (!alive) return;
      data.forEach((d) => seenRef.current.add(d.id));
      setItems(data);
      setHasMore(data.length === PAGE);
      setActive(0);
    }).finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [fetchBatch]);

  const loadMore = useCallback(async () => {
    if (loadingMore || !hasMore) return;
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
  }, [loadingMore, hasMore, fetchBatch]);

  useEffect(() => {
    if (active >= items.length - 3) loadMore();
  }, [active, items.length, loadMore]);

  const like = async (item, idx) => {
    if (!user) return nav("/login");
    try {
      const { data } = await api.post(`/media/${item.id}/like`);
      setItems((prev) => prev.map((m, i) => (i === idx ? { ...m, liked: data.liked, likes_count: data.likes_count } : m)));
    } catch { /* noop */ }
  };

  const share = (item) => {
    const url = `${window.location.origin}/media/${item.id}`;
    if (navigator.share) navigator.share({ title: item.title, url }).catch(() => {});
    else { navigator.clipboard?.writeText(url); toast.success("Link copied"); }
  };

  if (loading) return <div className="flex justify-center items-center h-[calc(100dvh-4rem)]"><Loader2 className="animate-spin text-[#e50000]" size={32} /></div>;

  if (items.length === 0) return (
    <div className="flex flex-col justify-center items-center h-[calc(100dvh-4rem)] text-center px-6">
      <p className="font-heading text-3xl uppercase text-[#333] mb-3">{following ? "Your feed is empty" : "Nothing here yet"}</p>
      <p className="text-[#555] text-sm mb-6">{following ? "Follow creators to see their drops." : "Be the first to drop something."}</p>
      <Link to="/upload" className="bg-[#e50000] text-white font-heading uppercase tracking-widest text-sm px-8 py-3 hover:bg-[#ff1a1a] transition-colors">Upload Media</Link>
    </div>
  );

  return (
    <div ref={scrollRef} data-testid="fyp-feed" className="fyp-scroll h-[calc(100dvh-4rem)] overflow-y-scroll snap-y snap-mandatory bg-black" style={{ scrollbarWidth: "none" }}>
      <style>{`.fyp-scroll::-webkit-scrollbar{display:none}`}</style>
      {items.map((item, i) => (
        <Slide
          key={item.id}
          item={item}
          index={i}
          active={active === i}
          muted={muted}
          setMuted={setMuted}
          setActive={setActive}
          onLike={() => like(item, i)}
          onShare={() => share(item)}
        />
      ))}
      {loadingMore && (
        <div className="h-16 flex items-center justify-center"><Loader2 className="animate-spin text-[#e50000]" size={22} /></div>
      )}
    </div>
  );
}

function Slide({ item, index, active, muted, setMuted, setActive, onLike, onShare }) {
  const ref = useRef(null);
  const videoRef = useRef(null);
  const [paused, setPaused] = useState(false);
  const isVideo = item.media_type === "video";

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const obs = new IntersectionObserver((entries) => {
      if (entries[0].isIntersecting && entries[0].intersectionRatio > 0.6) setActive(index);
    }, { threshold: [0.6] });
    obs.observe(el);
    return () => obs.disconnect();
  }, [index, setActive]);

  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    if (active) {
      v.currentTime = v.currentTime || 0;
      v.play().then(() => setPaused(false)).catch(() => {});
    } else {
      v.pause();
    }
  }, [active]);

  const tapMedia = () => {
    if (!isVideo) return;
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) { v.play(); setPaused(false); } else { v.pause(); setPaused(true); }
  };

  let lastTap = 0;
  const handleClick = () => {
    const now = Date.now();
    if (now - lastTap < 300) { onLike(); lastTap = 0; }
    else { lastTap = now; setTimeout(() => { if (Date.now() - lastTap >= 300) tapMedia(); }, 310); }
  };

  return (
    <section ref={ref} data-testid={`fyp-slide-${index}`} className="h-full w-full snap-start snap-always relative flex items-center justify-center">
      {/* centered phone-width column */}
      <div className="relative h-full w-full sm:max-w-[480px] sm:mx-auto bg-black flex items-center justify-center overflow-hidden">
        {isVideo ? (
          <video
            ref={videoRef}
            src={mediaSrc(item.url)}
            poster={item.thumb_url ? mediaSrc(item.thumb_url) : undefined}
            muted={muted}
            loop
            playsInline
            onClick={handleClick}
            className="h-full w-full object-contain cursor-pointer"
            data-testid={`fyp-video-${index}`}
          />
        ) : (
          <img src={mediaSrc(item.url)} alt={item.ai_caption || item.title} onDoubleClick={onLike} className="h-full w-full object-contain" />
        )}

        {isVideo && paused && (
          <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
            <Play size={64} className="text-white/70" fill="white" />
          </div>
        )}

        {/* gradient for legibility */}
        <div className="absolute bottom-0 left-0 right-0 h-40 bg-gradient-to-t from-black/80 to-transparent pointer-events-none" />

        {/* bottom-left info */}
        <div className="absolute bottom-0 left-0 right-16 p-4 z-10">
          <Link to={`/u/${item.author_username}`} className="inline-flex items-center gap-2 mb-2 group">
            {item.author_avatar ? (
              <img src={avatarSrc(item.author_avatar)} alt="" className="w-9 h-9 object-cover border border-white/30 rounded-full" />
            ) : (
              <div className="w-9 h-9 bg-[#e50000] flex items-center justify-center font-heading text-white text-sm rounded-full">{item.author_username?.[0]?.toUpperCase()}</div>
            )}
            <span className="text-white text-sm font-semibold group-hover:text-[#e50000] transition-colors">@{item.author_username}</span>
          </Link>
          <Link to={`/media/${item.id}`} className="block">
            <h3 className="text-white font-heading uppercase tracking-tight text-lg leading-tight line-clamp-2">{item.title}</h3>
          </Link>
          {item.tags?.length > 0 && (
            <div className="flex flex-wrap gap-1.5 mt-2">
              {item.tags.slice(0, 4).map((t) => (
                <Link key={t} to={`/?tag=${t}`} className="font-mono text-[10px] text-[#cdcdcd] hover:text-[#e50000] transition-colors">#{t}</Link>
              ))}
            </div>
          )}
        </div>

        {/* right action rail */}
        <div className="absolute right-2 bottom-6 z-10 flex flex-col items-center gap-5">
          <button onClick={onLike} data-testid={`fyp-like-${index}`} className="flex flex-col items-center gap-1 group">
            <span className={`w-11 h-11 rounded-full flex items-center justify-center border transition-colors ${item.liked ? "bg-[#e50000] border-[#e50000]" : "bg-black/50 border-white/20 group-hover:border-white"}`}>
              <Heart size={22} className="text-white" fill={item.liked ? "white" : "none"} />
            </span>
            <span className="text-white text-[11px] font-mono">{item.likes_count}</span>
          </button>
          <Link to={`/media/${item.id}`} className="flex flex-col items-center gap-1 group">
            <span className="w-11 h-11 rounded-full bg-black/50 border border-white/20 group-hover:border-white flex items-center justify-center transition-colors">
              <MessageCircle size={22} className="text-white" />
            </span>
            <span className="text-white text-[11px] font-mono">{item.comments_count}</span>
          </Link>
          <div className="flex flex-col items-center gap-1">
            <span className="w-11 h-11 rounded-full bg-black/50 border border-white/20 flex items-center justify-center">
              <Eye size={20} className="text-white" />
            </span>
            <span className="text-white text-[11px] font-mono">{item.views}</span>
          </div>
          <button onClick={onShare} data-testid={`fyp-share-${index}`} className="w-11 h-11 rounded-full bg-black/50 border border-white/20 hover:border-white flex items-center justify-center transition-colors">
            <Share2 size={20} className="text-white" />
          </button>
          {isVideo && (
            <button onClick={() => setMuted((m) => !m)} data-testid={`fyp-mute-${index}`} className="w-11 h-11 rounded-full bg-black/50 border border-white/20 hover:border-white flex items-center justify-center transition-colors">
              {muted ? <VolumeX size={20} className="text-white" /> : <Volume2 size={20} className="text-white" />}
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
