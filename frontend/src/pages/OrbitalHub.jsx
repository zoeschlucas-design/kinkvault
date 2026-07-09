import { useState, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { motion, AnimatePresence } from "framer-motion";
import { Home, Upload, User as UserIcon, MessageCircle, Compass } from "lucide-react";
import { useAuth } from "../context/AuthContext";

const NODES = [
  { key: "upload", label: "Upload", icon: Upload, color: "#A855F7", glow: "rgba(168,85,247,0.65)", pos: { top: "14.6%", left: "14.6%" }, to: "/upload", auth: true },
  { key: "profile", label: "Profile", icon: UserIcon, color: "#3B82F6", glow: "rgba(59,130,246,0.65)", pos: { top: "14.6%", left: "85.4%" }, to: "profile", auth: true },
  { key: "explore", label: "Explore", icon: Compass, color: "#F59E0B", glow: "rgba(245,158,11,0.65)", pos: { top: "85.4%", left: "85.4%" }, to: "/explore", auth: false },
  { key: "messaging", label: "Messaging", icon: MessageCircle, color: "#14B8A6", glow: "rgba(20,184,166,0.65)", pos: { top: "85.4%", left: "14.6%" }, to: "/chat", auth: true },
];

export default function OrbitalHub() {
  const nav = useNavigate();
  const { user } = useAuth();
  const [opening, setOpening] = useState(null); // {color, pos}
  const [replayKey, setReplayKey] = useState(0);
  const navigatedRef = useRef(false);

  const resolveTo = (n) => {
    if (n.to === "profile") return user ? `/u/${user.username}` : "/login";
    if (n.auth && !user) return "/login";
    return n.to;
  };

  const openNode = (n) => {
    if (opening) return;
    navigatedRef.current = false;
    const dest = resolveTo(n);
    setOpening({ color: n.color, glow: n.glow, pos: n.pos });
    setTimeout(() => {
      if (!navigatedRef.current) { navigatedRef.current = true; nav(dest); }
    }, 620);
  };

  return (
    <div data-testid="orbital-hub" className="fixed inset-0 z-0 bg-black overflow-hidden flex items-center justify-center select-none">
      {/* ambient radial haze */}
      <div className="pointer-events-none absolute inset-0 opacity-60" style={{ background: "radial-gradient(circle at 50% 50%, rgba(20,20,20,0.9), #000 70%)" }} />

      <motion.div
        key={replayKey}
        className="relative"
        style={{ width: "min(86vw, 540px)", height: "min(86vw, 540px)" }}
        initial={{ opacity: 0, scale: 0.6 }}
        animate={{ opacity: opening ? 0 : 1, scale: opening ? 0.9 : 1 }}
        transition={{ duration: 0.7, ease: [0.22, 1, 0.36, 1] }}
      >
        {/* outer solid orbit */}
        <motion.div
          className="absolute inset-0 rounded-full border border-white/20"
          style={{ boxShadow: "0 0 60px rgba(255,255,255,0.04) inset" }}
          initial={{ scale: 0.5, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          transition={{ duration: 0.8, ease: "easeOut" }}
        />
        {/* rotating dashed mid ring */}
        <motion.div
          className="absolute rounded-full border border-dashed border-white/15"
          style={{ inset: "20%" }}
          initial={{ scale: 0.5, opacity: 0 }}
          animate={{ scale: 1, opacity: 1, rotate: 360 }}
          transition={{
            scale: { duration: 0.8, ease: "easeOut" },
            opacity: { duration: 0.8 },
            rotate: { duration: 90, ease: "linear", repeat: Infinity },
          }}
        />

        {/* colored orbit dots (where each node meets the ring) */}
        {NODES.map((n) => (
          <span key={`dot-${n.key}`} className="absolute w-2 h-2 rounded-full -translate-x-1/2 -translate-y-1/2 z-10"
            style={{ top: n.pos.top, left: n.pos.left, background: n.color, boxShadow: `0 0 10px ${n.glow}` }} />
        ))}

        {/* center HOME */}
        <motion.button
          data-testid="hub-node-home"
          onClick={() => setReplayKey((k) => k + 1)}
          className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full flex flex-col items-center justify-center bg-black border border-white/80 z-20 group"
          style={{ width: "clamp(104px,27vw,160px)", height: "clamp(104px,27vw,160px)", boxShadow: "0 0 30px rgba(255,255,255,0.35), 0 0 60px rgba(255,255,255,0.1) inset" }}
          initial={{ scale: 0, opacity: 0 }}
          animate={{ scale: 1, opacity: 1, boxShadow: ["0 0 26px rgba(255,255,255,0.28)", "0 0 40px rgba(255,255,255,0.45)", "0 0 26px rgba(255,255,255,0.28)"] }}
          transition={{ scale: { delay: 0.35, duration: 0.5, ease: "backOut" }, boxShadow: { duration: 4, repeat: Infinity, ease: "easeInOut" } }}
          whileTap={{ scale: 0.94 }}
        >
          <Home className="text-white" style={{ width: "clamp(30px,7vw,44px)", height: "clamp(30px,7vw,44px)" }} strokeWidth={1.5} />
          <span className="mt-1 font-body text-white text-sm tracking-wide">Home</span>
        </motion.button>

        {/* orbit nodes */}
        {NODES.map((n, i) => (
          <motion.button
            key={n.key}
            data-testid={`hub-node-${n.key}`}
            onClick={() => openNode(n)}
            className="absolute -translate-x-1/2 -translate-y-1/2 rounded-full flex flex-col items-center justify-center bg-black z-20"
            style={{
              top: n.pos.top, left: n.pos.left,
              width: "clamp(76px,19vw,112px)", height: "clamp(76px,19vw,112px)",
              border: `1.5px solid ${n.color}`,
              boxShadow: `0 0 22px ${n.glow}, 0 0 44px ${n.glow}`,
              color: n.color,
            }}
            initial={{ scale: 0, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            transition={{ delay: 0.55 + i * 0.12, duration: 0.5, ease: "backOut" }}
            whileHover={{ scale: 1.08 }}
            whileTap={{ scale: 0.93 }}
          >
            <n.icon style={{ width: "clamp(22px,5vw,30px)", height: "clamp(22px,5vw,30px)" }} strokeWidth={1.6} />
            <span className="mt-0.5 font-body text-xs sm:text-sm tracking-wide" style={{ color: "#fff" }}>{n.label}</span>
          </motion.button>
        ))}
      </motion.div>

      {/* brand mark */}
      <motion.div
        className="absolute top-6 left-1/2 -translate-x-1/2 font-heading uppercase tracking-[0.35em] text-xs text-white/40"
        initial={{ opacity: 0, y: -8 }} animate={{ opacity: opening ? 0 : 1, y: 0 }} transition={{ delay: 0.2, duration: 0.6 }}
      >
        Kink<span className="text-[#e50000]">Vault</span>
      </motion.div>
      <motion.p
        className="absolute bottom-6 left-1/2 -translate-x-1/2 font-mono text-[10px] uppercase tracking-[0.3em] text-white/30 text-center px-6"
        initial={{ opacity: 0 }} animate={{ opacity: opening ? 0 : 1 }} transition={{ delay: 0.9, duration: 0.8 }}
      >
        Tap a planet to enter · Home to re-center
      </motion.p>

      {/* node-open color wipe */}
      <AnimatePresence>
        {opening && (
          <motion.div
            key="wipe"
            className="absolute rounded-full pointer-events-none z-30"
            style={{
              top: opening.pos.top, left: opening.pos.left, width: 120, height: 120,
              marginLeft: -60, marginTop: -60,
              background: `radial-gradient(circle, ${opening.color} 0%, ${opening.color} 40%, ${opening.glow} 70%, transparent 100%)`,
            }}
            initial={{ scale: 0.3, opacity: 0.9 }}
            animate={{ scale: 24, opacity: 1 }}
            transition={{ duration: 0.62, ease: [0.87, 0, 0.13, 1] }}
          />
        )}
      </AnimatePresence>
    </div>
  );
}
