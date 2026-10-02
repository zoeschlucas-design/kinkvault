import { useRef } from "react";
import { Link } from "react-router-dom";
import { mediaSrc } from "../lib/api";
import { ChevronLeft, ChevronRight, Play, Layers, Heart } from "lucide-react";

function PosterTile({ item }) {
  const isVideo = item.media_type === "video";
  return (
    <Link
      to={`/media/${item.id}`}
      data-testid={`rail-item-${item.id}`}
      className="group relative shrink-0 w-[150px] sm:w-[172px] snap-start rounded-xl overflow-hidden bg-[#0A0A0A] ring-1 ring-white/[0.07] hover:ring-[#0066FF]/60 transition-all duration-300 hover:-translate-y-1.5 hover:shadow-[0_18px_44px_-18px_rgba(0,102,255,0.4)]"
    >
      <div className="relative aspect-[2/3] overflow-hidden bg-[#0A0A0A]">
        <img
          src={mediaSrc(item.thumb_url || item.url)}
          alt={item.title || ""}
          loading="lazy"
          className="w-full h-full object-cover transition-transform duration-[800ms] ease-out group-hover:scale-110"
        />
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/85 via-black/10 to-transparent" />
        {item.asset_count > 1 && (
          <span className="absolute top-2 right-2 flex items-center gap-1 bg-black/60 backdrop-blur-md text-white px-2 py-0.5 rounded-full border border-white/15 font-mono text-[10px]">
            <Layers size={10} /> {item.asset_count}
          </span>
        )}
        {isVideo && !(item.asset_count > 1) && (
          <span className="absolute top-2 right-2 grid place-items-center w-7 h-7 bg-black/55 backdrop-blur-md text-white rounded-full border border-white/15 group-hover:bg-[#0066FF] group-hover:border-[#0066FF] transition-colors">
            <Play size={11} fill="currentColor" />
          </span>
        )}
        <div className="absolute inset-x-0 bottom-0 p-3">
          {item.category && (
            <span className="block mb-1 text-[#00E5FF] font-mono text-[8px] uppercase tracking-[0.18em] truncate">{item.category}</span>
          )}
          <p className="text-white font-heading text-sm leading-tight line-clamp-2">{item.title || "Untitled"}</p>
          <div className="flex items-center gap-3 mt-1.5 text-white/70 font-mono text-[9px]">
            <span className="flex items-center gap-1"><Heart size={9} /> {item.likes_count ?? 0}</span>
            <span className="truncate">@{item.author_username}</span>
          </div>
        </div>
      </div>
    </Link>
  );
}

export default function MediaRail({ title, icon: Icon, items = [], accent = "#0066FF", testid = "media-rail", cta }) {
  const scroller = useRef(null);
  if (!items.length) return null;
  const scroll = (dir) => {
    const el = scroller.current;
    if (el) el.scrollBy({ left: dir * (el.clientWidth * 0.82), behavior: "smooth" });
  };
  return (
    <section data-testid={testid} className="group/rail relative">
      <div className="flex items-end justify-between mb-3 px-1">
        <div className="flex items-center gap-2.5">
          {Icon && (
            <span className="w-8 h-8 rounded-lg flex items-center justify-center" style={{ background: `${accent}1a`, border: `1px solid ${accent}33` }}>
              <Icon size={16} style={{ color: accent }} />
            </span>
          )}
          <h2 className="font-heading text-lg sm:text-xl text-white tracking-tight">{title}</h2>
        </div>
        <div className="flex items-center gap-1">
          {cta}
          <button onClick={() => scroll(-1)} data-testid={`${testid}-prev`} aria-label="Scroll left" className="hidden sm:grid place-items-center w-8 h-8 rounded-full bg-white/[0.05] border border-white/10 text-[#9CA3AF] hover:text-white hover:bg-white/10 transition-colors">
            <ChevronLeft size={17} />
          </button>
          <button onClick={() => scroll(1)} data-testid={`${testid}-next`} aria-label="Scroll right" className="hidden sm:grid place-items-center w-8 h-8 rounded-full bg-white/[0.05] border border-white/10 text-[#9CA3AF] hover:text-white hover:bg-white/10 transition-colors">
            <ChevronRight size={17} />
          </button>
        </div>
      </div>
      <div ref={scroller} className="flex gap-3 overflow-x-auto no-scrollbar snap-x snap-mandatory pb-1 -mx-1 px-1">
        {items.map((it) => <PosterTile key={it.id} item={it} />)}
      </div>
    </section>
  );
}
