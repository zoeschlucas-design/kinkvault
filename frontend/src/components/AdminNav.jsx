import { useState } from "react";
import { Search, ChevronDown } from "lucide-react";

export function AdminNav({ groups, value, onChange }) {
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState(false);
  const current = groups.flatMap(g => g.tabs).find(t => t.id === value);
  const visible = groups.map(g => ({...g, tabs: g.tabs.filter(t => (g.label+" "+t.label).toLowerCase().includes(query.trim().toLowerCase()))})).filter(g => g.tabs.length);
  return (
    <nav data-testid="admin-nav" aria-label="Administration sections" className="md:w-60 md:shrink-0 md:sticky md:top-20 md:self-start rounded-2xl border border-white/10 bg-[#101827] p-3">
      <button type="button" aria-expanded={expanded} onClick={() => setExpanded(v => !v)} className="md:hidden flex items-center justify-between w-full px-2 py-2 text-sm text-white">
        <span>{current?.label || "Administration"}</span><ChevronDown size={18} className={expanded ? "rotate-180" : ""}/>
      </button>
      <div className={expanded ? "block" : "hidden md:block"}>
        <p className="px-2 py-2 text-xs font-semibold text-[#94A3B8]">WORKSPACE</p>
        <label className="flex items-center gap-2 px-3 py-2 mb-4 rounded-lg bg-black/20 border border-white/10 text-[#94A3B8]">
          <Search size={15}/><input aria-label="Find admin tools" value={query} onChange={e => setQuery(e.target.value)} placeholder="Find a tool…" className="w-full min-w-0 bg-transparent text-sm text-white outline-none"/>
        </label>
        <div className="space-y-4 max-h-[65vh] overflow-y-auto">
          {visible.map(g => <div key={g.label} className="space-y-1">
            <p className="px-3 mb-1 text-[11px] font-semibold uppercase tracking-wider text-[#94A3B8]">{g.label}</p>
            {g.tabs.map(t => {
              const active = t.id === value;
              return <button key={t.id} type="button" data-testid={`admin-tab-item-${t.id}`} aria-current={active ? "page" : undefined} onClick={() => {onChange(t.id);setExpanded(false);setQuery("");}} className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-left text-sm font-medium transition-colors ${active ? "bg-[#0066FF]/20 text-[#9CC6FF] ring-1 ring-[#0066FF]/40" : "text-[#CBD5E1] hover:bg-white/5 hover:text-white"}`}>
                <t.icon size={17} className="shrink-0"/><span>{t.label}</span>
              </button>;
            })}
          </div>)}
          {!visible.length && <p className="px-3 py-2 text-sm text-[#94A3B8]">No matching tools.</p>}
        </div>
      </div>
    </nav>
  );
}
