import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import api from "../lib/api";
import { WindowedMediaGrid } from "./Explore";
import { MxHero } from "../components/kv-ui";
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
    <div className="mx-saved max-w-[1200px] mx-auto px-3 sm:px-6 pb-10" data-testid="saved-column">
      <MxHero title="Saved" crumbs={[{ label: "KinkVault", to: "/" }, { label: "Saved" }]}
        sub={loading ? "Loading your saved posts…" : `${items.length.toLocaleString()} saved post${items.length === 1 ? "" : "s"} · only you can see this`} />
      <div className="kv-saved-library">
        {loading ? (
          <div className="flex justify-center py-24"><Loader2 className="animate-spin text-[#0066FF]" size={30} /></div>
        ) : items.length === 0 ? (
          <div data-testid="saved-empty" className="nv-card mx-empty">
            <Bookmark size={30} className="text-[var(--nv-accent-2)] mx-auto mb-3" />
            <p className="text-white font-bold text-lg mb-1">Nothing saved yet</p>
            <p className="text-[var(--nv-text-2)] text-sm mb-5">Tap the bookmark on any post to stash it here for later.</p>
            <Link to="/explore" className="mx-btn mx-btn-primary mx-btn-lg">Browse Explore</Link>
          </div>
        ) : (
          <WindowedMediaGrid items={items} testId="saved-grid" />
        )}
      </div>
    </div>
  );
}
