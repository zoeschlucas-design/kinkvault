import { useCallback, useEffect, useRef, useState } from "react";
import api from "../lib/api";
import MediaCard from "../components/MediaCard";
import { useFeedCache, readFeedCache, restoreScroll } from "../hooks/useFeedCache";
import { readPersisted, writePersisted } from "../hooks/persistentCache";
import { useAuth } from "../context/AuthContext";
import { EyeOff, Loader2, Pause, Play, Sparkles } from "lucide-react";

export default function ForYou() {
  const { user } = useAuth();
  const pkey = `foryou:${user?.id || "anon"}`;
  return <Recommendations key={pkey} pkey={pkey} />;
}

function Recommendations({ pkey }) {
  const cached = readFeedCache(pkey);
  const stored = cached?.data ? null : readPersisted(pkey);
  const [data, setData] = useState(cached?.data || stored || null);
  const [loading, setLoading] = useState(!cached?.data && !stored);
  const [refreshing, setRefreshing] = useState(!cached?.data && !!stored);

  useEffect(() => {
    if (cached?.data) { restoreScroll(cached.scrollY); return; }
    api.get("/foryou?limit=40")
      .then(({ data }) => { setData(data); writePersisted(pkey, data); })
      .catch(() => setData((d) => d || { items: [], interest: [] }))
      .finally(() => { setLoading(false); setRefreshing(false); });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useFeedCache(pkey, data?.items || [], true, { data });

  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedbackError,setFeedbackError]=useState("");
  const [filter,setFilter]=useState("all");
  const [mix,setMix]=useState("");
  const togglePause = useCallback(() => {
    if (busy || !data) return;
    setBusy(true);
    api.put("/ksi/prefs", { paused: !data.paused })
      .then(() => api.get("/foryou?limit=40&refresh=true"))
      .then(({ data: next }) => { setData(next); writePersisted(pkey, next); })
      .catch(() => setFeedbackError("Could not update personalization. Try again."))
      .finally(() => setBusy(false));
  }, [busy, data, pkey]);
  const [hiddenIds,setHiddenIds]=useState([]);
  const showLess = useCallback((id) => {
    setFeedbackError("");
    api.post("/ksi/less", { media_id: id }).then(()=>setHiddenIds(ids=>ids.includes(id)?ids:[...ids,id])).catch(()=>setFeedbackError("Could not save feedback. Try again."));
  }, []);
  const sentinel = useRef(null);
  const loadMore = useCallback(() => {
    if (more || !data || data.has_more === false) return;
    setMore(true);
    api.get(`/foryou?limit=30&skip=${data.items.length}`)
      .then(({ data: next }) => setData((d) => {
        const seen = new Set(d.items.map((x) => x.id));
        return { ...d, items: [...d.items, ...next.items.filter((x) => !seen.has(x.id))], has_more: next.has_more && next.items.length > 0 };
      }))
      .catch(() => setData((d) => ({ ...d, has_more: false })))
      .finally(() => setMore(false));
  }, [more, data]);
  useEffect(() => {
    const el = sentinel.current;
    if (!el) return;
    const io = new IntersectionObserver((e) => e[0].isIntersecting && loadMore(), { rootMargin: "400px" });
    io.observe(el);
    return () => io.disconnect();
  }, [loadMore]);

  if (loading) return <div className="flex justify-center py-32"><Loader2 className="animate-spin text-[#0066FF]" size={30} /></div>;

  return (
    <div className="kv-recommendation-workspace max-w-[1200px] mx-auto px-4 sm:px-6 pt-16 pb-16" data-testid="foryou-page">
      <div className="kv-recommendation-heading flex items-center gap-3 mb-1">
        <Sparkles className="text-[var(--kv-link)]" size={28} />
        <h1 className="font-heading text-4xl sm:text-5xl uppercase tracking-tighter text-white">For You</h1>
        {refreshing && <Loader2 data-testid="foryou-refreshing" className="animate-spin text-[#52525B]" size={16} />}
        <button type="button" onClick={togglePause} disabled={busy} data-testid="foryou-pause"
          className="ml-auto flex items-center gap-1.5 text-[11px] text-[#A1A1AA] hover:text-white border border-[#1C1C1F] hover:border-[var(--kv-link)] rounded-full px-3 py-1.5 transition-colors disabled:opacity-60">
          {busy ? <Loader2 className="animate-spin text-[#0066FF]" size={12} /> : data.paused ? <Play size={12} /> : <Pause size={12} />}
          {data.paused ? "Resume personalization" : "Pause personalization"}
        </button>
      </div>
      <p className="text-[#A1A1AA] text-sm mb-4">
        {data.paused ? "Personalization is paused. Showing recent posts; your likes are not used here." : data.personalized ? "Tuned to your taste by the Semantic Index — diverse, not repetitive." : "Popular right now. Like and save a few things and this becomes yours."}
      </p>
      <div className="kv-actions" aria-label="Recommendation display preferences">{[["all","All media"],["image","Photos"],["video","Videos"]].map(([k,label])=><button key={k} type="button" className="kv-button" aria-pressed={filter===k} onClick={()=>setFilter(k)}>{label}</button>)}</div>
      {feedbackError && <p role="alert">{feedbackError}</p>}
      {!data.paused && data.personalized && <section className="aurora-history mb-6"><h2>Your mixes</h2><p>Selections from your current KSI recommendations.</p><div className="kv-actions">{(data.interest||[]).filter(k=>data.items.some(it=>it.why?.matched?.includes(k))).slice(0,6).map(k=><button type="button" key={k} className="kv-button" aria-pressed={mix===k} onClick={()=>setMix(mix===k?"":k)}>{k} mix</button>)}{mix&&<button type="button" className="kv-button" onClick={()=>setMix("")}>All recommendations</button>}</div></section>}
      {data.interest?.length > 0 && (
        <div className="flex flex-wrap gap-1.5 mb-8" data-testid="foryou-interest">
          {data.interest.map((k) => (
            <a key={k} href={`/c/${k}`} className="text-[11px] text-[var(--kv-link)] bg-[rgb(0_102_255_/_0.10)] border border-[rgb(106_168_255_/_0.25)] px-2.5 py-1 rounded-full hover:bg-[rgb(0_102_255_/_0.20)]">{k}</a>
          ))}
        </div>
      )}
      <div className="columns-2 sm:columns-3 lg:columns-4 xl:columns-5 gap-2 sm:gap-3" data-testid="foryou-grid">
        {data.items.filter(it=>!hiddenIds.includes(it.id)&&(filter==="all"||it.media_type===filter)&&(data.paused||!mix||it.why?.matched?.includes(mix))).map((it, i) => (
          <div key={it.id} className="relative mb-2 sm:mb-3 break-inside-avoid" title={it.why ? `Why: concept ${it.why.concept}, semantic ${it.why.semantic}${it.why.matched?.length ? " · " + it.why.matched.join(", ") : ""}` : ""}>
            <MediaCard item={it} index={i} />
            {!data.paused && (
              <button type="button" onClick={() => showLess(it.id)} aria-label="Show less like this" title="Show less like this" data-testid="foryou-less"
                className="absolute top-3 left-3 z-20 grid place-items-center w-7 h-7 bg-black/55 backdrop-blur-md text-white/80 hover:text-white rounded-full border border-white/15">
                <EyeOff size={13} />
              </button>
            )}
          </div>
        ))}
      </div>
      <div ref={sentinel} data-testid="foryou-sentinel" className="flex justify-center py-8">
        {more && <Loader2 data-testid="foryou-loading-more" className="animate-spin text-[#0066FF]" size={22} />}
        {data.has_more === false && data.items.length > 0 && <span data-testid="foryou-end" className="font-mono text-[11px] text-[#52525B]">You've reached the end</span>}
      </div>
    </div>
  );
}
