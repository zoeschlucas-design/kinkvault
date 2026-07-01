import { useState, useEffect } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { Home, Download, Plus, MessageCircle, User as UserIcon } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import api from "../lib/api";

export default function BottomNav() {
  const { user } = useAuth();
  const loc = useLocation();
  const nav = useNavigate();
  const [unread, setUnread] = useState(0);

  useEffect(() => {
    if (!user) { setUnread(0); return; }
    let active = true;
    const poll = () => api.get("/conversations-unread/count").then(({ data }) => { if (active) setUnread(data.unread); }).catch(() => {});
    poll();
    const t = setInterval(poll, 15000);
    return () => { active = false; clearInterval(t); };
  }, [user, loc.pathname]);

  const path = loc.pathname;
  const go = (to, needsAuth) => (e) => {
    if (needsAuth && !user) { e.preventDefault(); nav("/login"); }
  };

  const isActive = (to) => (to === "/" ? path === "/" : path.startsWith(to));

  return (
    <nav data-testid="bottom-nav" className="fixed bottom-0 inset-x-0 z-50 h-16 md:hidden glass border-t border-[#222] flex items-stretch justify-around px-2 pb-[env(safe-area-inset-bottom)]">
      <Item to="/" label="Home" icon={Home} active={isActive("/")} testid="bottom-nav-home" />
      <Item to="/import-x" label="Import" icon={Download} active={isActive("/import-x")} onClick={go("/import-x", true)} testid="bottom-nav-import" />

      <Link
        to="/upload"
        data-testid="bottom-nav-upload"
        onClick={go("/upload", true)}
        aria-label="Upload"
        className="relative -mt-5 flex items-center justify-center w-14 h-14 bg-[#e50000] text-white border-2 border-[#030303] shadow-[0_0_20px_rgba(229,0,0,0.5)] active:scale-95 transition-transform"
      >
        <Plus size={26} strokeWidth={2.5} />
      </Link>

      <Item to="/chat" label="Chat" icon={MessageCircle} active={isActive("/chat")} onClick={go("/chat", true)} badge={unread} testid="bottom-nav-chat" />
      <Item
        to={user ? `/u/${user.username}` : "/login"}
        label={user ? "Me" : "Login"}
        icon={UserIcon}
        active={user ? path.startsWith(`/u/${user.username}`) : path.startsWith("/login")}
        testid="bottom-nav-profile"
      />
    </nav>
  );
}

function Item({ to, label, icon: Icon, active, onClick, badge = 0, testid }) {
  return (
    <Link
      to={to}
      onClick={onClick}
      data-testid={testid}
      className={`relative flex flex-col items-center justify-center gap-0.5 flex-1 transition-colors ${active ? "text-[#e50000]" : "text-[#777] hover:text-white"}`}
    >
      <Icon size={21} strokeWidth={active ? 2.4 : 1.8} />
      <span className="font-mono text-[9px] uppercase tracking-widest">{label}</span>
      {badge > 0 && (
        <span className="absolute top-1 right-[22%] min-w-[16px] h-4 px-1 bg-[#e50000] text-white text-[9px] font-mono flex items-center justify-center rounded-full">{badge > 9 ? "9+" : badge}</span>
      )}
    </Link>
  );
}
