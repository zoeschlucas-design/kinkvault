import { Link, useLocation } from "react-router-dom";
import { motion } from "framer-motion";
import { Flame, CircleDot } from "lucide-react";

const ACCENTS = [
  { test: (p) => p.startsWith("/explore"), color: "#F59E0B" },
  { test: (p) => p.startsWith("/upload") || p.startsWith("/import"), color: "#A855F7" },
  { test: (p) => p.startsWith("/u/"), color: "#3B82F6" },
  { test: (p) => p.startsWith("/chat"), color: "#14B8A6" },
  { test: (p) => p.startsWith("/admin"), color: "#e50000" },
];

function accentFor(path) {
  return (ACCENTS.find((a) => a.test(path)) || { color: "#e50000" }).color;
}

export default function HubChrome() {
  const loc = useLocation();
  const accent = accentFor(loc.pathname);

  return (
    <>
      <motion.div
        initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4 }}
        className="fixed top-4 safe-hub-top left-4 z-[100]"
      >
        <Link to="/" data-testid="logo-home-link" className="flex items-center gap-2 group">
          <span className="w-9 h-9 flex items-center justify-center backdrop-blur-2xl bg-[#030303]/70 border border-white/10 group-hover:border-white/30 transition-colors">
            <Flame size={18} style={{ color: accent }} strokeWidth={2.4} />
          </span>
          <span className="font-heading uppercase tracking-widest text-sm text-white hidden sm:inline">
            Kink<span style={{ color: accent }}>Vault</span>
          </span>
        </Link>
      </motion.div>

      <motion.div
        initial={{ opacity: 0, scale: 0.6 }} animate={{ opacity: 1, scale: 1 }} transition={{ delay: 0.15, duration: 0.45, ease: "backOut" }}
        className="fixed top-4 safe-hub-top right-4 z-[100]"
      >
        <Link
          to="/"
          data-testid="floating-home-button"
          aria-label="Return to orbit"
          title="Return to orbit"
          className="w-12 h-12 rounded-full flex items-center justify-center backdrop-blur-2xl bg-[#030303]/70 border transition-transform hover:scale-105 active:scale-95"
          style={{ borderColor: accent, boxShadow: `0 0 16px ${accent}55` }}
        >
          <CircleDot size={20} style={{ color: accent }} strokeWidth={1.8} />
        </Link>
      </motion.div>
    </>
  );
}
