import { Link, useNavigate, useLocation } from "react-router-dom";
import { useState } from "react";
import { Search, Upload, Shield, LogOut, User as UserIcon, Flame } from "lucide-react";
import { useAuth } from "../context/AuthContext";

export default function Navbar() {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const loc = useLocation();
  const [q, setQ] = useState("");

  const submit = (e) => {
    e.preventDefault();
    if (q.trim()) nav(`/?q=${encodeURIComponent(q.trim())}`);
  };

  return (
    <nav
      data-testid="navbar"
      className="sticky top-0 z-50 backdrop-blur-2xl bg-[#050505]/85 border-b border-[#222]"
    >
      <div className="max-w-[1600px] mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center gap-4">
        <Link to="/" data-testid="nav-logo" className="flex items-center gap-2 shrink-0">
          <Flame className="text-[#e50000]" size={26} strokeWidth={2.5} />
          <span className="font-heading text-2xl uppercase tracking-tighter text-white leading-none">
            Kink<span className="text-[#e50000]">Vault</span>
          </span>
        </Link>

        <form onSubmit={submit} className="flex-1 max-w-xl hidden sm:block">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-[#555]" size={16} />
            <input
              data-testid="nav-search-input"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search tags, titles, kinks…"
              className="w-full bg-[#111] border border-[#222] text-white text-sm pl-10 pr-4 py-2.5 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none font-mono"
            />
          </div>
        </form>

        <div className="flex items-center gap-2 ml-auto">
          {user ? (
            <>
              <Link
                to="/upload"
                data-testid="nav-upload-btn"
                className="flex items-center gap-2 bg-[#e50000] text-white font-heading uppercase tracking-widest text-xs px-4 py-2.5 hover:bg-[#ff1a1a] transition-colors"
              >
                <Upload size={15} /> <span className="hidden md:inline">Upload</span>
              </Link>
              {user.role === "admin" && (
                <Link to="/admin" data-testid="nav-admin-btn" className="p-2.5 text-[#a0a0a0] hover:text-[#e50000] transition-colors" title="Admin">
                  <Shield size={18} />
                </Link>
              )}
              <Link to={`/u/${user.username}`} data-testid="nav-profile-btn" className="p-2.5 text-[#a0a0a0] hover:text-white transition-colors" title="Profile">
                <UserIcon size={18} />
              </Link>
              <button data-testid="nav-logout-btn" onClick={() => { logout(); nav("/"); }} className="p-2.5 text-[#a0a0a0] hover:text-[#e50000] transition-colors" title="Logout">
                <LogOut size={18} />
              </button>
            </>
          ) : (
            <>
              <Link to="/login" data-testid="nav-login-btn" className="font-heading uppercase tracking-widest text-xs text-[#a0a0a0] hover:text-white transition-colors px-3 py-2">
                Login
              </Link>
              <Link to="/register" data-testid="nav-register-btn" className="bg-[#e50000] text-white font-heading uppercase tracking-widest text-xs px-4 py-2.5 hover:bg-[#ff1a1a] transition-colors">
                Join
              </Link>
            </>
          )}
        </div>
      </div>
    </nav>
  );
}
