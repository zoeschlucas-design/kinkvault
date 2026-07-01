import { useState, useEffect } from "react";
import { Link, useNavigate, useLocation } from "react-router-dom";
import { Flame, Menu, X, Compass, Upload, Download, MessageCircle, User as UserIcon, Shield, LogOut, LogIn, UserPlus } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { avatarSrc } from "../lib/api";
import api from "../lib/api";
import SearchBox from "./SearchBox";

export default function Navbar() {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const loc = useLocation();
  const [open, setOpen] = useState(false);
  const [unread, setUnread] = useState(0);

  useEffect(() => { setOpen(false); }, [loc.pathname]);

  useEffect(() => {
    if (!user) { setUnread(0); return; }
    let active = true;
    const poll = () => api.get("/conversations-unread/count").then(({ data }) => { if (active) setUnread(data.unread); }).catch(() => {});
    poll();
    const t = setInterval(poll, 12000);
    return () => { active = false; clearInterval(t); };
  }, [user, loc.pathname]);

  const links = user
    ? [
        { to: "/", label: "Explore", icon: Compass },
        { to: "/upload", label: "Upload", icon: Upload },
        { to: "/import", label: "Import from URL", icon: Download },
        { to: "/chat", label: "Messages", icon: MessageCircle, badge: unread },
        { to: `/u/${user.username}`, label: "Profile", icon: UserIcon },
        ...(user.role === "admin" || user.role === "moderator" ? [{ to: "/admin", label: user.role === "admin" ? "Admin" : "Mod Tools", icon: Shield }] : []),
      ]
    : [{ to: "/", label: "Explore", icon: Compass }];

  return (
    <>
      <nav data-testid="navbar" className="sticky top-0 z-50 backdrop-blur-2xl bg-[#050505]/85 border-b border-[#222]">
        <div className="max-w-[1600px] mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center gap-4">
          <Link to="/" data-testid="nav-logo" className="flex items-center gap-2 shrink-0">
            <Flame className="text-[#e50000]" size={26} strokeWidth={2.5} />
            <span className="font-heading text-2xl uppercase tracking-tighter text-white leading-none hidden sm:inline">
              Kink<span className="text-[#e50000]">Vault</span>
            </span>
          </Link>

          <SearchBox variant="nav" />

          <button
            data-testid="hamburger-btn"
            onClick={() => setOpen((o) => !o)}
            aria-label="Menu"
            className="relative shrink-0 w-11 h-11 flex items-center justify-center border border-[#222] hover:border-[#e50000] transition-colors group"
          >
            <span className="relative w-5 h-4 block">
              <span className={`absolute left-0 h-0.5 w-5 bg-white transition-all duration-300 ${open ? "top-1/2 -translate-y-1/2 rotate-45" : "top-0"}`} />
              <span className={`absolute left-0 top-1/2 -translate-y-1/2 h-0.5 w-5 bg-white transition-all duration-200 ${open ? "opacity-0" : "opacity-100"}`} />
              <span className={`absolute left-0 h-0.5 w-5 bg-white transition-all duration-300 ${open ? "top-1/2 -translate-y-1/2 -rotate-45" : "bottom-0"}`} />
            </span>
            {user && unread > 0 && !open && (
              <span data-testid="hamburger-unread-dot" className="absolute -top-1 -right-1 min-w-[18px] h-[18px] px-1 bg-[#e50000] text-white text-[10px] font-mono flex items-center justify-center rounded-full">{unread > 9 ? "9+" : unread}</span>
            )}
          </button>
        </div>
      </nav>

      {/* Drawer overlay */}
      <div
        onClick={() => setOpen(false)}
        className={`fixed inset-0 z-[60] bg-black/70 backdrop-blur-sm transition-opacity duration-300 ${open ? "opacity-100" : "opacity-0 pointer-events-none"}`}
      />
      {/* Drawer */}
      <aside
        data-testid="nav-drawer"
        className={`fixed top-0 right-0 z-[70] h-full w-[300px] max-w-[85vw] bg-[#0a0a0a] border-l border-[#222] transition-transform duration-300 ease-out ${open ? "translate-x-0" : "translate-x-full"}`}
      >
        <div className="flex items-center justify-between px-5 h-16 border-b border-[#222]">
          <span className="font-heading uppercase tracking-widest text-sm text-[#555]">Menu</span>
          <button data-testid="drawer-close-btn" onClick={() => setOpen(false)} className="text-[#a0a0a0] hover:text-[#e50000] transition-colors"><X size={20} /></button>
        </div>

        {user && (
          <Link to={`/u/${user.username}`} className="flex items-center gap-3 px-5 py-5 border-b border-[#222] group">
            {user.avatar_url ? (
              <img src={avatarSrc(user.avatar_url)} alt={user.username} className="w-11 h-11 object-cover border border-[#333]" />
            ) : (
              <div className="w-11 h-11 bg-[#e50000] flex items-center justify-center font-heading text-white">{user.username[0].toUpperCase()}</div>
            )}
            <div className="min-w-0">
              <p className="text-white text-sm font-semibold truncate group-hover:text-[#e50000] transition-colors">{user.display_name}</p>
              <p className="font-mono text-[10px] text-[#555] truncate">@{user.username}</p>
            </div>
          </Link>
        )}

        <div className="py-2">
          {links.map((l, i) => (
            <Link
              key={l.to}
              to={l.to}
              data-testid={`drawer-link-${l.label.toLowerCase().replace(/\s/g, "-")}`}
              style={{ transitionDelay: open ? `${i * 40 + 100}ms` : "0ms" }}
              className={`flex items-center gap-3 px-5 py-3.5 text-[#cdcdcd] hover:bg-[#1a0000] hover:text-white transition-all duration-300 ${open ? "translate-x-0 opacity-100" : "translate-x-4 opacity-0"}`}
            >
              <l.icon size={18} className="text-[#e50000]" />
              <span className="font-heading uppercase tracking-widest text-sm">{l.label}</span>
              {l.badge > 0 && <span className="ml-auto min-w-[20px] h-5 px-1.5 bg-[#e50000] text-white text-[10px] font-mono flex items-center justify-center rounded-full">{l.badge > 99 ? "99+" : l.badge}</span>}
            </Link>
          ))}
        </div>

        <div className="absolute bottom-0 left-0 right-0 p-5 border-t border-[#222]">
          {user ? (
            <button data-testid="drawer-logout-btn" onClick={() => { logout(); nav("/"); setOpen(false); }} className="w-full flex items-center justify-center gap-2 border border-[#222] text-[#a0a0a0] hover:text-[#e50000] hover:border-[#e50000] transition-colors py-3 font-heading uppercase tracking-widest text-xs">
              <LogOut size={15} /> Logout
            </button>
          ) : (
            <div className="flex flex-col gap-2">
              <Link to="/login" data-testid="drawer-login-btn" className="w-full flex items-center justify-center gap-2 border border-[#222] text-white hover:border-[#e50000] transition-colors py-3 font-heading uppercase tracking-widest text-xs"><LogIn size={15} /> Login</Link>
              <Link to="/register" data-testid="drawer-register-btn" className="w-full flex items-center justify-center gap-2 bg-[#e50000] text-white hover:bg-[#ff1a1a] transition-colors py-3 font-heading uppercase tracking-widest text-xs"><UserPlus size={15} /> Join</Link>
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
