import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import api, { mediaSrc } from "../lib/api";
import { Loader2, Film, Search } from "lucide-react";

const SORTS = [["popular", "Most posts"], ["name", "A–Z"], ["recent", "Newest"]];

export function studioSlug(name) {
  return (name || "").toLowerCase().replace(/[^a-z0-9]/g, "");
}

export function coverSrc(cover) {
  if (!cover) return null;
  if (cover.thumb_url) return mediaSrc(cover.thumb_url);
  return cover.media_type === "image" && cover.url ? mediaSrc(cover.url) : null;
}

export default function Studios() {
  const [sort, setSort] = useState("popular");
  const [q, setQ] = useState("");
  const [data, setData] = useState(null);
  const [error, setError] = useState(false);

  useEffect(() => { document.title = "Studios — KinkVault"; }, []);
  useEffect(() => {
    let live = true;
    setError(false);
    api.get("/studios", { params: { sort, limit: 500 } })
      .then(({ data }) => { if (live) setData(data); })
      .catch(() => { if (live) { setError(true); setData({ studios: [], total: 0 }); } });
    return () => { live = false; };
  }, [sort]);

  const shown = useMemo(() => {
    const list = data?.studios || [];
    const needle = q.trim().toLowerCase();
    if (!needle) return list;
    const slug = studioSlug(needle);
    return list.filter((s) => s.name.toLowerCase().includes(needle) || (slug && s.slug.includes(slug)));
  }, [data, q]);

  return (
    <div className="max-w-[1200px] mx-auto px-4 sm:px-6 pt-16 pb-16" data-testid="studios-page">
      <div className="flex items-center gap-3 mb-1">
        <span className="w-10 h-10 rounded-xl flex items-center justify-center bg-[rgb(0_102_255_/_0.12)] border border-[rgb(106_168_255_/_0.25)]"><Film size={20} className="text-[var(--kv-link)]" /></span>
        <h1 className="font-heading text-4xl sm:text-5xl uppercase tracking-tighter text-white">Studios</h1>
      </div>
      <p className="text-[#A1A1AA] text-sm mb-6">{data ? data.total + " studio" + (data.total === 1 ? "" : "s") + " across public posts" : "Loading studios…"}</p>

      <div className="flex flex-col sm:flex-row gap-2 mb-6">
        <label className="relative flex-1">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#52525B]" aria-hidden="true" />
          <input data-testid="studios-search" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search studios" aria-label="Search studios"
            className="w-full h-11 bg-[#141414]/80 backdrop-blur border border-[#1C1C1F] text-white text-base sm:text-sm pl-9 pr-3 rounded-xl focus:outline-none focus:border-[#0066FF]" />
        </label>
        <div className="flex gap-1.5" role="group" aria-label="Sort studios">
          {SORTS.map(([key, label]) => (
            <button key={key} type="button" onClick={() => setSort(key)} aria-pressed={sort === key} data-testid={"studios-sort-" + key}
              className={"h-11 px-3.5 rounded-xl text-xs font-mono uppercase tracking-wider border transition-colors " + (sort === key ? "bg-[#0066FF] border-[#0066FF] text-white" : "bg-[#141414]/80 border-[#1C1C1F] text-[#A1A1AA] hover:text-white")}>{label}</button>
          ))}
        </div>
      </div>

      {!data ? (
        <div className="flex justify-center py-24" role="status"><Loader2 className="animate-spin text-[#0066FF]" size={30} aria-label="Loading" /></div>
      ) : error ? (
        <div className="border border-dashed border-[#1C1C1F] rounded-2xl py-20 text-center text-[#52525B] font-mono text-xs uppercase tracking-widest">Studios could not load. Pull to refresh.</div>
      ) : shown.length ? (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3" data-testid="studios-grid">
          {shown.map((s) => {
            const src = coverSrc(s.cover);
            return (
              <Link key={s.slug} to={"/studios/" + s.slug} data-testid="studio-card"
                className="group relative block aspect-[4/5] rounded-2xl overflow-hidden border border-white/10 bg-[#0B0B0D] shadow-[0_20px_50px_-25px_rgba(0,0,0,1)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0066FF]">
                {src ? <img src={src} alt="" loading="lazy" decoding="async" className="absolute inset-0 w-full h-full object-cover transition-transform duration-300 group-hover:scale-105" />
                  : <div className="absolute inset-0 flex items-center justify-center"><Film size={36} className="text-[#27272A]" /></div>}
                <div className="absolute inset-0 bg-gradient-to-t from-black via-black/40 to-transparent" />
                <div className="absolute inset-x-0 bottom-0 p-3">
                  <p className="font-heading text-lg sm:text-xl uppercase tracking-tight text-white leading-tight break-words">{s.name}</p>
                  <p className="text-[11px] font-mono uppercase tracking-wider text-[var(--kv-link)] mt-0.5">{s.count} post{s.count === 1 ? "" : "s"}</p>
                </div>
              </Link>
            );
          })}
        </div>
      ) : (
        <div className="border border-dashed border-[#1C1C1F] rounded-2xl py-20 text-center text-[#52525B] font-mono text-xs uppercase tracking-widest">{q ? "No studio matches that search" : "No studios yet"}</div>
      )}
    </div>
  );
}
