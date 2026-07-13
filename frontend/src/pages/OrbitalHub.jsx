import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { motion, AnimatePresence } from "framer-motion";
import { Upload, User as UserIcon, MessageCircle, Compass, Flame, Files, Link2, HardDrive, UserCircle, Shield, Sparkles, LayoutGrid, Search, Users } from "lucide-react";
import { useAuth } from "../context/AuthContext";

const rad = (d) => (d * Math.PI) / 180;
const R_PLANET = 40;   // % of container, distance of planets from center
const R_MOON = 19;     // % offset of moons from their planet
const MOON_SPREAD = 34; // degrees between moons

// angle: -90 top, 0 right, 90 bottom, 180 left (cardinal = equal 90° spacing)
const PLANETS = [
  {
    key: "explore", label: "Explore", icon: Compass, color: "#F59E0B", glow: "rgba(245,158,11,0.6)", angle: -90, auth: false,
    moons: [
      { label: "For You", icon: Sparkles, to: "/explore" },
      { label: "Browse", icon: LayoutGrid, to: "/explore?view=grid" },
      { label: "Search", icon: Search, to: "/explore?focus=search" },
      { label: "Following", icon: Users, to: "/explore?feed=following", auth: true },
    ],
  },
  {
    key: "profile", label: "Profile", icon: UserIcon, color: "#3B82F6", glow: "rgba(59,130,246,0.6)", angle: 0, auth: true,
    moons: [
      { label: "Your Profile", icon: UserCircle, to: "profile" },
      { label: "Admin", icon: Shield, to: "/admin", staff: true },
    ],
  },
  {
    key: "messaging", label: "Messaging", icon: MessageCircle, color: "#14B8A6", glow: "rgba(20,184,166,0.6)", angle: 90, auth: true,
    to: "/chat",
  },
  {
    key: "upload", label: "Upload", icon: Upload, color: "#A855F7", glow: "rgba(168,85,247,0.6)", angle: 180, auth: true,
    moons: [
      { label: "Files", icon: Files, to: "/upload" },
      { label: "URL", icon: Link2, to: "/import?mode=url" },
      { label: "Google Drive", icon: HardDrive, to: "/import?mode=drive" },
    ],
  },
];

const planetPos = (angle) => ({ left: 50 + R_PLANET * Math.cos(rad(angle)), top: 50 + R_PLANET * Math.sin(rad(angle)) });

export default function OrbitalHub() {
  const nav = useNavigate();
  const { user } = useAuth();
  const [active, setActive] = useState(null); // planet key with open moons
  const [opening, setOpening] = useState(null); // {color, left, top}

  const isStaff = user && (user.role === "admin" || user.role === "moderator");

  const enter = (to, color, left, top, needsAuth) => {
    if (opening) return;
    let dest = to;
    if (to === "profile") dest = user ? `/u/${user.username}` : "/login";
    else if (needsAuth && !user) dest = "/login";
    setOpening({ color, left, top });
    setTimeout(() => nav(dest), 600);
  };

  const tapPlanet = (p) => {
    const pos = planetPos(p.angle);
    if (p.moons) { setActive((k) => (k === p.key ? null : p.key)); return; }
    enter(p.to, p.color, pos.left, pos.top, p.auth);
  };

  const visibleMoons = (p) => (p.moons || []).filter((m) => !(m.staff && !isStaff));

  return (
    <div data-testid="orbital-hub" onClick={() => setActive(null)} className="fixed inset-0 z-0 bg-black overflow-hidden flex items-center justify-center select-none">
      <div className="pointer-events-none absolute inset-0 opacity-60" style={{ background: "radial-gradient(circle at 50% 50%, rgba(20,20,20,0.9), #000 70%)" }} />

      <motion.div
        className="relative"
        style={{ width: "min(88vw, 560px)", height: "min(88vw, 560px)" }}
        initial={{ opacity: 0, scale: 0.6 }}
        animate={{ opacity: opening ? 0 : 1, scale: opening ? 0.92 : 1 }}
        transition={{ duration: 0.6, ease: [0.22, 1, 0.36, 1] }}
      >
        {/* outer orbit */}
        <motion.div className="absolute inset-0 rounded-full border border-white/15" initial={{ scale: 0.5, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ duration: 0.8, ease: "easeOut" }} />
        {/* rotating dashed ring */}
        <motion.div className="absolute rounded-full border border-dashed border-white/10" style={{ inset: "22%" }} initial={{ scale: 0.5, opacity: 0 }} animate={{ scale: 1, opacity: 1, rotate: 360 }} transition={{ scale: { duration: 0.8 }, opacity: { duration: 0.8 }, rotate: { duration: 100, ease: "linear", repeat: Infinity } }} />

        {/* orbit dots at each planet anchor */}
        {PLANETS.map((p) => {
          const pos = planetPos(p.angle);
          return <span key={`dot-${p.key}`} className="absolute w-2 h-2 rounded-full -translate-x-1/2 -translate-y-1/2 z-10" style={{ left: `${pos.left}%`, top: `${pos.top}%`, background: p.color, boxShadow: `0 0 10px ${p.glow}` }} />;
        })}

        {/* center brand core (non-interactive) */}
        <motion.div
          className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full flex flex-col items-center justify-center pointer-events-none z-10"
          style={{ width: "clamp(74px,18vw,104px)", height: "clamp(74px,18vw,104px)", background: "radial-gradient(circle, #1a1a1a, #050505)", border: "1px solid rgba(255,255,255,0.12)" }}
          initial={{ scale: 0, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ delay: 0.3, duration: 0.5, ease: "backOut" }}
        >
          <Flame className="text-[#e50000]" style={{ width: "clamp(22px,5vw,30px)", height: "clamp(22px,5vw,30px)" }} strokeWidth={2} />
          <span className="mt-0.5 font-heading uppercase tracking-[0.2em] text-[9px] text-white/50">KV</span>
        </motion.div>

        {/* moons for the active planet */}
        <AnimatePresence>
          {active && (() => {
            const p = PLANETS.find((x) => x.key === active);
            const pos = planetPos(p.angle);
            const moons = visibleMoons(p);
            const base = p.angle + 180; // fan toward center (never clips off-screen)
            return moons.map((m, i) => {
              const a = base + MOON_SPREAD * (i - (moons.length - 1) / 2);
              const left = pos.left + R_MOON * Math.cos(rad(a));
              const top = pos.top + R_MOON * Math.sin(rad(a));
              return (
                <motion.button
                  key={m.label}
                  data-testid={`hub-moon-${p.key}-${m.label.toLowerCase().replace(/\s+/g, "-")}`}
                  onClick={(e) => { e.stopPropagation(); enter(m.to, p.color, left, top, m.auth || p.auth); }}
                  className="absolute -translate-x-1/2 -translate-y-1/2 rounded-full flex flex-col items-center justify-center bg-black z-30"
                  style={{ left: `${left}%`, top: `${top}%`, width: "clamp(56px,14.5vw,82px)", height: "clamp(56px,14.5vw,82px)", border: `1.5px solid ${p.color}`, boxShadow: `0 0 16px ${p.glow}`, color: p.color }}
                  initial={{ scale: 0, opacity: 0, left: `${pos.left}%`, top: `${pos.top}%` }}
                  animate={{ scale: 1, opacity: 1, left: `${left}%`, top: `${top}%` }}
                  exit={{ scale: 0, opacity: 0, left: `${pos.left}%`, top: `${pos.top}%` }}
                  transition={{ delay: i * 0.06, duration: 0.35, ease: "backOut" }}
                  whileHover={{ scale: 1.1 }} whileTap={{ scale: 0.92 }}
                >
                  <m.icon style={{ width: "clamp(16px,4vw,22px)", height: "clamp(16px,4vw,22px)" }} strokeWidth={1.7} />
                  <span className="mt-0.5 font-body text-[8px] sm:text-[9px] leading-tight tracking-wide text-white text-center px-1">{m.label}</span>
                </motion.button>
              );
            });
          })()}
        </AnimatePresence>

        {/* planets */}
        {PLANETS.map((p, i) => {
          const pos = planetPos(p.angle);
          const isActive = active === p.key;
          return (
            <motion.button
              key={p.key}
              data-testid={`hub-node-${p.key}`}
              onClick={(e) => { e.stopPropagation(); tapPlanet(p); }}
              className="absolute -translate-x-1/2 -translate-y-1/2 rounded-full flex flex-col items-center justify-center bg-black z-20"
              style={{ left: `${pos.left}%`, top: `${pos.top}%`, width: "clamp(78px,19vw,116px)", height: "clamp(78px,19vw,116px)", border: `1.5px solid ${p.color}`, boxShadow: isActive ? `0 0 34px ${p.glow}, 0 0 60px ${p.glow}` : `0 0 20px ${p.glow}`, color: p.color }}
              initial={{ scale: 0, opacity: 0 }}
              animate={{ scale: isActive ? 1.08 : 1, opacity: 1 }}
              transition={{ scale: { delay: active ? 0 : 0.45 + i * 0.12, duration: 0.5, ease: "backOut" }, opacity: { delay: 0.45 + i * 0.12, duration: 0.4 } }}
              whileHover={{ scale: 1.08 }} whileTap={{ scale: 0.94 }}
            >
              <p.icon style={{ width: "clamp(22px,5.4vw,32px)", height: "clamp(22px,5.4vw,32px)" }} strokeWidth={1.6} />
              <span className="mt-0.5 font-body text-xs sm:text-sm tracking-wide text-white">{p.label}</span>
            </motion.button>
          );
        })}
      </motion.div>

      <motion.div className="absolute top-6 left-1/2 -translate-x-1/2 font-heading uppercase tracking-[0.35em] text-xs text-white/40" initial={{ opacity: 0, y: -8 }} animate={{ opacity: opening ? 0 : 1, y: 0 }} transition={{ delay: 0.2, duration: 0.6 }}>
        Kink<span className="text-[#e50000]">Vault</span>
      </motion.div>
      <motion.p className="absolute bottom-6 left-1/2 -translate-x-1/2 font-mono text-[10px] uppercase tracking-[0.3em] text-white/30 text-center px-6" initial={{ opacity: 0 }} animate={{ opacity: opening ? 0 : 1 }} transition={{ delay: 0.9, duration: 0.8 }}>
        {active ? "Tap a moon to enter" : "Tap a planet to explore"}
      </motion.p>

      <AnimatePresence>
        {opening && (
          <motion.div
            key="wipe"
            className="absolute rounded-full pointer-events-none z-40"
            style={{ left: `${opening.left}%`, top: `${opening.top}%`, width: 100, height: 100, marginLeft: -50, marginTop: -50, background: `radial-gradient(circle, ${opening.color} 0%, ${opening.color} 45%, transparent 100%)` }}
            initial={{ scale: 0.3, opacity: 0.9 }}
            animate={{ scale: 30, opacity: 1 }}
            transition={{ duration: 0.6, ease: [0.87, 0, 0.13, 1] }}
          />
        )}
      </AnimatePresence>
    </div>
  );
}
