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

  const heroSrc = coverSrc((data?.studios || []).find((x) => coverSrc(x.cover))?.cover);

  return (
    <div className="mx-studios max-w-[1200px] mx-auto px-4 sm:px-6 pt-4 sm:pt-8 pb-16" data-testid="studios-page">
      <header className="mx-hero mx-studios-hero">
        {heroSrc && <img src={heroSrc} alt="" aria-hidden="true" className="mx-hero-img" decoding="async" fetchPriority="high" />}
        <div className="mx-hero-fade" aria-hidden="true" />
        <div className="mx-hero-copy">
          <h1 className="mx-title">Studios</h1>
          <p className="mx-sub">{data ? data.total.toLocaleString() + " studio" + (data.total === 1 ? "" : "s") + " across public posts." : "Loading studios…"}</p>
        </div>
      </header>

      <label className="mx-search mx-studio-search">
        <Search size={18} aria-hidden="true" />
        <input data-testid="studios-search" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search studios" aria-label="Search studios" />
      </label>
      <div className="mx-studio-sorts grid grid-cols-3 gap-2 mb-5" role="group" aria-label="Sort studios">
        {SORTS.map(([key, label]) => (
          <button key={key} type="button" onClick={() => setSort(key)} aria-pressed={sort === key} data-testid={"studios-sort-" + key}
            className={"nv-pill justify-center" + (sort === key ? " is-active" : "")}>{label}</button>
        ))}
      </div>

      {!data ? (
        <div className="flex justify-center py-24" role="status"><Loader2 className="animate-spin text-[var(--nv-accent)]" size={30} aria-label="Loading" /></div>
      ) : error ? (
        <div className="nv-card py-20 text-center text-[var(--nv-muted)] text-sm">Studios could not load. Pull to refresh.</div>
      ) : shown.length ? (
        <div className="mx-studio-grid grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3" data-testid="studios-grid">
          {shown.map((s) => {
            const src = coverSrc(s.cover);
            return (
              <Link key={s.slug} to={"/studios/" + s.slug} data-testid="studio-card" className="nv-studio-card group">
                <div className="nv-studio-art">
                  {src ? <img src={src} alt="" loading="lazy" decoding="async" />
                    : <div className="w-full h-full flex items-center justify-center"><Film size={34} className="text-[var(--nv-border-hi)]" /></div>}
                </div>
                <div className="nv-studio-body">
                  <p className="nv-studio-name">{s.name}</p>
                  <p className="nv-studio-count">{s.count.toLocaleString()} post{s.count === 1 ? "" : "s"}</p>
                </div>
              </Link>
            );
          })}
        </div>
      ) : (
        <div className="nv-card py-20 text-center text-[var(--nv-muted)] text-sm">{q ? "No studio matches that search" : "No studios yet"}</div>
      )}
    </div>
  );
}
