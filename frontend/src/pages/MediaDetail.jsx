import { useEffect, useState } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import api, { mediaSrc, avatarSrc, formatApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import AdBanner from "../components/AdBanner";
import { Heart, MessageCircle, Eye, Trash2, Send, Loader2, ArrowLeft, Pencil, Check, X, Lock, Sparkles, EyeOff, Globe } from "lucide-react";
import { toast } from "sonner";

export default function MediaDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const { user } = useAuth();
  const [media, setMedia] = useState(null);
  const [comments, setComments] = useState([]);
  const [text, setText] = useState("");
  const [posting, setPosting] = useState(false);
  const [editing, setEditing] = useState(false);
  const [eTitle, setETitle] = useState("");
  const [eDesc, setEDesc] = useState("");
  const [eTags, setETags] = useState("");
  const [saving, setSaving] = useState(false);
  const [reanalyzing, setReanalyzing] = useState(false);
  const [togglingVis, setTogglingVis] = useState(false);

  useEffect(() => {
    api.get(`/media/${id}`).then(({ data }) => setMedia(data)).catch(() => nav("/"));
    api.get(`/media/${id}/comments`).then(({ data }) => setComments(data)).catch(() => {});
  }, [id, nav]);

  const like = async () => {
    if (!user) return nav("/login");
    const { data } = await api.post(`/media/${id}/like`);
    setMedia((m) => ({ ...m, liked: data.liked, likes_count: data.likes_count }));
  };

  const submitComment = async (e) => {
    e.preventDefault();
    if (!user) return nav("/login");
    if (!text.trim()) return;
    setPosting(true);
    try {
      const { data } = await api.post(`/media/${id}/comments`, { text });
      setComments((c) => [data, ...c]);
      setText("");
      setMedia((m) => ({ ...m, comments_count: m.comments_count + 1 }));
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail));
    } finally {
      setPosting(false);
    }
  };

  const delComment = async (cid) => {
    try {
      await api.delete(`/comments/${cid}`);
      setComments((c) => c.filter((x) => x.id !== cid));
      setMedia((m) => ({ ...m, comments_count: Math.max(0, m.comments_count - 1) }));
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail));
    }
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

  const startEdit = () => {
    setETitle(media.title);
    setEDesc(media.description || "");
    setETags((media.tags || []).join(", "));
    setEditing(true);
  };

  const saveEdit = async () => {
    setSaving(true);
    try {
      const { data } = await api.put(`/media/${id}`, { title: eTitle, description: eDesc, tags: eTags });
      setMedia((m) => ({ ...m, title: data.title, description: data.description, tags: data.tags }));
      setEditing(false);
      toast.success("Updated");
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail));
    } finally {
      setSaving(false);
    }
  };

  const reanalyze = async () => {
    setReanalyzing(true);
    try {
      await api.post(`/media/${id}/reanalyze`);
      toast.success("Re-analyzing… new tags will appear shortly.");
      const before = JSON.stringify(media.tags || []);
      let tries = 0;
      const poll = setInterval(async () => {
        tries += 1;
        try {
          const { data } = await api.get(`/media/${id}`);
          if (JSON.stringify(data.tags || []) !== before || tries >= 8) {
            setMedia((m) => ({ ...m, title: data.title || m.title, tags: data.tags, category: data.category, ai_caption: data.ai_caption }));
            clearInterval(poll);
            setReanalyzing(false);
            if (tries < 8) toast.success("AI tags updated");
            else setReanalyzing(false);
          }
        } catch {
          if (tries >= 8) { clearInterval(poll); setReanalyzing(false); }
        }
      }, 4000);
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Could not re-analyze");
      setReanalyzing(false);
    }
  };

  const toggleVisibility = async () => {
    const next = !media.is_private;
    setTogglingVis(true);
    try {
      await api.post(`/media/${id}/visibility`, { is_private: next });
      setMedia((m) => ({ ...m, is_private: next }));
      toast.success(next ? "Moved back to private drafts" : "Published — it's now public");
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Could not update visibility");
    } finally {
      setTogglingVis(false);
    }
  };

  if (!media) return <div className="flex justify-center py-32"><Loader2 className="animate-spin text-[#e50000]" size={32} /></div>;

  const isStaff = user && (user.role === "admin" || user.role === "moderator");
  const isOwner = user && user.id === media.author_id;
  const canEdit = isOwner || isStaff;
  const seoDesc = media.ai_caption || media.description || `${media.title} — ${(media.tags || []).join(", ")}`;
  const altText = media.ai_caption || media.title;

  return (
    <div className="max-w-[1400px] mx-auto px-4 sm:px-6 lg:px-8 pt-20 pb-16">
      <title>{`${media.title} · KinkVault`}</title>
      <meta name="description" content={seoDesc?.slice(0, 160)} />
      <meta property="og:title" content={media.title} />
      <meta property="og:description" content={seoDesc?.slice(0, 160)} />
      {media.thumb_url && <meta property="og:image" content={mediaSrc(media.thumb_url)} />}
      <button onClick={() => nav(-1)} className="flex items-center gap-2 text-[#a0a0a0] hover:text-white font-mono text-xs uppercase tracking-wider mb-5 transition-colors" data-testid="back-btn">
        <ArrowLeft size={15} /> Back
      </button>

      <div className="grid lg:grid-cols-[1.6fr_1fr] gap-6">
        <div className="bg-black border border-[#222] flex items-center justify-center min-h-[300px] relative">
          {media.is_private && canEdit && (
            <div data-testid="private-banner" className="absolute top-0 left-0 right-0 z-10 flex items-center gap-2 bg-[#e50000] text-white px-4 py-2 font-mono text-[11px] uppercase tracking-wider">
              <Lock size={13} /> Private draft — only you can see this
            </div>
          )}
          {media.media_type === "video" ? (
            <video data-testid="detail-video" src={mediaSrc(media.url)} controls autoPlay loop className="w-full max-h-[80vh]" />
          ) : (
            <img data-testid="detail-image" src={mediaSrc(media.url)} alt={altText} className="w-full max-h-[80vh] object-contain" />
          )}
        </div>

        <div>
          {editing ? (
            <div className="space-y-3 mb-4" data-testid="edit-media-form">
              <input data-testid="edit-title-input" value={eTitle} onChange={(e) => setETitle(e.target.value)} placeholder="Title" className="w-full bg-[#111] border border-[#222] text-white font-heading uppercase text-xl px-3 py-2 focus:outline-none focus:border-[#e50000] rounded-none" />
              <textarea data-testid="edit-desc-input" value={eDesc} onChange={(e) => setEDesc(e.target.value)} placeholder="Description" rows={3} className="w-full bg-[#111] border border-[#222] text-white text-sm px-3 py-2 focus:outline-none focus:border-[#e50000] rounded-none resize-none" />
              <input data-testid="edit-tags-input" value={eTags} onChange={(e) => setETags(e.target.value)} placeholder="Tags, comma separated" className="w-full bg-[#111] border border-[#222] text-white font-mono text-sm px-3 py-2 focus:outline-none focus:border-[#e50000] rounded-none" />
              <div className="flex gap-2">
                <button data-testid="edit-save-btn" onClick={saveEdit} disabled={saving} className="flex items-center gap-2 bg-[#e50000] text-white font-heading uppercase tracking-widest text-xs px-4 py-2.5 hover:bg-[#ff1a1a] transition-colors disabled:opacity-50">{saving ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />} Save</button>
                <button data-testid="edit-cancel-btn" onClick={() => setEditing(false)} className="flex items-center gap-2 border border-[#222] text-[#a0a0a0] font-heading uppercase tracking-widest text-xs px-4 py-2.5 hover:text-white transition-colors"><X size={14} /> Cancel</button>
              </div>
            </div>
          ) : (
            <div className="flex items-start justify-between gap-3 mb-3">
              <h1 data-testid="detail-title" className="font-heading text-3xl sm:text-4xl uppercase tracking-tight text-white leading-none">{media.title}</h1>
              {canEdit && (
                <button data-testid="edit-media-btn" onClick={startEdit} className="shrink-0 text-[#555] hover:text-[#e50000] transition-colors p-1.5 border border-[#222] hover:border-[#e50000]"><Pencil size={15} /></button>
              )}
            </div>
          )}

          <Link to={`/u/${media.author_username}`} className="inline-flex items-center gap-2 mb-4 group">
            {media.author_avatar ? (
              <img src={avatarSrc(media.author_avatar)} alt={media.author_username} className="w-9 h-9 object-cover border border-[#333]" />
            ) : (
              <div className="w-9 h-9 bg-[#e50000] flex items-center justify-center font-heading text-white text-sm">{media.author_username?.[0]?.toUpperCase()}</div>
            )}
            <div>
              <p className="text-white text-sm font-semibold group-hover:text-[#e50000] transition-colors">{media.author_display_name || media.author_username}</p>
              <p className="font-mono text-[10px] text-[#555]">@{media.author_username}</p>
            </div>
          </Link>

          {!editing && media.description && <p className="text-[#a0a0a0] text-sm mb-4 whitespace-pre-wrap">{media.description}</p>}
          {!editing && !media.description && media.ai_caption && (
            <p data-testid="ai-caption" className="text-[#888] text-sm mb-4 italic flex items-start gap-1.5"><Sparkles size={13} className="text-[#7c3aed] mt-0.5 shrink-0" /> {media.ai_caption}</p>
          )}

          {!editing && (
            <div className="flex flex-wrap gap-2 mb-5 items-center">
              {media.category && (
                <span data-testid="detail-category" className="border border-[#7c3aed] bg-[#1a0a2e] px-3 py-1 font-mono text-[10px] text-[#a78bfa] uppercase tracking-wider">{media.category}</span>
              )}
              {media.tags.map((t) => (
                <Link key={t} to={`/explore?tag=${t}`} data-testid={`detail-tag-${t}`} className="border border-[#222] bg-[#111] px-3 py-1 font-mono text-[10px] text-[#a0a0a0] hover:text-[#e50000] hover:border-[#e50000] transition-colors uppercase tracking-wider">#{t}</Link>
              ))}
              {canEdit && (
                <button data-testid="reanalyze-btn" onClick={reanalyze} disabled={reanalyzing} title="Re-run AI auto-tagging on this media" className="flex items-center gap-1.5 border border-[#7c3aed] px-3 py-1 font-mono text-[10px] text-[#a78bfa] hover:bg-[#7c3aed] hover:text-white transition-colors uppercase tracking-wider disabled:opacity-50">
                  {reanalyzing ? <Loader2 size={11} className="animate-spin" /> : <Sparkles size={11} />} {reanalyzing ? "Analyzing…" : "Re-run AI tags"}
                </button>
              )}
            </div>
          )}

          <div className="flex items-center gap-3 mb-6 border-y border-[#222] py-4">
            <button data-testid="like-btn" onClick={like} className={`flex items-center gap-2 px-4 py-2.5 font-heading uppercase tracking-widest text-xs transition-colors border ${media.liked ? "bg-[#e50000] border-[#e50000] text-white" : "border-[#222] text-white hover:border-[#e50000]"}`}>
              <Heart size={15} fill={media.liked ? "white" : "none"} /> {media.likes_count}
            </button>
            <span className="flex items-center gap-1.5 text-[#a0a0a0] font-mono text-xs"><MessageCircle size={14} /> {media.comments_count}</span>
            <span className="flex items-center gap-1.5 text-[#a0a0a0] font-mono text-xs"><Eye size={14} /> {media.views}</span>
            {canEdit && (
              <button data-testid="visibility-toggle-btn" onClick={toggleVisibility} disabled={togglingVis} className={`ml-auto flex items-center gap-2 px-4 py-2.5 font-heading uppercase tracking-widest text-xs transition-colors border disabled:opacity-50 ${media.is_private ? "bg-[#e50000] border-[#e50000] text-white hover:bg-[#ff1a1a]" : "border-[#222] text-white hover:border-[#e50000]"}`}>
                {togglingVis ? <Loader2 size={14} className="animate-spin" /> : media.is_private ? <Globe size={14} /> : <EyeOff size={14} />}
                {media.is_private ? "Publish" : "Make private"}
              </button>
            )}
            {canEdit && (
              <button data-testid="delete-btn" onClick={del} className={`${media.is_private ? "" : "ml-auto "}text-[#555] hover:text-[#e50000] transition-colors p-2`}><Trash2 size={16} /></button>
            )}
          </div>

          <AdBanner zone="1121861" width={300} height={100} className="mb-6 border-y border-[#222]" />

          {media.comments_locked ? (
            <div data-testid="comments-locked" className="flex items-center gap-2 text-[#a0a0a0] font-mono text-xs border border-[#222] bg-[#0a0a0a] px-4 py-3 mb-5"><Lock size={14} /> Comments are locked on this post.</div>
          ) : (
            <form onSubmit={submitComment} className="mb-5">
              <div className="flex gap-2">
                <input data-testid="comment-input" value={text} onChange={(e) => setText(e.target.value)} placeholder={user ? "Add a comment…" : "Login to comment"} disabled={!user} className="flex-1 bg-[#111] border border-[#222] text-white text-sm px-4 py-2.5 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none disabled:opacity-50" />
                <button data-testid="comment-submit" disabled={posting || !user} className="bg-[#e50000] text-white px-4 hover:bg-[#ff1a1a] transition-colors disabled:opacity-50">{posting ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />}</button>
              </div>
            </form>
          )}

          <div className="space-y-4" data-testid="comments-list">
            {comments.map((c) => (
              <div key={c.id} className="flex gap-3 group">
                {c.avatar_url ? (
                  <img src={avatarSrc(c.avatar_url)} alt={c.username} className="w-8 h-8 object-cover border border-[#222] shrink-0" />
                ) : (
                  <div className="w-8 h-8 bg-[#1a1a1a] border border-[#222] flex items-center justify-center font-heading text-[#a0a0a0] text-xs shrink-0">{c.username?.[0]?.toUpperCase()}</div>
                )}
                <div className="flex-1">
                  <Link to={`/u/${c.username}`} className="font-mono text-[11px] text-white hover:text-[#e50000] transition-colors">@{c.username}</Link>
                  <p className="text-[#cdcdcd] text-sm">{c.text}</p>
                </div>
                {user && (isStaff || c.user_id === user.id) && (
                  <button data-testid={`comment-delete-${c.id}`} onClick={() => delComment(c.id)} className="opacity-0 group-hover:opacity-100 text-[#555] hover:text-[#e50000] transition-all p-1"><Trash2 size={13} /></button>
                )}
              </div>
            ))}
            {comments.length === 0 && <p className="text-[#555] text-sm font-mono">No comments yet.</p>}
          </div>
        </div>
      </div>
    </div>
  );
}
