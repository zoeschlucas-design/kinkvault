import { useState, useRef } from "react";
import { mediaSrc } from "../lib/api";
import { ChevronLeft, ChevronRight, Layers, Star } from "lucide-react";

// Swipeable multi-asset viewer used for photo/video "sets".
// compact=true -> feed card (dots, no thumb strip); compact=false -> detail (thumb strip).
export default function MediaCarousel({
  assets,
  compact = false,
  heightClass = "max-h-[82vh]",
  onImageClick,
  coverIndex = 0,
  onSetCover = null,
  testid = "carousel",
}) {
  const [i, setI] = useState(0);
  const startX = useRef(null);
  if (!assets?.length) return null;
  const n = assets.length;
  const cur = assets[i];
  const go = (d, e) => { if (e) { e.preventDefault(); e.stopPropagation(); } setI((p) => (p + d + n) % n); };

  return (
    <div data-testid={testid} className="relative w-full select-none">
      <div
        className="relative flex items-center justify-center bg-black overflow-hidden"
        onTouchStart={(e) => { startX.current = e.touches[0].clientX; }}
        onTouchEnd={(e) => {
          if (startX.current == null) return;
          const dx = e.changedTouches[0].clientX - startX.current;
          if (Math.abs(dx) > 40) go(dx < 0 ? 1 : -1);
          startX.current = null;
        }}
      >
        <div className={onImageClick ? "w-full cursor-pointer" : "w-full"} onClick={onImageClick}>
          {cur.media_type === "video" ? (
            <video
              key={i}
              src={mediaSrc(cur.url)}
              poster={cur.thumb_url ? mediaSrc(cur.thumb_url) : undefined}
              controls
              playsInline
              className={`w-full ${heightClass} object-contain bg-black`}
              onClick={(e) => e.stopPropagation()}
            />
          ) : (
            <img key={i} src={mediaSrc(cur.url)} alt={`${i + 1} of ${n}`} className={`w-full ${heightClass} object-contain bg-black`} />
          )}
        </div>

        <span className="absolute top-3 right-3 z-10 bg-black/70 text-white px-2.5 py-1 rounded-full font-mono text-[11px] flex items-center gap-1 pointer-events-none">
          <Layers size={11} /> {i + 1}/{n}
        </span>

        {onSetCover && (
          <button
            type="button"
            onClick={(e) => { e.preventDefault(); e.stopPropagation(); if (i !== coverIndex) onSetCover(i); }}
            disabled={i === coverIndex}
            data-testid={`${testid}-set-cover`}
            className={`absolute top-3 left-3 z-10 px-2.5 py-1 rounded-full font-mono text-[11px] flex items-center gap-1.5 transition-colors ${
              i === coverIndex
                ? "bg-[#00E5FF] text-black cursor-default"
                : "bg-black/70 text-white hover:bg-black/90 cursor-pointer"
            }`}
          >
            <Star size={11} fill={i === coverIndex ? "black" : "none"} />
            {i === coverIndex ? "Cover" : "Set as cover"}
          </button>
        )}

        {n > 1 && (
          <>
            <button type="button" onClick={(e) => go(-1, e)} data-testid={`${testid}-prev`} aria-label="Previous" className="absolute left-2 top-1/2 -translate-y-1/2 z-10 w-9 h-9 rounded-full bg-black/60 hover:bg-black/90 flex items-center justify-center text-white transition-colors">
              <ChevronLeft size={20} />
            </button>
            <button type="button" onClick={(e) => go(1, e)} data-testid={`${testid}-next`} aria-label="Next" className="absolute right-2 top-1/2 -translate-y-1/2 z-10 w-9 h-9 rounded-full bg-black/60 hover:bg-black/90 flex items-center justify-center text-white transition-colors">
              <ChevronRight size={20} />
            </button>
          </>
        )}

        {compact && n > 1 && (
          <div className="absolute bottom-3 left-0 right-0 z-10 flex justify-center gap-1.5 pointer-events-none">
            {assets.map((_, idx) => (
              <span key={idx} className={`h-1.5 rounded-full transition-all ${idx === i ? "w-5 bg-[#00E5FF]" : "w-1.5 bg-white/50"}`} />
            ))}
          </div>
        )}
      </div>

      {!compact && n > 1 && (
        <div className="flex gap-2 mt-2 overflow-x-auto py-1" data-testid={`${testid}-strip`}>
          {assets.map((a, idx) => (
            <button key={idx} type="button" onClick={() => setI(idx)} data-testid={`${testid}-thumb-${idx}`} className={`relative shrink-0 w-16 h-16 rounded-lg overflow-hidden border-2 transition-all ${idx === i ? "border-[#00E5FF]" : "border-transparent opacity-55 hover:opacity-100"}`}>
              <img src={mediaSrc(a.thumb_url || a.url)} alt="" className="w-full h-full object-cover" />
              {idx === coverIndex && (
                <span className="absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-[#00E5FF] flex items-center justify-center" title="Album cover">
                  <Star size={9} className="text-black" fill="black" />
                </span>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
