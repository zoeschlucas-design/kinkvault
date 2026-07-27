import { Link } from "react-router-dom";
import { Heart, MessageCircle, Play, Eye, Lock } from "lucide-react";
import { mediaSrc } from "../lib/api";

export default function MediaCard({ item, index = 0 }) {
  return (
    <Link
      to={`/media/${item.id}`}
      data-testid={`media-card-${item.id}`}
      className="relative group block overflow-hidden break-inside-avoid mb-2 sm:mb-3 bg-[#18191A] border border-[#393A3D] hover:border-[#1877F2]/60 transition-colors duration-300 fade-up"
      style={{ animationDelay: `${Math.min(index * 0.03, 0.4)}s` }}
    >
      {item.media_type === "video" ? (
        <video
          src={mediaSrc(item.url)}
          poster={item.thumb_url ? mediaSrc(item.thumb_url) : undefined}
          className="w-full object-cover block min-h-[120px] bg-[#242526] transition-all duration-500 group-hover:scale-[1.04] opacity-85 group-hover:opacity-100 grayscale-[35%] group-hover:grayscale-0"
          muted
          loop
          playsInline
          preload="none"
          onMouseEnter={(e) => e.target.play().catch(() => {})}
          onMouseLeave={(e) => { e.target.pause(); e.target.currentTime = 0; }}
        />
      ) : (
        <img src={mediaSrc(item.thumb_url || item.url)} alt={item.ai_caption || item.title} loading="lazy" className="w-full object-cover block min-h-[120px] bg-[#242526] transition-all duration-500 group-hover:scale-[1.04] opacity-85 group-hover:opacity-100 grayscale-[35%] group-hover:grayscale-0" />
      )}

      {item.media_type === "video" && (
        <div className="absolute top-2 right-2 bg-black/60 backdrop-blur-md text-white p-1.5 border border-white/10">
          <Play size={13} fill="white" />
        </div>
      )}
      {item.is_private && (
        <div data-testid={`draft-badge-${item.id}`} className="absolute top-2 left-2 z-10 flex items-center gap-1 bg-[#1877F2] text-white px-2 py-0.5 font-mono text-[9px] uppercase tracking-wider">
          <Lock size={9} /> Draft
        </div>
      )}
      {item.category && (
        <div className={`absolute ${item.is_private ? "top-8" : "top-2"} left-2 opacity-0 group-hover:opacity-100 transition-opacity duration-300 bg-[#1877F2] text-white px-2 py-0.5 font-mono text-[9px] uppercase tracking-wider`}>{item.category}</div>
      )}

      <div className="absolute inset-0 bg-gradient-to-t from-black/95 via-black/15 to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-300 flex flex-col justify-end p-3">
        <div className="transform translate-y-3 group-hover:translate-y-0 transition-transform duration-300">
          <p className="text-white font-heading uppercase text-base tracking-tight line-clamp-1 leading-tight">{item.title}</p>
          <p className="text-[#B0B3B8] font-mono text-[10px] mb-2">@{item.author_username}</p>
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
