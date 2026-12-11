import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Link, useNavigate } from "react-router-dom";
import api, { mediaSrc } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import PostCard from "../components/PostCard";
import { VerifiedSpotlight } from "../components/VerifiedSpotlight";
import { PrivacyCallout, RightRail } from "../components/Layout";
import { ArrowUpRight, ImagePlus, Link2, Loader2, Play, Bookmark } from "lucide-react";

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
      <nav className="aurora-top-tabs" aria-label="Discover">
        <Link to={user ? "/foryou" : "/login"}>For You</Link><Link to="/explore">Explore</Link><Link to="/members">Members</Link><Link to="/archive">Archive</Link>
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
  const [featured, setFeatured] = useState(0);
  const nav = useNavigate();
  const { user } = useAuth();
  const [saved, setSaved] = useState({});
  const [saving, setSaving] = useState(false);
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
      {(() => {
        const picks = items.filter(p => !p.is_private && (p.thumb_url || (p.media_type !== "video" && p.url))).slice(0,8);
        const hero = picks[featured % (picks.length || 1)];
        if (!hero) return null;
        const save = async () => {
          if (!user) return nav("/login");
          setSaving(true);
          try { const {data} = await api.post(`/media/${hero.id}/save`); setSaved(v => ({...v,[hero.id]:data.saved})); } catch { /* retain previous state */ } finally {setSaving(false);}
        };
        return <>
          <section className="aurora-feature">
            <img src={mediaSrc(hero.thumb_url || hero.url)} alt="" decoding="async"/>
            <div className="aurora-feature-copy"><p className="kv-overline">Featured</p><h1>{hero.title || "Discover more"}</h1><div className="aurora-feature-actions"><Link className="kv-button kv-button-primary" to={`/media/${hero.id}`}><Play size={17}/> View now</Link><button className="kv-button" disabled={saving} onClick={save}><Bookmark size={17}/>{(saved[hero.id] ?? hero.saved) ? "Saved" : "Save"}</button></div></div>
          </section>
          <div className="aurora-dots" aria-label="Featured items">{picks.map((p,i)=><button key={p.id} aria-label={`Featured item ${i+1}`} aria-pressed={i===featured%picks.length} onClick={()=>setFeatured(i)}/>)}</div>
          <div className="aurora-shelf-heading"><h2>Discover more</h2><Link to="/explore">See all</Link></div>
          <div className="aurora-shelf">{picks.map(p=><Link key={p.id} to={`/media/${p.id}`}><img src={mediaSrc(p.thumb_url || p.url)} alt="" loading="lazy" decoding="async"/><span>{p.title || "View media"}</span></Link>)}</div>
        </>;
      })()}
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
