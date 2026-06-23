import { Link } from "react-router-dom";
import { Heart, MessageCircle, Play, Eye } from "lucide-react";
import { mediaSrc } from "../lib/api";

export default function MediaCard({ item, index = 0 }) {
  return (
    <Link
      to={`/media/${item.id}`}
      data-testid={`media-card-${item.id}`}
      className="relative group block overflow-hidden break-inside-avoid mb-2 sm:mb-3 bg-[#111] fade-up"
      style={{ animationDelay: `${Math.min(index * 0.03, 0.4)}s` }}
    >
      {item.media_type === "video" ? (
        <video
          src={mediaSrc(item.url)}
          poster={item.thumb_url ? mediaSrc(item.thumb_url) : undefined}
          className="w-full object-cover block min-h-[120px] bg-[#0a0a0a]"
          muted
          loop
          playsInline
          preload="none"
          onMouseEnter={(e) => e.target.play().catch(() => {})}
          onMouseLeave={(e) => { e.target.pause(); e.target.currentTime = 0; }}
        />
      ) : (
        <img src={mediaSrc(item.thumb_url || item.url)} alt={item.title} loading="lazy" className="w-full object-cover block min-h-[120px] bg-[#0a0a0a]" />
      )}

      {item.media_type === "video" && (
        <div className="absolute top-2 right-2 bg-black/70 backdrop-blur text-white p-1.5">
          <Play size={13} fill="white" />
        </div>
      )}

      <div className="absolute inset-0 bg-gradient-to-t from-black/90 via-black/10 to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-300 flex flex-col justify-end p-3">
        <div className="transform translate-y-3 group-hover:translate-y-0 transition-all duration-300">
          <p className="text-white font-heading uppercase text-sm tracking-tight line-clamp-1">{item.title}</p>
          <p className="text-[#a0a0a0] font-mono text-[10px] mb-2">@{item.author_username}</p>
          <div className="flex items-center gap-3 text-white/90 font-mono text-[10px]">
            <span className="flex items-center gap-1"><Heart size={11} /> {item.likes_count}</span>
            <span className="flex items-center gap-1"><MessageCircle size={11} /> {item.comments_count}</span>
            <span className="flex items-center gap-1"><Eye size={11} /> {item.views}</span>
          </div>
        </div>
      </div>
    </Link>
  );
}
