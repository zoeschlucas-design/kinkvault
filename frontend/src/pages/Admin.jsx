import { useEffect, useState } from "react";
import api, { mediaSrc, formatApiError } from "../lib/api";
import { Link } from "react-router-dom";
import { Trash2, Users, Film, ImageIcon, MessageCircle, Layers, Loader2 } from "lucide-react";
import { toast } from "sonner";

export default function Admin() {
  const [stats, setStats] = useState(null);
  const [media, setMedia] = useState([]);
  const [loading, setLoading] = useState(true);

  const load = async () => {
    setLoading(true);
    try {
      const [{ data: s }, { data: m }] = await Promise.all([
        api.get("/admin/stats"),
        api.get("/admin/media", { params: { limit: 100 } }),
      ]);
      setStats(s);
      setMedia(m);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  const remove = async (id) => {
    if (!window.confirm("Remove this content?")) return;
    try {
      await api.delete(`/media/${id}`);
      setMedia((m) => m.filter((x) => x.id !== id));
      toast.success("Removed");
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail));
    }
  };

  if (loading) return <div className="flex justify-center py-32"><Loader2 className="animate-spin text-[#e50000]" size={32} /></div>;

  const cards = [
    { label: "Users", value: stats?.users, icon: Users },
    { label: "Media", value: stats?.media, icon: Layers },
    { label: "Videos", value: stats?.videos, icon: Film },
    { label: "Photos", value: stats?.images, icon: ImageIcon },
    { label: "Comments", value: stats?.comments, icon: MessageCircle },
  ];

  return (
    <div className="max-w-[1600px] mx-auto px-4 sm:px-6 lg:px-8 py-10">
      <h1 className="font-heading text-4xl uppercase tracking-tighter text-white mb-1">Admin <span className="text-[#e50000]">Control</span></h1>
      <p className="text-[#a0a0a0] text-sm mb-8">Moderate content &amp; monitor the platform.</p>

      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 mb-10">
        {cards.map((c) => (
          <div key={c.label} data-testid={`stat-${c.label.toLowerCase()}`} className="border border-[#222] bg-[#0a0a0a] p-5">
            <c.icon className="text-[#e50000] mb-3" size={20} />
            <p className="font-heading text-4xl text-white leading-none">{c.value ?? 0}</p>
            <p className="font-mono text-[10px] text-[#555] uppercase tracking-wider mt-1">{c.label}</p>
          </div>
        ))}
      </div>

      <h2 className="font-heading text-2xl uppercase tracking-tight text-white mb-4">All Media</h2>
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3" data-testid="admin-media-grid">
        {media.map((m) => (
          <div key={m.id} className="border border-[#222] bg-[#0a0a0a] group relative">
            <Link to={`/media/${m.id}`}>
              {m.media_type === "video" ? (
                <video src={mediaSrc(m.url)} className="w-full h-32 object-cover" muted />
              ) : (
                <img src={mediaSrc(m.url)} alt={m.title} className="w-full h-32 object-cover" />
              )}
            </Link>
            <div className="p-2">
              <p className="text-white text-xs font-semibold line-clamp-1">{m.title}</p>
              <p className="font-mono text-[9px] text-[#555]">@{m.author_username}</p>
            </div>
            <button data-testid={`admin-delete-${m.id}`} onClick={() => remove(m.id)} className="absolute top-1 right-1 bg-black/70 text-white p-1.5 opacity-0 group-hover:opacity-100 hover:bg-[#e50000] transition-all">
              <Trash2 size={14} />
            </button>
          </div>
        ))}
      </div>
      {media.length === 0 && <p className="text-[#555] font-mono text-sm py-10 text-center">No media yet.</p>}
    </div>
  );
}
