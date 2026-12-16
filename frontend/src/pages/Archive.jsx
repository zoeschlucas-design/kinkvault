import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { LayoutGrid, List, Search, ArrowDownUp, Loader2, BarChart3, X, SlidersHorizontal, ChevronDown } from "lucide-react";
import api, { mediaSrc } from "../lib/api";
import { ArchiveTile, ArchiveRow, Timeline, MonthNav, MONTHS } from "../components/ArchiveParts";
import { Pill, PillRow } from "../components/kv-ui";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

const PAGE = 60;
const monthKey = (iso) => iso?.slice(0, 7);

export default function Archive() {
  const [sp, setSp] = useSearchParams();
  const user = sp.get("user") || "";
  const y = Number(sp.get("y")) || null;
  const m = Number(sp.get("m")) || null;
  const sort = sp.get("sort") === "asc" ? "asc" : "desc";
  const q = sp.get("q") || "";
  const [view, setView] = useState(() => localStorage.getItem("kv-archive-view") || "grid");
  const [showTl, setShowTl] = useState(() => localStorage.getItem("kv-archive-tl") !== "0");
  const [months, setMonths] = useState([]);
  const [items, setItems] = useState([]);
  const [more, setMore] = useState(true);
  const [loading, setLoading] = useState(false);
  const [search, setSearch] = useState(q);
  const [showScope, setShowScope] = useState(false);
  const { user: me } = useAuth();
  const sentinel = useRef(null);
  const req = useRef(0);

  const patch = (o) => {
    const n = new URLSearchParams(sp);
    Object.entries(o).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k)));
    setSp(n, { replace: true });
  };
  const pick = (yy, mm) => { patch({ y: yy, m: mm }); window.scrollTo({ top: 0, behavior: "smooth" }); };

  useEffect(() => { localStorage.setItem("kv-archive-view", view); }, [view]);
  useEffect(() => { localStorage.setItem("kv-archive-tl", showTl ? "1" : "0"); }, [showTl]);
  useEffect(() => { api.get("/archive/months", { params: { user: user || undefined } }).then((r) => setMonths(r.data)).catch(() => setMonths([])); }, [user]);
  useEffect(() => { const t = setTimeout(() => search !== q && patch({ q: search.trim() }), 400); return () => clearTimeout(t); }, [search]); // eslint-disable-line

  const load = useCallback(async (reset) => {
    const id = ++req.current;
    setLoading(true);
    try {
      const { data } = await api.get("/archive/items", { params: { user: user || undefined, year: y || undefined, month: m || undefined, q: q || undefined, sort, skip: reset ? 0 : items.length, limit: PAGE } });
      if (id !== req.current) return;
      setItems((prev) => (reset ? data : [...prev, ...data.filter((d) => !prev.some((p) => p.id === d.id))]));
      setMore(data.length === PAGE);
    } catch { if (id === req.current) setMore(false); }
    if (id === req.current) setLoading(false);
  }, [user, y, m, q, sort, items.length]);

  useEffect(() => { setItems([]); setMore(true); load(true); }, [user, y, m, q, sort]); // eslint-disable-line

  useEffect(() => {
    const el = sentinel.current;
    if (!el) return;
    const io = new IntersectionObserver((e) => { if (e[0].isIntersecting && more && !loading) load(false); }, { rootMargin: "400px" });
    io.observe(el);
    return () => io.disconnect();
  }, [more, loading, load]);

  const groups = [];
  items.forEach((it) => {
    const k = monthKey(it.created_at);
    if (!groups.length || groups[groups.length - 1].k !== k) groups.push({ k, list: [] });
    groups[groups.length - 1].list.push(it);
  });
  const periodLabel = y ? `${m ? MONTHS[m - 1] + " " : ""}${y}` : "All Time";
  const periodCount = y ? months.filter((x) => x.year === y && (!m || x.month === m)).reduce((a, x) => a + x.count, 0) : months.reduce((a, x) => a + x.count, 0);
  const heroItem = items.find((it) => it.thumb_url || (it.media_type === "image" && it.url));
  const heroSrc = heroItem ? mediaSrc(heroItem.thumb_url || heroItem.url) : null;

  return (
    <div data-testid="archive-page" className="mx-archive max-w-7xl mx-auto sm:px-6">
      <header className="mx-hero mx-archive-hero">
        {heroSrc && <img src={heroSrc} alt="" aria-hidden="true" className="mx-hero-img" decoding="async" fetchPriority="high" />}
        <div className="mx-hero-fade" aria-hidden="true" />
        <div className="mx-hero-copy aurora-archive-heading">
          <nav aria-label="Breadcrumb" className="mx-crumbs">
            <Link to={user ? `/u/${user}` : "/"}>{user ? `@${user}` : "KinkVault"}</Link><span aria-hidden="true">›</span><span>Archive</span>
          </nav>
          <h1 className="mx-title">{periodLabel}</h1>
          <p className="mx-sub" data-testid="archive-period-count">{periodCount.toLocaleString()} items</p>
        </div>
      </header>
      <div className="mx-archive-toolbar aurora-archive-toolbar">
        <label className="mx-search">
          <Search size={15} aria-hidden="true" />
          <input data-testid="archive-search" type="search" aria-label={`Search ${periodLabel.toLowerCase()}`} value={search} onChange={(e) => setSearch(e.target.value)} placeholder={`Search ${periodLabel.toLowerCase()}…`} />
          {search && <button type="button" data-testid="archive-search-clear" aria-label="Clear search" onClick={() => setSearch("")}><X size={14} /></button>}
        </label>
        <button type="button" data-testid="archive-sort-toggle" onClick={() => patch({ sort: sort === "asc" ? "" : "asc" })} className="mx-sort">
          <ArrowDownUp size={13} aria-hidden="true" /> <span>{sort === "asc" ? "Oldest First" : "Newest First"}</span> <ChevronDown size={13} aria-hidden="true" />
        </button>
        <button type="button" data-testid="archive-timeline-toggle" onClick={() => setShowTl((v) => !v)} className={"mx-sq" + (showTl ? " is-active" : "")} aria-label="Show archive growth" aria-pressed={showTl}><BarChart3 size={16} /></button>
        <button type="button" data-testid="archive-view-grid" onClick={() => setView(view === "grid" ? "list" : "grid")} className="mx-sq" aria-label={view === "grid" ? "Switch to list view" : "Switch to grid view"}>{view === "grid" ? <LayoutGrid size={16} /> : <List size={16} />}</button>
      </div>

      <div className="mx-chip-row">
        <button type="button" className={"mx-sq mx-sq-sm" + (showScope || user ? " is-active" : "")} aria-label="Archive scope" aria-expanded={showScope} onClick={() => setShowScope((v) => !v)} data-testid="archive-scope-toggle"><SlidersHorizontal size={14} /></button>
        <PillRow label="Archive months" className="mx-chips" data-testid="archive-month-chips">
          <Pill active={!y} onClick={() => pick(null, null)}>All</Pill>
          {months.map((x) => (
            <Pill key={`${x.year}-${x.month}`} active={y === x.year && m === x.month} onClick={() => pick(x.year, x.month)}>
              {MONTHS[x.month - 1].slice(0, 3)} {x.year} · {x.count.toLocaleString()}
            </Pill>
          ))}
        </PillRow>
      </div>
      {showScope && (
        <div className="mx-scope" role="group" aria-label="Archive scope">
          <button type="button" aria-pressed={!user} className={"nv-pill" + (!user ? " is-active" : "")} onClick={() => patch({ user: "" })} data-testid="archive-all-users">Entire site</button>
          {me?.username && <button type="button" aria-pressed={user === me.username} className={"nv-pill" + (user === me.username ? " is-active" : "")} onClick={() => patch({ user: me.username })} data-testid="archive-my-uploads">My uploads</button>}
        </div>
      )}

      <div className="flex gap-8">
        <aside className="hidden lg:block w-56 shrink-0"><div className="sticky top-32 max-h-[calc(100vh-9rem)] overflow-y-auto pr-1"><MonthNav months={months} sel={{ y, m }} onPick={pick} /></div></aside>
        <div className="flex-1 min-w-0">
          {showTl && <Timeline months={months} sel={{ y, m }} onPick={pick} selectedCount={periodCount} />}
          {groups.map((g, gi) => (
            <section key={g.k} className="mx-month" data-testid={`archive-group-${g.k}`}>
              <div className="mx-month-head">
                <h2 className="nv-month-title">
                  {MONTHS[Number(g.k.slice(5, 7)) - 1]} {g.k.slice(0, 4)}
                  <span>{(months.find((x) => `${x.year}-${String(x.month).padStart(2, "0")}` === g.k)?.count ?? 0).toLocaleString()} items</span>
                </h2>
                {gi === 0 && (
                  <div className="mx-seg" role="group" aria-label="Layout">
                    <button type="button" aria-pressed={view === "grid"} aria-label="Grid view" onClick={() => setView("grid")} data-testid="archive-seg-grid"><LayoutGrid size={15} /></button>
                    <button type="button" aria-pressed={view === "list"} aria-label="List view" onClick={() => setView("list")} data-testid="archive-view-list"><List size={15} /></button>
                  </div>
                )}
              </div>
              {view === "grid" ? (
                <div className="aurora-archive-grid">{g.list.map((it) => <ArchiveTile key={it.id} m={it} />)}</div>
              ) : (
                <div className="space-y-2">{g.list.map((it) => <ArchiveRow key={it.id} m={it} />)}</div>
              )}
            </section>
          ))}
          {!loading && !items.length && <p data-testid="archive-empty" className="text-center text-[#71717A] py-20">Nothing archived for this period{q ? ` matching “${q}”` : ""}.</p>}
          <div ref={sentinel} className="flex justify-center py-8">{loading && <Loader2 data-testid="archive-loading" className="animate-spin text-[rgb(var(--kv-glow))]" />}</div>
        </div>
      </div>
    </div>
  );
}
