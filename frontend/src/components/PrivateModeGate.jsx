import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Lock, LockOpen } from "lucide-react";
import api from "../lib/api";
import { useAuth } from "../context/AuthContext";

// Admin-only "Private mode" (Dec 13 2026). The backend blocks /api/* for non-admins with 503 while
// private mode is ON; this gate shows them the private screen instead of a broken page.
export const PRIVATE_MESSAGE = "KinkVault is Currently Unavailable as we Untangle some ropes";
const EVENT = "kv-site-mode";

const PrivateModeContext = createContext({ privateMode: false, refresh: () => {} });
export const usePrivateMode = () => useContext(PrivateModeContext);

function announce(value) {
  try { window.dispatchEvent(new CustomEvent(EVENT, { detail: !!value })); } catch {}
}

export default function PrivateModeGate({ children }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  const [privateMode, setPrivateMode] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const { data } = await api.get("/site-mode", { timeout: 10000 });
      setPrivateMode(data?.private_mode === true);
    } catch {
      // Leave the last known state; the backend still enforces the gate.
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh, location.pathname, user?.id]);
  useEffect(() => {
    const onMode = (e) => setPrivateMode(e.detail === true);
    const onVisible = () => { if (!document.hidden) refresh(); };
    window.addEventListener(EVENT, onMode);
    document.addEventListener("visibilitychange", onVisible);
    const t = setInterval(onVisible, 60000);
    return () => {
      window.removeEventListener(EVENT, onMode);
      document.removeEventListener("visibilitychange", onVisible);
      clearInterval(t);
    };
  }, [refresh]);

  const isAdmin = user?.role === "admin";
  let body = children;
  if (privateMode && !isAdmin) {
    body = loading ? (
      <main role="status" style={{ minHeight: "100vh", background: "#0d121c" }} aria-label="Loading" />
    ) : (
      <PrivateScreen signedIn={!!user} />
    );
  }
  return <PrivateModeContext.Provider value={{ privateMode, refresh }}>{body}</PrivateModeContext.Provider>;
}

function PrivateScreen({ signedIn }) {
  return (
    <main data-testid="private-mode-screen" style={{ minHeight: "100vh", display: "grid", placeItems: "center", background: "#0d121c", color: "#e7edf7", padding: 24, fontFamily: "system-ui" }}>
      <div style={{ maxWidth: 440, textAlign: "center" }}>
        <Lock size={40} color="#6AA8FF" aria-hidden="true" style={{ margin: "0 auto" }} />
        <h1 style={{ fontSize: 26, lineHeight: 1.3, margin: "18px 0 20px", fontWeight: 700 }}>{PRIVATE_MESSAGE}</h1>
        {signedIn && <p style={{ color: "#aebccd", marginBottom: 16 }}>You are signed in with an account that does not have access.</p>}
        <Link to="/login" data-testid="private-mode-login" style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", minHeight: 44, padding: "0 22px", borderRadius: 10, background: "#0066FF", color: "#fff", fontWeight: 600, textDecoration: "none" }}>
          Log in
        </Link>
      </div>
    </main>
  );
}

export function PrivateModeBanner() {
  const { user } = useAuth();
  const { privateMode } = usePrivateMode();
  if (user?.role !== "admin" || !privateMode) return null;
  return (
    <div role="status" data-testid="private-mode-banner" className="flex items-center justify-center gap-2 px-3 py-2 text-sm font-semibold text-white" style={{ background: "#8a3b00", borderBottom: "1px solid #c26a1b" }}>
      <Lock size={16} aria-hidden="true" />
      <span>Private mode is ON. Only admins can use KinkVault.</span>
      <Link to="/admin" className="underline ml-1 inline-flex items-center min-h-[44px] px-1">Manage</Link>
    </div>
  );
}

export function PrivateModeControl() {
  const { user } = useAuth();
  const [value, setValue] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const isAdmin = user?.role === "admin";

  useEffect(() => {
    if (!isAdmin) return;
    api.get("/admin/site-mode").then(({ data }) => setValue(data.private_mode === true)).catch(() => setError("Unable to load private mode."));
  }, [isAdmin]);

  if (!isAdmin) return null;
  const on = value === true;

  const toggle = async () => {
    const next = !on;
    const question = next
      ? "Turn Private mode ON? Everyone except admins will see \"" + PRIVATE_MESSAGE + "\" until you turn it off."
      : "Turn Private mode OFF? Everyone will be able to use KinkVault again.";
    if (!window.confirm(question)) return;
    setBusy(true);
    setError("");
    try {
      const { data } = await api.put("/admin/site-mode", { private_mode: next });
      setValue(data.private_mode === true);
      announce(data.private_mode === true);
    } catch {
      setError("Could not change private mode. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section data-testid="private-mode-control" className="rounded-xl border border-white/10 bg-white/[0.03] p-4">
      <div className="flex items-start gap-3">
        {on ? <Lock size={20} className="mt-0.5 text-[#FFB020] shrink-0" aria-hidden="true" /> : <LockOpen size={20} className="mt-0.5 text-[#6AA8FF] shrink-0" aria-hidden="true" />}
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-semibold text-white">Private mode</h2>
          <p className="text-sm text-[#A1A1AA] mt-1">When ON, only admins can use KinkVault. Everyone else sees the private screen. Useful while running backfill jobs.</p>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <span data-testid="private-mode-state" className={"inline-flex items-center rounded-full px-3 py-1 text-sm font-bold " + (on ? "bg-[#8a3b00] text-white" : "bg-white/10 text-[#E4E6EB]")}>
          {value === null ? "Loading…" : on ? "ON" : "OFF"}
        </span>
        <button
          type="button"
          role="switch"
          aria-checked={on}
          data-testid="private-mode-toggle"
          onClick={toggle}
          disabled={busy || value === null}
          className={"min-h-[44px] min-w-[44px] px-5 rounded-lg font-semibold text-white disabled:opacity-60 " + (on ? "bg-white/15 hover:bg-white/20" : "bg-[#0066FF] hover:bg-[#0052D6]")}
        >
          {busy ? "Saving…" : on ? "Turn OFF" : "Turn ON"}
        </button>
      </div>
      {error && <p role="alert" className="text-sm text-[#FF6B6B] mt-2">{error}</p>}
    </section>
  );
}
