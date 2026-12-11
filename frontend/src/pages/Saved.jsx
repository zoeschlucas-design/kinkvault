import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import api from "../lib/api";
import PostCard from "../components/PostCard";
import { RightRail } from "../components/Layout";
import { useFeedCache, readFeedCache, restoreScroll } from "../hooks/useFeedCache";
import { Loader2, Bookmark } from "lucide-react";

export default function Saved() {
  const { user } = useAuth();
  const cacheKey = `saved:${user?.id || "guest"}`;
  return <SavedContent key={cacheKey} cacheKey={cacheKey} />;
}

function SavedContent({ cacheKey }) {
  const cached = readFeedCache(cacheKey);
  const [items, setItems] = useState(cached?.items || []);
  const [loading, setLoading] = useState(!cached?.items);

  useEffect(() => {
    if (cached?.items) { restoreScroll(cached.scrollY); return; }
    let alive = true;
    setLoading(true);
    api.get("/saved", { params: { limit: 100 } })
      .then(({ data }) => { if (alive) setItems(data || []); })
      .catch(() => {})
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useFeedCache(cacheKey, items);

  return (
    <div className="flex justify-center gap-6 px-2 sm:px-4 py-4">
      <div className="kv-saved-library w-full max-w-[900px]" data-testid="saved-column">
        <div className="flex items-center gap-3 mb-4 px-1">
          <span className="w-10 h-10 rounded-full flex items-center justify-center bg-[rgb(0_102_255_/_0.15)]">
            <Bookmark size={20} className="text-[var(--kv-link)]" fill="#6AA8FF" />
          </span>
          <div>
            <h1 className="text-[#FFFFFF] font-heading text-2xl uppercase tracking-tight leading-none">Saved for later</h1>
            <p className="text-[#52525B] text-xs mt-1">Only you can see this collection.</p>
          </div>
        </div>

        {loading ? (
          <div className="flex justify-center py-24"><Loader2 className="animate-spin text-[#0066FF]" size={30} /></div>
        ) : items.length === 0 ? (
          <div data-testid="saved-empty" className="bg-[#0A0A0A] border border-[#1C1C1F] rounded-xl p-10 text-center">
            <Bookmark size={30} className="text-[var(--kv-link)] mx-auto mb-3" />
            <p className="text-[#FFFFFF] font-semibold text-lg mb-1">Nothing saved yet</p>
            <p className="text-[#A1A1AA] text-sm mb-5">Tap the bookmark on any post to stash it here for later.</p>
            <Link to="/" className="inline-block px-6 py-2.5 rounded-md bg-[#0066FF] hover:bg-[#0052D6] text-white font-semibold text-sm transition-colors">Browse the feed</Link>
          </div>
        ) : (
          items.map((item) => <PostCard key={item.id} item={item} />)
        )}
      </div>
      <aside className="hidden xl:block w-[320px] shrink-0 sticky top-14 h-[calc(100vh-3.5rem)] overflow-y-auto custom-scrollbar">
        <RightRail />
      </aside>
    </div>
  );
}
