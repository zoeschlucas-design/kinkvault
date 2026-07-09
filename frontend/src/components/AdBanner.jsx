import { useEffect, useRef } from "react";

// Loads the JuicyAds library once, then renders a fixed-size ad zone.
// Usage: <AdBanner zone="1121861" width={300} height={100} />
let scriptRequested = false;
function ensureJuicyScript() {
  if (scriptRequested || document.querySelector('script[src*="poweredby.jads.co"]')) {
    scriptRequested = true;
    return;
  }
  const s = document.createElement("script");
  s.type = "text/javascript";
  s.async = true;
  s.setAttribute("data-cfasync", "false");
  s.src = "https://poweredby.jads.co/js/jads.js";
  document.body.appendChild(s);
  scriptRequested = true;
}

export default function AdBanner({ zone = "1121861", width = 300, height = 100, className = "" }) {
  const pushed = useRef(false);

  useEffect(() => {
    ensureJuicyScript();
    const t = setTimeout(() => {
      if (pushed.current) return;
      try {
        (window.adsbyjuicy = window.adsbyjuicy || []).push({ adzone: Number(zone) });
        pushed.current = true;
      } catch (e) {
        /* jads not ready yet — will fill on next load */
      }
    }, 400);
    return () => clearTimeout(t);
  }, [zone]);

  return (
    <div data-testid="ad-banner" className={`flex flex-col items-center justify-center py-2 ${className}`}>
      <span className="font-mono text-[8px] uppercase tracking-[0.25em] text-[#3a3a3a] mb-1.5">Advertisement</span>
      <ins
        id={String(zone)}
        data-width={String(width)}
        data-height={String(height)}
        style={{ display: "inline-block", width, height, background: "#0a0a0a", border: "1px solid #1a1a1a" }}
      />
    </div>
  );
}
