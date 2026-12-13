import { useEffect, useRef, useState } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import api, { mediaSrc, avatarSrc, formatApiError } from "../lib/api";
import { ScheduleControl } from "../components/ScheduleControl";
import { OnlineDot } from "../components/OnlineDot";
import { DownloadButton } from "../components/DownloadButton";
import { SaveButton } from "../components/SaveButton";
import { visionErrorMessage } from "../lib/visionStatus";
import { useAuth } from "../context/AuthContext";
import AdBanner from "../components/AdBanner";
import CommentThread from "../components/CommentThread";
import MediaCard from "../components/MediaCard";
import MediaCarousel from "../components/MediaCarousel";
import { Heart, MessageCircle, Eye, Trash2, Send, Loader2, ArrowLeft, Pencil, Check, X, Lock, Unlock, Sparkles, EyeOff, Globe, Maximize2 } from "lucide-react";
import { toast } from "sonner";
import { VerifiedBadge } from "../components/VerifiedBadge";
import { DonorBadge } from "../components/DonorBadge";
import { MentionInput } from "../components/MentionInput";
import { MentionText } from "../components/MentionText";
import { PeoplePicker } from "../components/PeoplePicker";
import { TaggedPeople } from "../components/TaggedPeople";
import { NotesModal, PostMenu, ReblogButton } from "../components/PostExtras";

export default function MediaDetail() {
  const { id } = useParams();
  const { user } = useAuth();
  return <MediaDetailView key={JSON.stringify([user?.id, id])} id={id} user={user} />;
}

function MediaDetailView({ id, user }) {
  const nav = useNavigate();
  const [error, setError] = useState(null);
  const [retry, setRetry] = useState(0);
  const [media, setMedia] = useState(null);
  const [showNotes, setShowNotes] = useState(false);
  const [editing, setEditing] = useState(false);
  const [eTitle, setETitle] = useState("");
  const [eDesc, setEDesc] = useState("");
  const [eTags, setETags] = useState("");
  const [ePeople, setEPeople] = useState([]);
  const [eStudio, setEStudio] = useState("");
  const [eTitleLock, setETitleLock] = useState(false);
  const [eStudioLock, setEStudioLock] = useState(false);
  const [lockTouched, setLockTouched] = useState({});
  const [saving, setSaving] = useState(false);
  const [reanalyzing, setReanalyzing] = useState(false);
  const [togglingVis, setTogglingVis] = useState(false);
  const [related, setRelated] = useState([]);
  const lastProgress = useRef(0);
  const historyState=useRef({enabled:false,entry:null});
  const historyVideo=useRef(null);
  const historyResumed=useRef(false);
  const applyResume=v=>{const entry=historyState.current.entry;if(!v||historyResumed.current||!historyState.current.enabled||!Number.isFinite(v.duration))return;historyResumed.current=true;if(entry?.position>0&&entry.position<v.duration-5&&v.currentTime<3)v.currentTime=entry.position};
  const resumeVideo=event=>applyResume(event.currentTarget);
  const saveProgress=(event,force=false)=>{if(!user?.id||media?.is_private||!historyState.current.enabled||(!force&&Date.now()-lastProgress.current<15000))return;const v=event.currentTarget;if(!Number.isFinite(v.duration)||v.duration<=0)return;lastProgress.current=Date.now();api.post("/me/viewing-history",{id:String(id),position:v.duration-v.currentTime<5?0:v.currentTime,duration:v.duration}).catch(()=>{})};
  useEffect(() => {
    historyState.current={enabled:false,entry:null};historyResumed.current=false;lastProgress.current=0;
    const controller = new AbortController();
    const { signal } = controller;
    const path = `/media/${encodeURIComponent(id)}`;
    setError(null);
    api.get(path, { signal }).then(({ data }) => {
      if (signal.aborted) return;
      setMedia(data);
      historyState.current={enabled:false,entry:null};
      if(user?.id&&!data.is_private)api.get("/me/viewing-history",{signal}).then(({data:h})=>{if(signal.aborted||!h.enabled)return;const entry=(h.entries||[]).find(e=>e.id===String(id));historyState.current={enabled:true,entry};applyResume(historyVideo.current);return api.post("/me/viewing-history",{id:String(id),position:entry?.position||0,duration:entry?.duration||0},{signal})}).catch(()=>{});
      api.get(`${path}/related`, { signal, params: { limit: 12 } })
        .then(({ data: matches }) => { if (!signal.aborted) setRelated(matches || []); })
        .catch(() => {});
    }).catch((err) => {
      if (!signal.aborted) setError([403, 404].includes(err.response?.status) ? "unavailable" : "request");
    });
    window.scrollTo(0, 0);
    return () => controller.abort();
  }, [id, retry, user?.id]);

  const like = async () => {
    if (!user) return nav("/login");
    const { data } = await api.post(`/media/${id}/like`);
    setMedia((m) => ({ ...m, liked: data.liked, likes_count: data.likes_count }));
  };

  const del = async () => {
    if (!window.confirm("Delete this media permanently?")) return;
    try {
      await api.delete(`/media/${id}`);
      toast.success("Deleted");
      nav("/explore");
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail));
    }
  };

  const removeMe = async () => {
    try {
      const { data } = await api.delete(`/media/${id}/people/me`);
      setMedia((m) => ({ ...m, tagged_users: data.tagged_users }));
      toast.success("You've been removed from this post's tags");
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail));
    }
  };

  const startEdit = () => {
    setETitle(media.title);
    setEDesc(media.description || "");
    setETags((media.tags || []).join(", "));
    setEPeople(media.tagged_users || []);
    setEStudio(media.studio || "");
    setETitleLock(!!media.title_locked);
    setEStudioLock(!!media.studio_locked);
    setLockTouched({});
    setEditing(true);
  };

  const saveEdit = async () => {
    setSaving(true);
    try {
      const { data: ppl } = await api.put(`/media/${id}/people`, { usernames: ePeople.map((p) => p.username) });
      const body = { title: eTitle, description: eDesc, tags: eTags };
      if ((eStudio || "").trim() !== (media.studio || "")) body.studio = eStudio;
      // Only a lock the member actually toggled is sent; an edited title or studio locks itself.
      if (lockTouched.title) body.title_locked = eTitleLock;
      if (lockTouched.studio) body.studio_locked = eStudioLock;
      const { data } = await api.put(`/media/${id}`, body);
      setMedia((m) => ({ ...m, title: data.title, description: data.description, tags: data.tags, studio: data.studio, title_locked: data.title_locked, studio_locked: data.studio_locked, tagged_users: ppl.tagged_users }));
      setEditing(false);
      toast.success("Updated");
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail));
    } finally {
      setSaving(false);
    }
  };

  const aiRequest = useRef(null);
  useEffect(() => () => aiRequest.current?.abort(), []);

  // Poll until the background analysis job finishes. Uploads queue it automatically.
  const waitForAnalysis = async (signal, attempts, announce) => {
    for (let attempt = 0; attempt < attempts; attempt += 1) {
      await new Promise((resolve) => window.setTimeout(resolve, 4000));
      if (signal.aborted) return;
      const { data } = await api.get("/media/" + encodeURIComponent(id), { signal });
      if (signal.aborted) return;
      if (data.ai_metadata_status === "complete") {
        setMedia((item) => ({ ...item, title: data.title, tags: data.tags, category: data.category,
          ai_caption: data.ai_caption, description: data.description, thumb_url: data.thumb_url,
          ai_metadata_status: data.ai_metadata_status }));
        toast.success("AI metadata updated");
        return;
      }
      const failure = visionErrorMessage(data.ai_metadata_status);
      if (failure) {
        setMedia((item) => ({ ...item, ai_metadata_status: data.ai_metadata_status }));
        toast.error(failure);
        return;
      }
    }
    if (announce && !signal.aborted) toast("Analysis is still pending. Check this post again shortly.");
  };

  const pendingAnalysis = media?.ai_metadata_status === "queued";
  const canWatchAnalysis = Boolean(user && media && (user.id === media.author_id || ["admin", "moderator"].includes(user.role)));
  useEffect(() => {
    if (!pendingAnalysis || !canWatchAnalysis || aiRequest.current) return undefined;
    const controller = new AbortController();
    aiRequest.current = controller;
    setReanalyzing(true);
    waitForAnalysis(controller.signal, 45, false).catch(() => {}).finally(() => {
      if (aiRequest.current === controller) aiRequest.current = null;
      if (!controller.signal.aborted) setReanalyzing(false);
    });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, pendingAnalysis, canWatchAnalysis]);

  const aiDataConfig = async () => {
    if (aiRequest.current) return;
    const controller = new AbortController();
    const { signal } = controller;
    aiRequest.current = controller;
    setReanalyzing(true);
    try {
      await api.post("/media/" + encodeURIComponent(id) + "/ai-data-config", undefined, { signal });
      toast("AI metadata analysis queued");
      await waitForAnalysis(signal, 15, true);
    } catch (error) {
      if (!signal.aborted) toast.error(formatApiError(error.response?.data?.detail));
    } finally {
      aiRequest.current = null;
      if (!signal.aborted) setReanalyzing(false);
    }
  };

  const setCover = async (index) => {
    try {
      await api.post(`/media/${id}/cover`, { index });
      setMedia((m) => ({ ...m, cover_index: index }));
      toast.success("Album cover updated");
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Couldn't set cover");
    }
  };

  const [upscaling, setUpscaling] = useState(false);
  const upscale = async () => {
    setUpscaling(true);
    try {
      const { data } = await api.post(`/media/${id}/upscale`);
      setMedia(data);
      toast.success(data.upscale_result?.changed ? "Upscaled to higher resolution" : "Already at full resolution");
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Couldn't upscale");
    } finally {
      setUpscaling(false);
    }
  };


  const toggleVisibility = async () => {
    const next = !media.is_private;
    setTogglingVis(true);
    try {
      await api.post(`/media/${id}/visibility`, { is_private: next });
      setMedia((m) => ({ ...m, is_private: next, publish_at: null }));
      toast.success(next ? "Moved back to private drafts" : "Published — it's now public");
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Could not update visibility");
    } finally {
      setTogglingVis(false);
    }
  };

  if (error) return (
    <section className="kv-state mx-auto my-12 max-w-md" role="status">
      <h1>{error === "unavailable" ? "This post is unavailable" : "Couldn’t load this post"}</h1>
      <div className="flex flex-wrap justify-center gap-3 mt-4">
        {error === "request" && <button type="button" className="kv-button kv-button-primary" onClick={() => setRetry((value) => value + 1)}>Try again</button>}
        <Link to="/explore" className="kv-button">Back to Explore</Link>
      </div>
    </section>
  );

  if (!media) return <div className="flex justify-center py-32"><Loader2 className="animate-spin text-[#0066FF]" size={32} /></div>;

  const isStaff = user && (user.role === "admin" || user.role === "moderator");
  const isOwner = user && user.id === media.author_id;
  const canEdit = isOwner || isStaff;
  const seoDesc = media.ai_caption || media.description || `${media.title} — ${(media.tags || []).join(", ")}`;
  const altText = media.ai_caption || media.title;

  return (
    <div className="aurora-media-detail max-w-[1400px] mx-auto px-4 sm:px-6 lg:px-8 pt-3 lg:pt-20 pb-16">
      <title>{`${media.title} · KinkVault`}</title>
      <meta name="description" content={seoDesc?.slice(0, 160)} />
      <meta property="og:title" content={media.title} />
      <meta property="og:description" content={seoDesc?.slice(0, 160)} />
      {media.thumb_url && <meta property="og:image" content={mediaSrc(media.thumb_url)} />}
      <button onClick={() => nav(-1)} className="flex items-center gap-2 text-[#A1A1AA] hover:text-white font-mono text-xs uppercase tracking-[0.2em] mb-3 lg:mb-5 transition-colors group" data-testid="back-btn">
        <ArrowLeft size={15} className="group-hover:-translate-x-0.5 transition-transform" /> Back
      </button>

      <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)] gap-6 items-start [&>*]:min-w-0">
        <div className="lg:sticky lg:top-20 rounded-2xl overflow-hidden bg-black border border-[#24527b] shadow-[0_40px_90px_-30px_rgba(0,0,0,1)] flex items-center justify-center min-h-[300px] relative w-full">
          <div className="pointer-events-none absolute inset-0 z-[5] opacity-70" style={{ boxShadow: "inset 0 0 120px 20px rgba(0,0,0,0.65)" }} />
          {media.is_private && canEdit && (
            <div data-testid="private-banner" className="absolute top-0 left-0 right-0 z-10 flex items-center gap-2 bg-[#0066FF]/90 backdrop-blur-md text-white px-4 py-2 font-mono text-[11px] uppercase tracking-wider">
              <Lock size={13} /> {media.publish_at ? `Scheduled — goes live ${new Date(media.publish_at).toLocaleString()}` : "Private draft — only you can see this"}
            </div>
          )}
          {media.is_set && media.assets?.length > 1 ? (
            <div className="w-full p-2" data-testid="detail-set">
              <MediaCarousel
                assets={media.assets}
                testid="detail-carousel"
                heightClass={media.assets.length > 1 ? "media-fit-detail-strip" : "media-fit-detail"}
                coverIndex={media.cover_index ?? 0}
                onSetCover={canEdit ? setCover : null}
              />
            </div>
          ) : media.media_type === "video" ? (
            <video key={id} ref={historyVideo} data-testid="detail-video" src={mediaSrc(media.url)} controls autoPlay playsInline onLoadedMetadata={resumeVideo} onTimeUpdate={saveProgress} onPause={e=>saveProgress(e,true)} onEnded={e=>saveProgress(e,true)} className="w-full media-fit-detail object-contain" />
          ) : (
            <img data-testid="detail-image" src={mediaSrc(media.url)} alt={altText} className="w-full media-fit-detail object-contain" />
          )}
        </div>

        <div>
          {editing ? (
            <div className="space-y-3 mb-4" data-testid="edit-media-form">
              <input data-testid="edit-title-input" value={eTitle} onChange={(e) => setETitle(e.target.value)} placeholder="Title" className="w-full bg-[#141414] border border-[#1C1C1F] text-white font-heading uppercase text-xl px-3 py-2 focus:outline-none focus:border-[#0066FF] rounded-xl" />
              <MentionInput as="textarea" data-testid="edit-desc-input" value={eDesc} onChange={setEDesc} placeholder="Description" rows={3} className="w-full bg-[#141414] border border-[#1C1C1F] text-white text-sm px-3 py-2 focus:outline-none focus:border-[#0066FF] rounded-xl resize-none" />
              <input data-testid="edit-studio-input" value={eStudio} onChange={(e) => setEStudio(e.target.value)} placeholder="Studio (optional)" maxLength={60} className="w-full bg-[#141414] border border-[#1C1C1F] text-white text-base sm:text-sm px-3 py-2 focus:outline-none focus:border-[#0066FF] rounded-xl" />
              <div className="grid grid-cols-2 gap-2" data-testid="edit-locks">
                {[["title", "Title", eTitleLock, setETitleLock], ["studio", "Studio", eStudioLock, setEStudioLock]].map(([key, label, on, set]) => (
                  <button key={key} type="button" aria-pressed={on} data-testid={`edit-lock-${key}`} onClick={() => { set(!on); setLockTouched((t) => ({ ...t, [key]: true })); }} className={`flex items-center justify-center gap-2 min-h-[44px] border rounded-xl font-heading uppercase tracking-widest text-xs px-3 transition-colors ${on ? "border-[#0066FF] text-white bg-[#0066FF]/15" : "border-[#1C1C1F] text-[#A1A1AA]"}`}>
                    {on ? <Lock size={14} /> : <Unlock size={14} />} {label} {on ? "locked" : "unlocked"}
                  </button>
                ))}
              </div>
              <p className="text-[#52525B] text-xs">Editing the title or studio locks it automatically, so AI tagging never overwrites it. Unlock it to let AI update it again.</p>
              <PeoplePicker value={ePeople} onChange={setEPeople} testid="edit-people" />
              <input data-testid="edit-tags-input" value={eTags} onChange={(e) => setETags(e.target.value)} placeholder="Tags, comma separated" className="w-full bg-[#141414] border border-[#1C1C1F] text-white font-mono text-sm px-3 py-2 focus:outline-none focus:border-[#0066FF] rounded-xl" />
              <div className="flex gap-2">
                <button data-testid="edit-save-btn" onClick={saveEdit} disabled={saving} className="flex items-center gap-2 bg-[#0066FF] text-white font-heading uppercase tracking-widest text-xs px-4 py-2.5 hover:bg-[#0055CC] transition-colors disabled:opacity-50">{saving ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />} Save</button>
                <button data-testid="edit-cancel-btn" onClick={() => setEditing(false)} className="flex items-center gap-2 border border-[#1C1C1F] text-[#A1A1AA] font-heading uppercase tracking-widest text-xs px-4 py-2.5 hover:text-white transition-colors"><X size={14} /> Cancel</button>
              </div>
            </div>
          ) : (
            <div className="flex items-start justify-between gap-3 mb-3 min-w-0">
              <h1 data-testid="detail-title" className="font-heading text-2xl sm:text-4xl tracking-tight text-white leading-tight min-w-0 break-words [overflow-wrap:anywhere]">{media.title}</h1>
              {canEdit && (
                <button data-testid="edit-media-btn" onClick={startEdit} className="shrink-0 text-[#52525B] hover:text-[#0066FF] transition-colors p-1.5 border border-[#1C1C1F] hover:border-[#0066FF]"><Pencil size={15} /></button>
              )}
            </div>
          )}

          {!editing && media.studio && (() => { const shown = media.studio.replace(/^\s*(?:https?:\/\/)?\s*(?:www\s*\.\s*)+/i, "").replace(/(?:\s*\.\s*(?:com|net|org|tv|xxx|club|live|info|biz|online|site))+(?:\s*\/.*)?\s*$/i, "").trim() || media.studio; return <p data-testid="detail-studio" className="flex items-center gap-1.5 text-[#A1A1AA] text-xs font-mono uppercase tracking-wider mb-3"><Link to={"/studios/" + (shown.toLowerCase().replace(/[^a-z0-9]/g, "") || "studio")} data-testid="detail-studio-link" className="inline-flex items-center min-h-[32px] text-[var(--kv-link)] hover:underline underline-offset-2">{shown}</Link>{media.studio_locked && <Lock size={11} aria-label="Studio locked" />}</p>; })()}

          <Link to={`/u/${media.author_username}`} className="flex items-center gap-3 mb-4 group bg-[#0A0A0A] border border-white/[0.06] rounded-2xl p-3">
            <span className="relative shrink-0">
            {media.author_avatar ? (
              <img src={avatarSrc(media.author_avatar)} alt={media.author_username} className="w-11 h-11 rounded-full object-cover border border-white/10" />
            ) : (
              <div className="w-11 h-11 rounded-full bg-gradient-to-br from-[#0066FF] to-[#0047B3] flex items-center justify-center font-heading text-white">{media.author_username?.[0]?.toUpperCase()}</div>
            )}
            <OnlineDot username={media.author_username} />
            </span>
            <div className="min-w-0">
              <p className="text-white text-sm font-semibold group-hover:text-[#0066FF] transition-colors flex items-center gap-1 min-w-0"><span className="truncate">{media.author_display_name || media.author_username}</span><VerifiedBadge show={media.author_verified} testId="media-author-verified" /><DonorBadge tier={media.author_donor_tier} testId="media-author-donor" /></p>
              <p className="font-mono text-[10px] text-[#52525B]">@{media.author_username}</p>
            </div>
            <span className="ml-auto text-[#52525B] group-hover:text-[var(--kv-link)] font-mono text-[10px] uppercase tracking-wider transition-colors">View →</span>
          </Link>

          {!editing && media.tagged_users?.length > 0 && (
            <div className="mb-4"><TaggedPeople people={media.tagged_users} max={8} testid="detail-tagged" meId={user?.id} onRemoveMe={removeMe} /></div>
          )}
          {!editing && media.description && <p data-testid="detail-description" className="text-[#A1A1AA] text-sm mb-4 whitespace-pre-wrap"><MentionText text={media.description} /></p>}
          {!editing && !media.description && media.ai_caption && (
            <p data-testid="ai-caption" className="text-[#A1A1AA] text-sm mb-4 italic flex items-start gap-1.5"><Sparkles size={13} className="text-[#7c3aed] mt-0.5 shrink-0" /> {media.ai_caption}</p>
          )}

          {!editing && (
            <div className="mb-5">
              <div className="flex items-center gap-3 mb-3">
                <span className="h-px w-8 bg-[rgb(0_102_255_/_0.70)]" />
                <span className="font-mono text-[10px] tracking-[0.3em] text-[var(--kv-link)] uppercase">Semantic Index</span>
              </div>
              <div className="flex flex-wrap gap-2 items-center">
              {media.category && (
                <span data-testid="detail-category" className="rounded-full border border-[#a78bfa]/40 bg-[#a78bfa]/10 px-3 py-1 font-mono text-[10px] text-[#a78bfa] uppercase tracking-wider">{media.category}</span>
              )}
              {media.tags.map((t) => (
                <Link key={t} to={`/explore?tag=${t}`} data-testid={`detail-tag-${t}`} className="rounded-full border border-white/[0.06] bg-white/[0.04] px-3 py-1 font-mono text-[10px] text-[#A1A1AA] hover:text-[var(--kv-link)] hover:border-[rgb(106_168_255_/_0.40)] transition-colors uppercase tracking-wider">#{t}</Link>
              ))}
              {canEdit && (
                <button data-testid="ai-data-config-btn" onClick={aiDataConfig} disabled={reanalyzing} title="Run AI names, tags, description & thumbnail for this post" className="flex items-center gap-1.5 rounded-full border border-[#a78bfa]/40 px-3 py-1 font-mono text-[10px] text-[#a78bfa] hover:bg-[#7c3aed] hover:text-white transition-colors uppercase tracking-wider disabled:opacity-50">
                  {reanalyzing ? <Loader2 size={11} className="animate-spin" /> : <Sparkles size={11} />} {reanalyzing ? "Processing…" : "AI Data Config"}
                </button>
              )}
              {canEdit && media.media_type === "image" && (
                <button data-testid="upscale-btn" onClick={upscale} disabled={upscaling} title="Upscale this photo to a higher resolution (replaces in place)" className="flex items-center gap-1.5 rounded-full border border-[#31A24C]/40 px-3 py-1 font-mono text-[10px] text-[#31A24C] hover:bg-[#31A24C] hover:text-black transition-colors uppercase tracking-wider disabled:opacity-50">
                  {upscaling ? <Loader2 size={11} className="animate-spin" /> : <Maximize2 size={11} />} {upscaling ? "Upscaling…" : "Upscale"}
                </button>
              )}
            </div>
            </div>
          )}

          <div className="sticky top-20 z-20 flex items-center gap-3 mb-6 bg-[#0A0A0A]/85 backdrop-blur-xl border border-white/[0.06] rounded-2xl px-4 py-3 shadow-[0_10px_30px_-12px_rgba(0,0,0,0.9)]">
            <button data-testid="like-btn" onClick={like} className={`flex items-center gap-2 px-4 py-2.5 rounded-full font-heading uppercase tracking-widest text-xs transition-all border ${media.liked ? "bg-[#0066FF] border-[#0066FF] text-white shadow-[0_4px_14px_rgba(0,102,255,0.4)]" : "border-white/10 text-white hover:border-[#0066FF] hover:-translate-y-0.5"}`}>
              <Heart size={15} fill={media.liked ? "white" : "none"} /> {media.likes_count}
            </button>
            <ReblogButton item={media} testid="reblog-btn" onChange={(c) => setMedia((m) => ({ ...m, ...c }))}
              className="flex items-center gap-2 px-4 py-2.5 rounded-full border border-white/10 hover:border-[#00E676] text-xs font-heading uppercase tracking-widest transition-colors" />
            <button data-testid="notes-btn" onClick={() => setShowNotes(true)} className="text-[#A1A1AA] hover:text-white font-mono text-xs">{(media.likes_count || 0) + (media.reblogs_count || 0)} notes</button>
            <span className="flex items-center gap-1.5 text-[#A1A1AA] font-mono text-xs"><MessageCircle size={14} /> {media.comments_count}</span>
            <span className="flex items-center gap-1.5 text-[#A1A1AA] font-mono text-xs"><Eye size={14} /> {media.views}</span>
            <SaveButton item={media} variant="inline" onChange={(saved) => setMedia((x) => ({ ...x, saved }))} />
            {user?.id && !media.is_private && <CollectionPicker userId={user.id} mediaId={id}/>}
            <DownloadButton media={media} canEdit={canEdit} onChange={(allow_download) => setMedia((m) => ({ ...m, allow_download }))} />
            {canEdit && (
              <button data-testid="visibility-toggle-btn" onClick={toggleVisibility} disabled={togglingVis} className={`ml-auto flex items-center gap-2 px-4 py-2.5 rounded-full font-heading uppercase tracking-widest text-xs transition-colors border disabled:opacity-50 ${media.is_private ? "bg-[#0066FF] border-[#0066FF] text-white hover:bg-[#0055CC]" : "border-white/10 text-white hover:border-[#0066FF]"}`}>
                {togglingVis ? <Loader2 size={14} className="animate-spin" /> : media.is_private ? <Globe size={14} /> : <EyeOff size={14} />}
                {media.is_private ? "Publish" : "Make private"}
              </button>
            )}
            {canEdit && (
              <button data-testid="delete-btn" onClick={del} className={`${media.is_private ? "" : "ml-auto "}text-[#52525B] hover:text-[#FF2A5F] transition-colors p-2`}><Trash2 size={16} /></button>
            )}
            {!canEdit && <span className="ml-auto"><PostMenu item={media} testid="media-menu" /></span>}
          </div>
          <NotesModal mediaId={media.id} open={showNotes} onClose={() => setShowNotes(false)} />
          {canEdit && media.is_private && (
            <ScheduleControl mediaId={media.id} publishAt={media.publish_at} onChange={(publish_at) => setMedia((m) => ({ ...m, publish_at }))} />
          )}

          <AdBanner zone="1121861" width={300} height={100} className="mb-6 border-y border-[#1C1C1F]" />

          <CommentThread
            mediaId={id}
            locked={media.comments_locked}
            onCountChange={(d) => setMedia((m) => ({ ...m, comments_count: Math.max(0, (m.comments_count || 0) + d) }))}
          />
        </div>
      </div>

      {related.length > 0 && (
        <section className="mt-16" data-testid="related-section">
          <p className="text-sm text-[#A1A1AA] mb-3">Discover related media through the existing KSI recommendations. Open any result to continue exploring.</p>
          <div className="flex items-center gap-3 mb-5">
            <span className="font-mono text-[10px] tracking-[0.3em] text-[var(--kv-link)] uppercase">Matched by the Semantic Index</span>
            <span className="h-px flex-1 bg-gradient-to-r from-white/15 to-transparent" />
          </div>
          <h2 className="font-heading uppercase text-2xl tracking-tight text-white mb-6">More like this</h2>
          <div className="columns-2 sm:columns-3 lg:columns-4 gap-3 [column-fill:_balance]">
            {related.map((m) => (
              <div key={m.id} className="mb-3 break-inside-avoid" data-testid={`related-item-${m.id}`}>
                <MediaCard item={m} />
                {m.why_concepts?.length > 0 && (
                  <div className="flex flex-wrap gap-1 -mt-1 mb-1 px-0.5" data-testid={`related-concepts-${m.id}`}>
                    {m.why_concepts.map((c) => (
                      <Link key={c.key} to={`/c/${c.key}`} className="text-[10px] text-[var(--kv-link)] bg-[rgb(0_102_255_/_0.10)] border border-[rgb(106_168_255_/_0.25)] px-2 py-0.5 rounded-full hover:bg-[rgb(0_102_255_/_0.20)] transition-colors">{c.label}</Link>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

function CollectionPicker({userId,mediaId}) {
  const [rows,setRows]=useState([]);
  const [revision,setRevision]=useState(null);
  const [busy,setBusy]=useState(false);
  const reload=async()=>{setRevision(null);try{const {data}=await api.get("/me/collections");setRows(data.rows);setRevision(data.revision);setError("")}catch{setError("Unable to load collections.")}};
  const [open,setOpen]=useState(false);
  const [name,setName]=useState("");
  const [error,setError]=useState("");
  const write=async next=>{if(busy||revision===null)return false;setBusy(true);try{const {data}=await api.put("/me/collections",{rows:next,revision});setRows(data.rows);setRevision(data.revision);setError("");return true}catch{setError("Unable to save. Close and reopen collections to refresh.");return false}finally{setBusy(false)}};
  const create=async()=>{const n=name.trim();if(!n||rows.length>=30)return;if(rows.some(c=>c.name.toLowerCase()===n.toLowerCase())){setError("Collection already exists.");return}if(await write([...rows,{id:crypto.randomUUID(),name:n,items:[String(mediaId)]}]))setName("")};
  return <div><button type="button" className="kv-button" aria-expanded={open} onClick={()=>{if(!open)reload();setOpen(!open)}}>Collections</button>{open&&<div className="aurora-collections"><p>Private collections synced to your account.</p>{rows.map(c=><button type="button" className="kv-button" key={c.id} disabled={busy||revision===null} aria-pressed={c.items.includes(String(mediaId))} onClick={()=>write(rows.map(x=>x.id===c.id?{...x,items:x.items.includes(String(mediaId))?x.items.filter(i=>i!==String(mediaId)):[...x.items,String(mediaId)].slice(0,200)}:x))}>{c.items.includes(String(mediaId))?"✓ ":"+ "}{c.name}</button>)}<input aria-label="New collection name" maxLength={60} value={name} onChange={e=>setName(e.target.value)} placeholder="New collection"/><button type="button" className="kv-button" disabled={busy||revision===null||!name.trim()||rows.length>=30} onClick={create}>Create and add</button>{error&&<p role="alert">{error}</p>}</div>}</div>;
}
