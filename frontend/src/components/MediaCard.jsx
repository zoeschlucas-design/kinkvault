import { Link } from "react-router-dom";
import { Heart, MessageCircle, Play, Eye, Lock, Layers } from "lucide-react";
import { mediaSrc } from "../lib/api";

export default function MediaCard({ item, index = 0 }) {
  return (
    <Link
      to={`/media/${item.id}`}
      data-testid={`media-card-${item.id}`}
      className="relative group block overflow-hidden break-inside-avoid mb-2 sm:mb-3 rounded-xl bg-[#0A0A0A] border border-white/[0.06] shadow-[0_10px_30px_-14px_rgba(0,0,0,0.9)] hover:border-[#00E5FF]/40 hover:shadow-[0_18px_44px_-16px_rgba(0,229,255,0.28)] hover:-translate-y-1 transition-[transform,box-shadow,border-color] duration-300 fade-up"
      style={{ animationDelay: `${Math.min(index * 0.03, 0.4)}s` }}
    >
      {item.media_type === "video" ? (
        <video
          src={mediaSrc(item.url)}
          poster={item.thumb_url ? mediaSrc(item.thumb_url) : undefined}
          className="w-full object-cover block min-h-[120px] bg-[#0A0A0A] transition-all duration-500 group-hover:scale-[1.05] opacity-90 group-hover:opacity-100 grayscale-[25%] group-hover:grayscale-0"
          muted
          loop
          playsInline
          preload="none"
          onMouseEnter={(e) => e.target.play().catch(() => {})}
          onMouseLeave={(e) => { e.target.pause(); e.target.currentTime = 0; }}
        />
      ) : (
        <img src={mediaSrc(item.thumb_url || item.url)} alt={item.ai_caption || item.title} loading="lazy" className="w-full object-cover block min-h-[120px] bg-[#0A0A0A] transition-all duration-500 group-hover:scale-[1.05] opacity-90 group-hover:opacity-100 grayscale-[25%] group-hover:grayscale-0" />
      )}

      {item.asset_count > 1 && (
        <div data-testid={`set-badge-${item.id}`} className="absolute top-2.5 right-2.5 z-10 flex items-center gap-1 bg-black/65 backdrop-blur-md text-white px-2 py-0.5 rounded-full border border-white/15 font-mono text-[10px] shadow-lg">
          <Layers size={11} /> {item.asset_count}
        </div>
      )}
      {item.media_type === "video" && !(item.asset_count > 1) && (
        <div className="absolute top-2.5 right-2.5 bg-black/55 backdrop-blur-md text-white p-1.5 rounded-full border border-white/15 shadow-lg">
          <Play size={12} fill="white" />
        </div>
      )}
      {item.is_private && (
        <div data-testid={`draft-badge-${item.id}`} className="absolute top-2.5 left-2.5 z-10 flex items-center gap-1 bg-[#0066FF] text-white px-2 py-0.5 rounded-full font-mono text-[9px] uppercase tracking-wider shadow-[0_2px_10px_rgba(0,102,255,0.5)]">
          <Lock size={9} /> Draft
        </div>
      )}
      {item.category && (
        <div className={`absolute ${item.is_private ? "top-9" : "top-2.5"} left-2.5 opacity-0 group-hover:opacity-100 transition-opacity duration-300 bg-black/60 backdrop-blur-md text-[#00E5FF] border border-[#00E5FF]/30 px-2 py-0.5 rounded-full font-mono text-[9px] uppercase tracking-wider`}>{item.category}</div>
      )}

      <div className="absolute inset-0 bg-gradient-to-t from-black/95 via-black/25 to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-300 flex flex-col justify-end p-3.5">
        <div className="transform translate-y-3 group-hover:translate-y-0 transition-transform duration-300">
          <p className="text-white font-heading uppercase text-base tracking-tight line-clamp-1 leading-tight">{item.title}</p>
          <p className="text-[#A1A1AA] font-mono text-[10px] mb-2">@{item.author_username}</p>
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
