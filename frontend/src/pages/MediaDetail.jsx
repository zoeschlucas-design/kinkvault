import { useEffect, useState } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import api, { mediaSrc, formatApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Heart, MessageCircle, Eye, Trash2, Send, Loader2, ArrowLeft } from "lucide-react";
import { toast } from "sonner";

export default function MediaDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const { user } = useAuth();
  const [media, setMedia] = useState(null);
  const [comments, setComments] = useState([]);
  const [text, setText] = useState("");
  const [posting, setPosting] = useState(false);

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

  const del = async () => {
    if (!window.confirm("Delete this media permanently?")) return;
    try {
      await api.delete(`/media/${id}`);
      toast.success("Deleted");
      nav("/");
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail));
    }
  };

  if (!media) return <div className="flex justify-center py-32"><Loader2 className="animate-spin text-[#e50000]" size={32} /></div>;

  const canDelete = user && (user.id === media.author_id || user.role === "admin");

  return (
    <div className="max-w-[1400px] mx-auto px-4 sm:px-6 lg:px-8 py-6">
      <button onClick={() => nav(-1)} className="flex items-center gap-2 text-[#a0a0a0] hover:text-white font-mono text-xs uppercase tracking-wider mb-5 transition-colors" data-testid="back-btn">
        <ArrowLeft size={15} /> Back
      </button>

      <div className="grid lg:grid-cols-[1.6fr_1fr] gap-6">
        <div className="bg-black border border-[#222] flex items-center justify-center min-h-[300px]">
          {media.media_type === "video" ? (
            <video data-testid="detail-video" src={mediaSrc(media.url)} controls autoPlay loop className="w-full max-h-[80vh]" />
          ) : (
            <img data-testid="detail-image" src={mediaSrc(media.url)} alt={media.title} className="w-full max-h-[80vh] object-contain" />
          )}
        </div>

        <div>
          <h1 data-testid="detail-title" className="font-heading text-3xl sm:text-4xl uppercase tracking-tight text-white leading-none mb-3">{media.title}</h1>

          <Link to={`/u/${media.author_username}`} className="inline-flex items-center gap-2 mb-4 group">
            <div className="w-9 h-9 bg-[#e50000] flex items-center justify-center font-heading text-white text-sm">{media.author_username?.[0]?.toUpperCase()}</div>
            <div>
              <p className="text-white text-sm font-semibold group-hover:text-[#e50000] transition-colors">{media.author_display_name || media.author_username}</p>
              <p className="font-mono text-[10px] text-[#555]">@{media.author_username}</p>
            </div>
          </Link>

          {media.description && <p className="text-[#a0a0a0] text-sm mb-4 whitespace-pre-wrap">{media.description}</p>}

          <div className="flex flex-wrap gap-2 mb-5">
            {media.tags.map((t) => (
              <Link key={t} to={`/?tag=${t}`} data-testid={`detail-tag-${t}`} className="border border-[#222] bg-[#111] px-3 py-1 font-mono text-[10px] text-[#a0a0a0] hover:text-[#e50000] hover:border-[#e50000] transition-colors uppercase tracking-wider">#{t}</Link>
            ))}
          </div>

          <div className="flex items-center gap-3 mb-6 border-y border-[#222] py-4">
            <button data-testid="like-btn" onClick={like} className={`flex items-center gap-2 px-4 py-2.5 font-heading uppercase tracking-widest text-xs transition-colors border ${media.liked ? "bg-[#e50000] border-[#e50000] text-white" : "border-[#222] text-white hover:border-[#e50000]"}`}>
              <Heart size={15} fill={media.liked ? "white" : "none"} /> {media.likes_count}
            </button>
            <span className="flex items-center gap-1.5 text-[#a0a0a0] font-mono text-xs"><MessageCircle size={14} /> {media.comments_count}</span>
            <span className="flex items-center gap-1.5 text-[#a0a0a0] font-mono text-xs"><Eye size={14} /> {media.views}</span>
            {canDelete && (
              <button data-testid="delete-btn" onClick={del} className="ml-auto text-[#555] hover:text-[#e50000] transition-colors p-2"><Trash2 size={16} /></button>
            )}
          </div>

          <form onSubmit={submitComment} className="mb-5">
            <div className="flex gap-2">
              <input data-testid="comment-input" value={text} onChange={(e) => setText(e.target.value)} placeholder={user ? "Add a comment…" : "Login to comment"} disabled={!user} className="flex-1 bg-[#111] border border-[#222] text-white text-sm px-4 py-2.5 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none disabled:opacity-50" />
              <button data-testid="comment-submit" disabled={posting || !user} className="bg-[#e50000] text-white px-4 hover:bg-[#ff1a1a] transition-colors disabled:opacity-50">{posting ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />}</button>
            </div>
          </form>

          <div className="space-y-4" data-testid="comments-list">
            {comments.map((c) => (
              <div key={c.id} className="flex gap-3">
                <div className="w-8 h-8 bg-[#1a1a1a] border border-[#222] flex items-center justify-center font-heading text-[#a0a0a0] text-xs shrink-0">{c.username?.[0]?.toUpperCase()}</div>
                <div>
                  <Link to={`/u/${c.username}`} className="font-mono text-[11px] text-white hover:text-[#e50000] transition-colors">@{c.username}</Link>
                  <p className="text-[#cdcdcd] text-sm">{c.text}</p>
                </div>
              </div>
            ))}
            {comments.length === 0 && <p className="text-[#555] text-sm font-mono">No comments yet.</p>}
          </div>
        </div>
      </div>
    </div>
  );
}
