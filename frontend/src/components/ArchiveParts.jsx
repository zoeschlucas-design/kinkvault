import { Link } from "react-router-dom";
import { Play, Layers, Lock, BarChart3, TrendingUp, CalendarDays } from "lucide-react";
import { GlassCard } from "./kv-ui";
import { mediaSrc } from "../lib/api";
import { SaveButton } from "./SaveButton";

export const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

const thumbOf = (m) => mediaSrc(m.thumb_url || (m.media_type === "image" ? m.url : null));

export const ArchiveTile = ({ m }) => (
  <Link to={`/media/${m.id}`} data-testid={`archive-tile-${m.id}`}
    className="nv-tile group">
    {thumbOf(m) ? <img src={thumbOf(m)} alt={m.title || ""} loading="lazy" decoding="async" className="w-full h-full object-cover transition-transform duration-500 group-hover:scale-105" />
      : <span className="mx-poster"><span className="mx-poster-ring"><Play size={18} fill="currentColor" aria-hidden="true" /></span><span className="mx-poster-title">{m.title || "Video"}</span></span>}
    <div className="absolute inset-0 bg-gradient-to-t from-black/80 via-transparent opacity-0 group-hover:opacity-100 transition-opacity" />
    <SaveButton item={m} />
    <span className="absolute bottom-1.5 left-2 right-2 text-[11px] text-white truncate opacity-0 group-hover:opacity-100 transition-opacity">{m.title}</span>
    <span className="nv-tile-badges">
      {m.media_type === "video" && <span title="Video"><Play size={11} fill="white" aria-hidden="true" /><span className="sr-only">Video</span></span>}
      {m.is_set && <span title="Set"><Layers size={11} aria-hidden="true" /><span className="sr-only">Set</span></span>}
      {m.is_private && <span title="Draft"><Lock size={11} className="text-[#F1A817]" aria-hidden="true" /><span className="sr-only">Draft</span></span>}
    </span>
  </Link>
);

export const ArchiveRow = ({ m }) => (
  <Link to={`/media/${m.id}`} data-testid={`archive-row-${m.id}`}
    className="nv-card flex gap-4 items-center p-3 hover:border-[var(--nv-border-hi)] transition-colors">
    <div className="w-20 h-20 sm:w-24 sm:h-24 shrink-0 rounded-lg overflow-hidden bg-[#111]">
      {thumbOf(m) ? <img src={thumbOf(m)} alt="" loading="lazy" decoding="async" className="w-full h-full object-cover" />
        : <div className="w-full h-full flex items-center justify-center text-[#52525B]"><Play size={20} /></div>}
    </div>
    <div className="min-w-0 flex-1">
      <p className="text-white font-semibold text-sm truncate">{m.title || "Untitled"}</p>
      {m.description && <p className="text-[#A1A1AA] text-xs mt-1 line-clamp-2">{m.description}</p>}
      <p className="font-mono text-[10px] text-[#71717A] mt-2 flex flex-wrap gap-x-3 gap-y-1 uppercase tracking-wider">
        <span>{new Date(m.created_at).toLocaleDateString([], { year: "numeric", month: "short", day: "numeric" })}</span>
        <span>@{m.author_username}</span>
        <span>{m.media_type}{m.is_set ? ` · ${m.asset_count} items` : ""}</span>
        <span>{m.likes_count || 0} likes</span>
        {m.tags?.slice(0, 3).map((t) => <span key={t} className="text-[var(--kv-link)]">#{t}</span>)}
      </p>
    </div>
    <SaveButton item={m} variant="inline" />
  </Link>
);

export const Timeline = ({ months, sel, onPick, selectedCount }) => {
  const all = [...months].reverse();
  const chron = all.slice(-7);
  const max = Math.max(1, ...chron.map((x) => x.count));
  if (!chron.length) return null;
  const total = months.reduce((a, x) => a + x.count, 0);
  // Real growth: items added in the latest six archive months relative to everything before them.
  const recent = all.slice(-6).reduce((a, x) => a + x.count, 0);
  const before = total - recent;
  const growth = before > 0 ? Math.round((recent / before) * 100) : null;
  return (
    <GlassCard data-testid="archive-timeline" className="nv-archive-chart">
      <div className="min-w-0">
        <p className="nv-archive-chart-title"><BarChart3 size={18} aria-hidden="true" /> Archive Growth</p>
        <div className="nv-archive-bars">
          {chron.map((x) => {
            const on = sel.y === x.year && sel.m === x.month;
            return (
              <button type="button" key={`${x.year}-${x.month}`} data-testid={`timeline-bar-${x.year}-${x.month}`} onClick={() => onPick(x.year, x.month)}
                title={`${MONTHS[x.month - 1]} ${x.year}: ${x.count}`} aria-label={`${MONTHS[x.month - 1]} ${x.year}, ${x.count} items`} aria-pressed={on}
                style={{ height: `${Math.max(6, (x.count / max) * 100)}%` }} />
            );
          })}
        </div>
        <div className="nv-archive-axis">
          <span>{MONTHS[chron[0].month - 1].slice(0, 3)} {chron[0].year}</span>
          <span>{MONTHS[chron[chron.length - 1].month - 1].slice(0, 3)} {chron[chron.length - 1].year}</span>
        </div>
      </div>
      <div className="nv-archive-side" aria-label="Archive statistics">
        <div><span className="mx-stat-ic"><Play size={13} aria-hidden="true" /></span><p><strong>{total.toLocaleString()}</strong><small>Items</small></p></div>
        <div><span className="mx-stat-ic"><CalendarDays size={13} aria-hidden="true" /></span><p><strong>{months.length}</strong><small>Months</small></p></div>
        {growth !== null
          ? <div><span className="mx-stat-ic mx-stat-ic-plain"><TrendingUp size={16} aria-hidden="true" /></span><p><strong>+{growth.toLocaleString()}%</strong><small>6-mo growth</small></p></div>
          : typeof selectedCount === "number" && <div><span className="mx-stat-ic"><Layers size={13} aria-hidden="true" /></span><p><strong>{selectedCount.toLocaleString()}</strong><small>Selected</small></p></div>}
      </div>
    </GlassCard>
  );
};

export const MonthNav = ({ months, sel, onPick }) => {
  const years = [...new Set(months.map((x) => x.year))];
  const total = months.reduce((a, x) => a + x.count, 0);
  const item = (on) => `w-full flex justify-between items-center px-3 py-1.5 rounded-lg text-sm transition-colors ${on ? "bg-[rgb(var(--kv-glow)/0.15)] text-white" : "text-[#A1A1AA] hover:text-white hover:bg-white/[0.04]"}`;
  return (
    <nav data-testid="archive-month-nav" className="space-y-3">
      <button data-testid="archive-all" onClick={() => onPick(null, null)} className={item(!sel.y)}><span>All time</span><span className="font-mono text-[11px]">{total}</span></button>
      {years.map((y) => (
        <div key={y}>
          <button data-testid={`archive-year-${y}`} onClick={() => onPick(y, null)} className={`${item(sel.y === y && !sel.m)} font-heading`}>
            <span>{y}</span><span className="font-mono text-[11px]">{months.filter((x) => x.year === y).reduce((a, x) => a + x.count, 0)}</span>
          </button>
          <div className="ml-3 border-l border-white/[0.06] pl-1 mt-1 space-y-0.5">
            {months.filter((x) => x.year === y).map((x) => (
              <button key={x.month} data-testid={`archive-month-${y}-${x.month}`} onClick={() => onPick(y, x.month)} className={item(sel.y === y && sel.m === x.month)}>
                <span>{MONTHS[x.month - 1]}</span><span className="font-mono text-[11px]">{x.count}</span>
              </button>
            ))}
          </div>
        </div>
      ))}
    </nav>
  );
};
