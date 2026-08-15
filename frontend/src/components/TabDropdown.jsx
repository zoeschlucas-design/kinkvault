import { useState, useRef, useEffect } from "react";
import { ChevronDown } from "lucide-react";

/**
 * Compact dropdown tab selector — replaces horizontally-scrolling tab bars so
 * the current section fits on one line on any screen. Keyboard + click-outside
 * aware. Matches the dark "Cyber Vault" theme.
 */
export default function TabDropdown({ tabs, value, onChange, testid = "tabs", accent = "#0066FF" }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const current = tabs.find((t) => t.id === value) || tabs[0];
  const CurIcon = current?.icon;

  useEffect(() => {
    const onDoc = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  return (
    <div className="relative inline-block" ref={ref} data-testid={`${testid}-dropdown`}>
      <button
        type="button"
        data-testid={`${testid}-trigger`}
        onClick={() => setOpen((o) => !o)}
        className="flex items-center justify-between gap-3 min-w-[220px] bg-[#0A0A0A] border border-[#1C1C1F] hover:border-[#3f3f46] rounded-xl px-4 py-2.5 transition-colors"
        style={open ? { borderColor: accent } : undefined}
      >
        <span className="flex items-center gap-2 font-heading uppercase tracking-widest text-sm text-white">
          {CurIcon && <CurIcon size={15} style={{ color: accent }} />} {current?.label}
        </span>
        <ChevronDown size={16} className={`text-[#52525B] transition-transform ${open ? "rotate-180" : ""}`} />
      </button>

      {open && (
        <div
          data-testid={`${testid}-menu`}
          className="absolute left-0 top-full mt-2 z-50 w-full min-w-[220px] bg-[#0A0A0A] border border-[#1C1C1F] rounded-xl shadow-[0_20px_50px_rgba(0,0,0,0.7)] overflow-hidden py-1 animate-in fade-in slide-in-from-top-1 duration-150"
        >
          {tabs.map((t) => {
            const Icon = t.icon;
            const active = t.id === value;
            return (
              <button
                key={t.id}
                type="button"
                data-testid={`${testid}-item-${t.id}`}
                onClick={() => { onChange(t.id); setOpen(false); }}
                className={`w-full flex items-center gap-2.5 px-4 py-2.5 text-left font-heading uppercase tracking-widest text-xs transition-colors ${
                  active ? "text-white bg-[#141414]" : "text-[#A1A1AA] hover:text-white hover:bg-[#141414]"
                }`}
              >
                {Icon && <Icon size={14} style={{ color: active ? accent : "#52525B" }} />} {t.label}
                {active && <span className="ml-auto w-1.5 h-1.5 rounded-full" style={{ background: accent, boxShadow: `0 0 8px ${accent}` }} />}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
