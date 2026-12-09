import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Link } from "react-router-dom";
import api from "../lib/api";
import { useAuth } from "../context/AuthContext";
import PostCard from "../components/PostCard";
import { VerifiedSpotlight } from "../components/VerifiedSpotlight";
import { PrivacyCallout, RightRail } from "../components/Layout";
import { ArrowUpRight, BookOpen, Compass, ImagePlus, Link2, Loader2, Sparkles, Users } from "lucide-react";

const PAGE = 8;
const railQuery = "(min-width: 1240px)";
const showDesktopRail = () => window.matchMedia(railQuery).matches;
function watchDesktopRail(onChange) {
  const query = window.matchMedia(railQuery);
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}

function Composer({ user }) {
  if (!user) return (
    <section className="kv-composer" data-testid="feed-guest-cta">
      <div>
        <h2>A community-built archive</h2>
        <p>Discover and preserve queer kink and fetish culture. Ages 18 and over.</p>
      </div>
      <div className="kv-actions">
        <Link to="/register" className="kv-button kv-button-primary">Join KinkVault</Link>
        <Link to="/about" className="kv-button">About the archive</Link>
      </div>
    </section>
  );

  return (
    <section className="kv-composer" aria-labelledby="composer-title">
      <div>
        <h2 id="composer-title">Share with the community</h2>
        <p>Upload a photo or video, or import from a link.</p>
      </div>
      <div className="kv-actions">
        <Link to="/upload" data-testid="composer-upload" className="kv-button kv-button-primary"><ImagePlus size={17} /> Upload media</Link>
        <Link to="/import" data-testid="composer-import" className="kv-button"><Link2 size={17} /> Import URL</Link>
      </div>
    </section>
  );
}

export default function Feed() {
  const { user, loading } = useAuth();
  const [selection, setSelection] = useState(null);
  const desktop = useSyncExternalStore(watchDesktopRail, showDesktopRail);
  const following = !!user && selection === user.id;
  return (
    <div className="kv-home" data-testid="home-dashboard">
      <header className="kv-home-heading kv-hero">
        <p className="kv-overline">Queer kink &amp; fetish archive · 18+</p>
        <h1>Welcome to the <em>vault</em></h1>
        <p>New posts from the KinkVault community. Discover and preserve queer kink and fetish culture.</p>
      </header>
      <nav aria-label="Discover more" className="kv-quick-grid">
        <Link to="/members" className="kv-quick" data-testid="dash-quick-members"><span className="kv-quick-icon"><Users size={18} aria-hidden="true" /></span>Members</Link>
        <Link to="/explore" className="kv-quick" data-testid="dash-quick-explore"><span className="kv-quick-icon"><Compass size={18} aria-hidden="true" /></span>Explore</Link>
        <Link to={user ? "/foryou" : "/login"} className="kv-quick" data-testid="dash-quick-foryou"><span className="kv-quick-icon"><Sparkles size={18} aria-hidden="true" /></span>For You</Link>
        <Link to="/stories" className="kv-quick" data-testid="dash-quick-stories"><span className="kv-quick-icon"><BookOpen size={18} aria-hidden="true" /></span>Stories</Link>
      </nav>
      <div className="kv-home-grid">
        <div className="min-w-0" data-testid="feed-column">
          {loading ? <div aria-hidden="true" style={{ visibility: "hidden" }}><Composer user={null} /></div> : <Composer user={user} />}
          <div className="kv-feed-heading">
            <h2>{!user ? "Community feed" : following ? "From people you follow" : "Curated for you"}</h2>
            {user && (
              <div role="group" aria-label="Community feed filters" className="kv-segment">
                <button type="button" aria-pressed={!following} onClick={() => setSelection(null)}>All posts</button>
                <button type="button" aria-pressed={following} onClick={() => setSelection(user.id)}>Following</button>
              </div>
            )}
          </div>
          {!desktop && <VerifiedSpotlight />}
          {!desktop && !user && <PrivacyCallout />}
          {loading ? <FeedSpinner label="Loading the feed" /> : <FeedPosts key={JSON.stringify([user?.id, following])} following={following} />}
        </div>
        {desktop && <aside className="kv-home-rail" aria-label="Community discovery">
          <PrivacyCallout />
          <VerifiedSpotlight />
          <RightRail />
        </aside>}
      </div>
    </div>
  );
}

function FeedPosts({ following }) {
  const [items, setItems] = useState([]);
  const [status, setStatus] = useState("initial");
  const [hasMore, setHasMore] = useState(true);
  const seen = useRef(new Set());
  const pending = useRef(null);
  const sentinel = useRef(null);

  const load = useCallback(async (initial) => {
    if (pending.current) return;
    const controller = new AbortController();
    const { signal } = controller;
    pending.current = controller;
    setStatus(initial ? "initial" : "more");
    try {
      const { data } = await api.get("/feed", {
        signal,
        params: { limit: PAGE, following, exclude: [...seen.current].slice(-200).join(",") },
      });
      if (signal.aborted) return;
      const fresh = [];
      for (const post of data) {
        if (seen.current.has(post.id)) continue;
        seen.current.add(post.id);
        fresh.push(post);
      }
      setItems((posts) => [...posts, ...fresh]);
      setHasMore(data.length === PAGE && fresh.length > 0);
      setStatus("ready");
    } catch {
      if (!signal.aborted) setStatus(initial ? "initial-error" : "more-error");
    } finally {
      if (pending.current === controller) pending.current = null;
    }
  }, [following]);

  useEffect(() => {
    load(true);
    return () => {
      pending.current?.abort();
      pending.current = null;
    };
  }, [load]);

  useEffect(() => {
    const element = sentinel.current;
    if (!element || !hasMore || status !== "ready" || !("IntersectionObserver" in window)) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) load(false);
    }, { rootMargin: "400px" });
    observer.observe(element);
    return () => observer.disconnect();
  }, [hasMore, load, status]);

  if (status === "initial") return <FeedSpinner label="Loading the feed" />;
  if (status === "initial-error") return (
    <section className="kv-state" role="status">
      <h3>Couldn’t load the feed</h3>
      <button type="button" className="kv-button mt-4" onClick={() => load(true)}>Try again</button>
    </section>
  );
  if (!items.length) return (
    <section className="kv-state">
      <h3>{following ? "No posts from accounts you follow yet" : "No posts to show yet"}</h3>
      <Link to={following ? "/members" : "/explore"} className="kv-button mt-4">
        {following ? "Find members to follow" : "Explore the archive"} <ArrowUpRight size={16} />
      </Link>
    </section>
  );

  return (
    <>
      {items.map((item) => <PostCard key={item.id} item={item} />)}
      <div ref={sentinel} className="kv-feed-end">
        {status === "more" ? <FeedSpinner label="Loading more posts" compact /> :
          hasMore ? <button type="button" className="kv-button" onClick={() => load(false)}>{status === "more-error" ? "Retry loading more" : "Load more posts"}</button> :
          <p>You’re caught up.</p>}
      </div>
    </>
  );
}

function FeedSpinner({ label, compact }) {
  return <div className={`flex justify-center ${compact ? "py-3" : "py-24"}`} role="status">
    <span className="sr-only">{label}</span>
    <Loader2 className="animate-spin text-[#0066FF]" size={compact ? 22 : 30} aria-hidden="true" />
  </div>;
}
