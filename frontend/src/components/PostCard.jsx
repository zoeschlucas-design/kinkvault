import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import api, { mediaSrc, avatarSrc } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Heart, MessageCircle, Share2, Eye, Play, Lock, Volume2, VolumeX, Send, Trash2, Loader2 } from "lucide-react";
import { toast } from "sonner";

function timeAgo(iso) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  if (s < 604800) return `${Math.floor(s / 86400)}d`;
  return new Date(iso).toLocaleDateString();
}

export default function PostCard({ item: initial }) {
  const { user } = useAuth();
  const nav = useNavigate();
  const [item, setItem] = useState(initial);
  const [muted, setMuted] = useState(true);
  const [showComments, setShowComments] = useState(false);
  const [comments, setComments] = useState(null); // null = not loaded yet
  const [commentText, setCommentText] = useState("");
  const [posting, setPosting] = useState(false);
  const containerRef = useRef(null);
  const videoRef = useRef(null);
  const isVideo = item.media_type === "video";

  useEffect(() => { setItem(initial); }, [initial]);

  // autoplay muted when the video scrolls into view
  useEffect(() => {
    if (!isVideo) return;
    const el = containerRef.current;
    const v = videoRef.current;
    if (!el || !v) return;
    const obs = new IntersectionObserver(
      ([e]) => {
        if (e.isIntersecting && e.intersectionRatio > 0.55) v.play().catch(() => {});
        else v.pause();
      },
      { threshold: [0.55] }
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [isVideo]);

  const like = async () => {
    if (!user) return nav("/login");
    try {
      const { data } = await api.post(`/media/${item.id}/like`);
      setItem((m) => ({ ...m, liked: data.liked, likes_count: data.likes_count }));
    } catch { /* noop */ }
  };

  const share = () => {
    const url = `${window.location.origin}/media/${item.id}`;
    if (navigator.share) navigator.share({ title: item.title, url }).catch(() => {});
    else { navigator.clipboard?.writeText(url); toast.success("Link copied"); }
  };

  const toggleComments = async () => {
    const next = !showComments;
    setShowComments(next);
    if (next && comments === null) {
      try { const { data } = await api.get(`/media/${item.id}/comments`); setComments(data); }
      catch { setComments([]); }
    }
  };

  const postComment = async (e) => {
    e.preventDefault();
    if (!user) return nav("/login");
    const t = commentText.trim();
    if (!t) return;
    setPosting(true);
    try {
      const { data } = await api.post(`/media/${item.id}/comments`, { text: t });
      setComments((c) => [data, ...(c || [])]);
      setItem((m) => ({ ...m, comments_count: (m.comments_count || 0) + 1 }));
      setCommentText("");
    } catch (err) {
      toast.error(err.response?.status === 403 ? "Comments are locked on this post" : "Couldn't post comment");
    } finally { setPosting(false); }
  };

  const deleteComment = async (cid) => {
    try {
      await api.delete(`/comments/${cid}`);
      setComments((c) => (c || []).filter((x) => x.id !== cid));
      setItem((m) => ({ ...m, comments_count: Math.max(0, (m.comments_count || 0) - 1) }));
    } catch { /* noop */ }
  };

  const name = item.author_username;

  return (
    <article data-testid={`post-card-${item.id}`} className="bg-[#242526] border border-[#393A3D] rounded-xl overflow-hidden mb-4 animate-in fade-in slide-in-from-bottom-2 duration-500">
      {/* header */}
      <div className="flex items-center justify-between p-3 sm:p-4">
        <Link to={`/u/${name}`} data-testid={`post-author-${item.id}`} className="flex items-center gap-3 group min-w-0">
          {item.author_avatar ? (
            <img src={avatarSrc(item.author_avatar)} alt={name} className="w-10 h-10 rounded-full object-cover bg-[#3A3B3C]" />
          ) : (
            <div className="w-10 h-10 rounded-full bg-[#1877F2] flex items-center justify-center text-white font-semibold">{name?.[0]?.toUpperCase()}</div>
          )}
          <div className="min-w-0">
            <p className="text-[#E4E6EB] font-semibold text-[15px] leading-tight truncate group-hover:underline">@{name}</p>
            <p className="text-[#8A8D91] text-xs flex items-center gap-1.5">
              {timeAgo(item.created_at)}
              {item.category && <span className="text-[#4599FF]">· {item.category}</span>}
            </p>
          </div>
        </Link>
        {item.is_private && (
          <span data-testid={`draft-badge-${item.id}`} className="flex items-center gap-1 bg-[#F1A817] text-black px-2 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wide">
            <Lock size={10} /> Draft
          </span>
        )}
      </div>

      {/* title / caption */}
      {(item.title || item.ai_caption || item.description) && (
        <div className="px-3 sm:px-4 pb-3">
          {item.title && <h2 className="text-[#E4E6EB] font-semibold text-lg leading-snug">{item.title}</h2>}
          {(item.description || item.ai_caption) && (
            <p className="text-[#B0B3B8] text-sm mt-1 leading-relaxed">{item.description || item.ai_caption}</p>
          )}
        </div>
      )}

      {/* media */}
      <Link to={`/media/${item.id}`} ref={containerRef} className="block relative bg-black max-h-[80vh] overflow-hidden" data-testid={`post-media-${item.id}`}>
        {isVideo ? (
          <>
            <video
              ref={videoRef}
              src={mediaSrc(item.url)}
              poster={item.thumb_url ? mediaSrc(item.thumb_url) : undefined}
              muted={muted}
              loop
              playsInline
              preload="metadata"
              className="w-full max-h-[80vh] object-contain bg-black"
              onClick={(e) => { e.preventDefault(); nav(`/media/${item.id}`); }}
            />
            <button
              data-testid={`post-mute-${item.id}`}
              onClick={(e) => { e.preventDefault(); setMuted((m) => !m); }}
              className="absolute bottom-3 right-3 w-9 h-9 rounded-full bg-black/60 hover:bg-black/80 flex items-center justify-center text-white transition-colors"
              aria-label={muted ? "Unmute" : "Mute"}
            >
              {muted ? <VolumeX size={17} /> : <Volume2 size={17} />}
            </button>
            <span className="absolute top-3 left-3 bg-black/60 text-white p-1.5 rounded-md pointer-events-none"><Play size={13} fill="white" /></span>
          </>
        ) : (
          <img src={mediaSrc(item.url)} alt={item.ai_caption || item.title} loading="lazy" className="w-full max-h-[80vh] object-contain bg-black" />
        )}
      </Link>

      {/* tags */}
      {item.tags?.length > 0 && (
        <div className="flex flex-wrap gap-2 px-3 sm:px-4 pt-3">
          {item.tags.slice(0, 6).map((t) => (
            <Link key={t} to={`/explore?tag=${t}`} className="px-2.5 py-1 rounded-full bg-[#3A3B3C] text-[#E4E6EB] text-xs font-medium hover:bg-[#4E4F50] transition-colors">#{t}</Link>
          ))}
        </div>
      )}

      {/* counts */}
      <div className="flex items-center justify-between px-4 pt-3 pb-1 text-[#8A8D91] text-[13px]">
        <span className="flex items-center gap-1">{item.likes_count > 0 && (<><Heart size={13} className="text-[#E60023]" fill="#E60023" /> {item.likes_count}</>)}</span>
        <span className="flex items-center gap-3">
          {item.comments_count > 0 && <span>{item.comments_count} comments</span>}
          <span className="flex items-center gap-1"><Eye size={13} /> {item.views}</span>
        </span>
      </div>

      {/* action bar */}
      <div className="flex items-center justify-between px-2 py-1 mx-2 border-t border-[#393A3D]">
        <button data-testid={`post-like-${item.id}`} onClick={like} className={`flex-1 flex items-center justify-center gap-2 py-2 rounded-md hover:bg-[#3A3B3C] transition-colors font-semibold text-sm ${item.liked ? "text-[#E60023]" : "text-[#B0B3B8]"}`}>
          <Heart size={19} fill={item.liked ? "#E60023" : "none"} /> Like
        </button>
        <button data-testid={`post-comment-${item.id}`} onClick={toggleComments} className={`flex-1 flex items-center justify-center gap-2 py-2 rounded-md hover:bg-[#3A3B3C] transition-colors font-semibold text-sm ${showComments ? "text-[#4599FF]" : "text-[#B0B3B8]"}`}>
          <MessageCircle size={19} /> Comment
        </button>
        <button data-testid={`post-share-${item.id}`} onClick={share} className="flex-1 flex items-center justify-center gap-2 py-2 rounded-md hover:bg-[#3A3B3C] transition-colors font-semibold text-sm text-[#B0B3B8]">
          <Share2 size={19} /> Share
        </button>
      </div>

      {showComments && (
        <div className="border-t border-[#393A3D] px-3 sm:px-4 py-3" data-testid={`comments-section-${item.id}`}>
          {user ? (
            <form onSubmit={postComment} className="flex items-center gap-2 mb-3">
              {user.avatar_url ? (
                <img src={avatarSrc(user.avatar_url)} alt="" className="w-8 h-8 rounded-full object-cover bg-[#3A3B3C] shrink-0" />
              ) : (
                <div className="w-8 h-8 rounded-full bg-[#1877F2] flex items-center justify-center text-white text-sm font-semibold shrink-0">{user.username?.[0]?.toUpperCase()}</div>
              )}
              <input
                data-testid={`comment-input-${item.id}`}
                value={commentText}
                onChange={(e) => setCommentText(e.target.value)}
                placeholder="Write a comment…"
                className="flex-1 min-w-0 bg-[#3A3B3C] rounded-full px-4 py-2 text-sm text-[#E4E6EB] placeholder:text-[#8A8D91] focus:outline-none focus:ring-1 focus:ring-[#1877F2]"
              />
              <button data-testid={`comment-submit-${item.id}`} disabled={posting || !commentText.trim()} className="w-9 h-9 rounded-full bg-[#1877F2] hover:bg-[#166FE5] disabled:opacity-40 flex items-center justify-center text-white shrink-0 transition-colors">
                {posting ? <Loader2 size={15} className="animate-spin" /> : <Send size={15} />}
              </button>
            </form>
          ) : (
            <button onClick={() => nav("/login")} className="text-sm text-[#4599FF] hover:underline mb-3">Log in to join the conversation</button>
          )}

          {comments === null ? (
            <div className="flex justify-center py-3"><Loader2 className="animate-spin text-[#1877F2]" size={18} /></div>
          ) : comments.length === 0 ? (
            <p className="text-[#8A8D91] text-sm py-1">No comments yet — be the first.</p>
          ) : (
            <div className="space-y-3">
              {comments.map((c) => (
                <div key={c.id} className="flex items-start gap-2 group" data-testid={`comment-${c.id}`}>
                  {c.avatar_url ? (
                    <img src={avatarSrc(c.avatar_url)} alt="" className="w-8 h-8 rounded-full object-cover bg-[#3A3B3C] shrink-0" />
                  ) : (
                    <div className="w-8 h-8 rounded-full bg-[#3A3B3C] flex items-center justify-center text-[#E4E6EB] text-sm font-semibold shrink-0">{c.username?.[0]?.toUpperCase()}</div>
                  )}
                  <div className="flex-1 min-w-0">
                    <div className="bg-[#3A3B3C] rounded-2xl px-3 py-2 inline-block max-w-full">
                      <Link to={`/u/${c.username}`} className="text-[13px] font-semibold text-[#E4E6EB] hover:underline">@{c.username}</Link>
                      <p className="text-sm text-[#E4E6EB] break-words whitespace-pre-wrap">{c.text}</p>
                    </div>
                    <span className="text-[11px] text-[#8A8D91] ml-3">{timeAgo(c.created_at)}</span>
                  </div>
                  {user && (user.id === c.user_id || user.role === "admin" || user.role === "moderator") && (
                    <button data-testid={`comment-delete-${c.id}`} onClick={() => deleteComment(c.id)} className="opacity-0 group-hover:opacity-100 text-[#8A8D91] hover:text-[#E60023] transition-all p-1 shrink-0"><Trash2 size={13} /></button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </article>
  );
}
