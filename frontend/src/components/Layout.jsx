import { useEffect, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import api, { avatarSrc } from "../lib/api";
import SearchBox from "./SearchBox";
import NotificationBell from "./NotificationBell";
import AssistantWidget from "./AssistantWidget";
import AnnouncementBar from "./AnnouncementBar";
import {
  Home, Compass, PlusSquare, MessageCircle, Flame, User, Shield, LogOut,
  Link2, HardDrive, Users, Upload as UploadIcon, Hash, Menu, UserPlus, Check, Globe, Bookmark, MailWarning, X, Wand2, ImagePlus, BookOpen, Sparkles, Network,
} from "lucide-react";
import { toast } from "sonner";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./ui/dropdown-menu";

function Avatar({ src, name, size = 36, testid }) {
  if (src) return <img data-testid={testid} src={avatarSrc(src)} alt={name} style={{ width: size, height: size }} className="rounded-full object-cover bg-[#141414]" />;
  return (
    <div data-testid={testid} style={{ width: size, height: size }} className="rounded-full bg-[#0066FF] flex items-center justify-center text-white font-semibold">
      {name?.[0]?.toUpperCase() || "?"}
    </div>
  );
}

function HeaderIcon({ to, icon: Icon, label, active, badge }) {
  return (
    <NavLink
      to={to}
      data-testid={`nav-${label.toLowerCase()}`}
      aria-label={label}
      className="relative w-11 h-11 md:w-14 md:h-11 rounded-lg flex items-center justify-center transition-colors hover:bg-[#141414]"
    >
      <Icon size={24} className={active ? "text-[#00E5FF]" : "text-[#FFFFFF]"} strokeWidth={active ? 2.4 : 2} />
      {active && <span className="hidden md:block absolute bottom-0 left-2 right-2 h-[3px] bg-[#00E5FF] rounded-full shadow-[0_0_10px_#00E5FF]" />}
      {badge > 0 && (
        <span data-testid="nav-messages-badge" className="absolute top-1 right-1.5 min-w-[18px] h-[18px] px-1 bg-[#E60023] text-white text-[10px] font-bold rounded-full flex items-center justify-center">
          {badge > 99 ? "99+" : badge}
        </span>
      )}
    </NavLink>
  );
}

function SidebarItem({ to, icon: Icon, label, testid, accent = "#0066FF", onClick }) {
  return (
    <NavLink
      to={to}
      onClick={onClick}
      data-testid={testid}
      end={to === "/"}
      className={({ isActive }) =>
        `group relative flex items-center gap-3 pl-3.5 pr-3 py-2.5 rounded-xl transition-[background-color,box-shadow] duration-200 ${
          isActive
            ? "bg-white/[0.06] shadow-[inset_0_1px_0_rgba(255,255,255,0.05)]"
            : "hover:bg-white/[0.04]"
        }`
      }
    >
      {({ isActive }) => (
        <>
          <span
            className="absolute left-0 top-1/2 -translate-y-1/2 w-[3px] h-7 rounded-full transition-all duration-300"
            style={{ background: accent, boxShadow: `0 0 12px ${accent}`, opacity: isActive ? 1 : 0 }}
          />
          <span
            className="w-9 h-9 rounded-xl flex items-center justify-center transition-all duration-300 group-hover:scale-110"
            style={isActive
              ? { background: `linear-gradient(135deg, ${accent}, ${accent}99)`, boxShadow: `0 6px 18px -6px ${accent}` }
              : { background: `${accent}14`, border: `1px solid ${accent}26` }}
          >
            <Icon size={19} style={{ color: isActive ? "#fff" : accent }} />
          </span>
          <span className={`font-semibold text-[15px] tracking-tight transition-colors ${isActive ? "text-white" : "text-[#C9CAD1] group-hover:text-white"}`}>{label}</span>
          {isActive && <span className="ml-auto w-1.5 h-1.5 rounded-full" style={{ background: accent, boxShadow: `0 0 8px ${accent}` }} />}
        </>
      )}
    </NavLink>
  );
}

function LeftSidebar({ onNavigate }) {
  const { user } = useAuth();
  const [tags, setTags] = useState([]);
  useEffect(() => {
    api.get("/tags/popular", { params: { limit: 8 } }).then(({ data }) => setTags(data)).catch(() => {});
  }, []);
  return (
    <nav className="flex flex-col gap-1 px-3 py-5">
      {user && (
        <SidebarItem to={`/u/${user.username}`} icon={User} label={user.display_name || user.username} testid="sidebar-profile" accent="#0066FF" onClick={onNavigate} />
      )}

      <NavSection label="Discover" />
      <SidebarItem to="/" icon={Home} label="Home Feed" testid="sidebar-home" accent="#0066FF" onClick={onNavigate} />
      <SidebarItem to="/explore" icon={Compass} label="Explore" testid="sidebar-explore" accent="#F1A817" onClick={onNavigate} />
      {user && <SidebarItem to="/foryou" icon={Sparkles} label="For You" testid="sidebar-foryou" accent="#00E5FF" onClick={onNavigate} />}
      <SidebarItem to="/discover" icon={Wand2} label="AI Discover" testid="sidebar-discover" accent="#00E5FF" onClick={onNavigate} />

      <NavSection label="Archive" />
      <SidebarItem to="/concepts" icon={Network} label="Concepts" testid="sidebar-concepts" accent="#A855F7" onClick={onNavigate} />
      <SidebarItem to="/stories" icon={BookOpen} label="Stories" testid="sidebar-stories" accent="#00E5FF" onClick={onNavigate} />
      {user && <SidebarItem to="/saved" icon={Bookmark} label="Saved" testid="sidebar-saved" accent="#00E5FF" onClick={onNavigate} />}
      {user && <SidebarItem to="/explore?feed=following" icon={Users} label="Following" testid="sidebar-following" accent="#31A24C" onClick={onNavigate} />}

      {user && <NavSection label="Create" />}
      {user && <SidebarItem to="/upload" icon={UploadIcon} label="Upload" testid="sidebar-upload" accent="#E60023" onClick={onNavigate} />}
      {user && <SidebarItem to="/create" icon={ImagePlus} label="Create with AI" testid="sidebar-create" accent="#A855F7" onClick={onNavigate} />}
      {user && <SidebarItem to="/import" icon={Link2} label="Import from URL" testid="sidebar-import" accent="#A855F7" onClick={onNavigate} />}
      {user && <SidebarItem to="/import?mode=drive" icon={HardDrive} label="Google Drive" testid="sidebar-drive" accent="#14B8A6" onClick={onNavigate} />}
      {user && <SidebarItem to="/chat" icon={MessageCircle} label="Messages" testid="sidebar-messages" accent="#0066FF" onClick={onNavigate} />}

      {user && (user.role === "admin" || user.role === "moderator") && (
        <>
          <NavSection label="Admin" />
          <SidebarItem to="/admin" icon={Shield} label={user.role === "admin" ? "Admin" : "Moderator"} testid="sidebar-admin" accent="#E60023" onClick={onNavigate} />
        </>
      )}

      {tags.length > 0 && (
        <>
          <NavSection label="Trending" />
          <div className="flex flex-wrap gap-2 px-2 pt-1">
            {tags.map((t) => (
              <Link key={t.tag} to={`/explore?tag=${t.tag}`} onClick={onNavigate} data-testid={`sidebar-tag-${t.tag}`} className="px-2.5 py-1 rounded-full bg-white/[0.05] border border-white/[0.06] text-[#D4D4D8] text-xs font-medium hover:bg-white/10 hover:text-white transition-colors flex items-center gap-1">
                <Hash size={11} className="text-[#4599FF]" />{t.tag}
              </Link>
            ))}
          </div>
        </>
      )}
    </nav>
  );
}

function NavSection({ label }) {
  return (
    <div className="flex items-center gap-2 px-2 mt-5 mb-1.5 first:mt-1">
      <span className="font-mono text-[9px] font-bold uppercase tracking-[0.3em] text-[#5a5a66]">{label}</span>
      <span className="h-px flex-1 bg-gradient-to-r from-white/10 to-transparent" />
    </div>
  );
}

const BOTTOM = [
  { to: "/", icon: Home, label: "Home", key: "home" },
  { to: "/explore", icon: Compass, label: "Explore", key: "explore" },
  { to: "/upload", icon: PlusSquare, label: "Upload", key: "upload", center: true, auth: true },
  { to: "/chat", icon: MessageCircle, label: "Messages", key: "chat", auth: true, badge: true },
];

function MobileBottomNav({ unread }) {
  const { user } = useAuth();
  const loc = useLocation();
  const nav = useNavigate();
  const items = [...BOTTOM, { to: user ? `/u/${user.username}` : "/login", icon: User, label: "Profile", key: "profile" }];
  return (
    <nav data-testid="mobile-bottom-nav" className="md:hidden fixed bottom-0 inset-x-0 h-14 bg-[#0A0A0A] border-t border-[#1C1C1F] z-50 flex justify-around items-center">
      {items.map((it) => {
        const active = it.to === "/" ? loc.pathname === "/" : loc.pathname.startsWith(it.to.split("?")[0]) && it.to !== "/";
        const go = (e) => { if (it.auth && !user) { e.preventDefault(); nav("/login"); } };
        if (it.center) {
          return (
            <Link key={it.key} to={it.to} onClick={go} data-testid={`bottom-nav-${it.key}`} className="w-12 h-12 -mt-2 rounded-full bg-[#0066FF] flex items-center justify-center text-white shadow-lg active:scale-95 transition-transform">
              <PlusSquare size={24} />
            </Link>
          );
        }
        return (
          <Link key={it.key} to={it.to} onClick={go} data-testid={`bottom-nav-${it.key}`} className="relative flex flex-col items-center justify-center w-14 h-full">
            <it.icon size={22} className={active ? "text-[#4599FF]" : "text-[#A1A1AA]"} />
            {it.badge && unread > 0 && (
              <span className="absolute top-1.5 right-2 min-w-[16px] h-4 px-1 bg-[#E60023] text-white text-[9px] font-bold rounded-full flex items-center justify-center">{unread > 99 ? "99+" : unread}</span>
            )}
          </Link>
        );
      })}
    </nav>
  );
}

function SuggestedPeople() {
  const { user } = useAuth();
  const [people, setPeople] = useState([]);
  const [followed, setFollowed] = useState({}); // id -> bool
  const [busy, setBusy] = useState({});
  useEffect(() => {
    api.get("/users/suggested", { params: { limit: 5 } }).then(({ data }) => setPeople(data || [])).catch(() => {});
  }, []);
  const follow = async (p) => {
    if (!user) { window.location.href = "/login"; return; }
    setBusy((b) => ({ ...b, [p.id]: true }));
    try {
      await api.post(`/users/${p.id}/follow`);
      setFollowed((f) => ({ ...f, [p.id]: true }));
    } catch { /* noop */ }
    finally { setBusy((b) => ({ ...b, [p.id]: false })); }
  };
  const visible = people.filter((p) => !followed[p.id]);
  if (visible.length === 0) return null;
  return (
    <div className="bg-[#0A0A0A] border border-white/5 rounded-2xl p-5" data-testid="rail-suggested-people">
      <h3 className="text-white font-heading font-black text-sm uppercase tracking-tight mb-4 flex items-center gap-2"><Users size={16} className="text-[#0066FF]" /> People to follow</h3>
      <div className="flex flex-col gap-3">
        {visible.map((p) => (
          <div key={p.id} className="flex items-center gap-2" data-testid={`suggested-user-${p.id}`}>
            <Link to={`/u/${p.username}`} className="shrink-0">
              <Avatar src={p.avatar_url} name={p.username} size={38} />
            </Link>
            <Link to={`/u/${p.username}`} className="flex-1 min-w-0">
              <p className="text-[13px] font-semibold text-[#FFFFFF] truncate hover:underline">{p.display_name}</p>
              <p className="text-[11px] text-[#52525B] truncate">{p.followers} follower{p.followers === 1 ? "" : "s"} · {p.posts} post{p.posts === 1 ? "" : "s"}</p>
            </Link>
            <button data-testid={`suggested-follow-${p.id}`} onClick={() => follow(p)} disabled={busy[p.id]} className="shrink-0 flex items-center gap-1 px-3 py-1.5 rounded-md bg-[#0066FF] hover:bg-[#0055CC] disabled:opacity-50 text-white text-xs font-semibold transition-colors">
              <UserPlus size={13} /> Follow
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}

export function RightRail() {
  const [tags, setTags] = useState([]);
  useEffect(() => {
    api.get("/tags/popular", { params: { limit: 14 } }).then(({ data }) => setTags(data)).catch(() => {});
  }, []);
  return (
    <div className="flex flex-col gap-4 py-4">
      <SuggestedPeople />
      <div className="bg-[#0A0A0A] border border-white/5 rounded-2xl p-5">
        <h3 className="text-white font-heading font-black text-sm uppercase tracking-tight mb-4 flex items-center gap-2"><Flame size={16} className="text-[#FF2A5F]" /> Trending kinks</h3>
        <div className="flex flex-wrap gap-2">
          {tags.length === 0 && <span className="text-[#52525B] text-sm">Nothing trending yet.</span>}
          {tags.map((t) => (
            <Link key={t.tag} to={`/explore?tag=${t.tag}`} data-testid={`rail-tag-${t.tag}`} className="px-3 py-1.5 rounded-full bg-white/[0.04] border border-white/[0.06] text-[#FFFFFF] text-xs font-medium hover:bg-white/10 hover:border-[#00E5FF]/30 transition-colors flex items-center gap-1">
              #{t.tag}<span className="text-[#52525B]">{t.count}</span>
            </Link>
          ))}
        </div>
      </div>
      <div className="bg-[#0A0A0A] border border-white/5 rounded-2xl overflow-hidden">
        <AdSlot />
      </div>
      <p className="px-2 text-[11px] text-[#52525B] leading-relaxed">
        <Link to="/about" data-testid="rail-about-link" className="text-[#7fe9ff] hover:text-white transition-colors">KinkVault</Link> · a living archive of queer erotic history · 18+ only · all content is community-submitted.
      </p>
    </div>
  );
}

// lazy require to avoid ad script on SSR-less pages
function AdSlot() {
  const [AdBanner, setAdBanner] = useState(null);
  useEffect(() => { import("./AdBanner").then((m) => setAdBanner(() => m.default)); }, []);
  if (!AdBanner) return <div className="min-h-[100px]" />;
  return <AdBanner zone="1121861" width={300} height={250} />;
}

function Header({ unread }) {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const loc = useLocation();
  const [drawer, setDrawer] = useState(false);
  const p = loc.pathname;
  const doLogout = async () => { await logout(); nav("/"); };
  return (
    <>
    <header data-testid="app-header" className="sticky top-3 z-50 max-w-[1560px] mx-auto mt-3 h-14 rounded-2xl glass border border-white/10 shadow-[0_18px_50px_-20px_rgba(0,0,0,0.8),inset_0_1px_0_rgba(255,255,255,0.06)] flex items-center justify-between gap-2 px-2 sm:px-4">
      {/* left: logo + search */}
      <div className="flex items-center gap-2 flex-1 min-w-0">
        <button data-testid="mobile-menu-btn" onClick={() => setDrawer(true)} className="lg:hidden w-10 h-10 rounded-full hover:bg-white/5 flex items-center justify-center text-[#FFFFFF]"><Menu size={22} /></button>
        <Link to="/" data-testid="logo-home-link" className="group flex items-center gap-2 shrink-0">
          <span className="w-10 h-10 rounded-2xl bg-gradient-to-br from-[#0066FF] to-[#00E5FF] flex items-center justify-center shadow-[0_0_22px_rgba(0,180,255,0.6)] transition-transform duration-200 group-hover:scale-105 group-hover:rotate-3"><Flame size={21} className="text-white" fill="white" /></span>
          <span className="hidden sm:inline font-heading font-black text-xl tracking-tighter text-[#FFFFFF]">Kink<span className="bg-gradient-to-r from-[#0066FF] to-[#00E5FF] bg-clip-text text-transparent">Vault</span></span>
        </Link>
        <div className="hidden sm:block max-w-[260px] w-full ml-1"><SearchBox variant="nav" /></div>
      </div>

      {/* center: primary nav */}
      <nav className="hidden md:flex items-center gap-1 flex-1 justify-center max-w-[420px]">
        <HeaderIcon to="/" icon={Home} label="Home" active={p === "/"} />
        <HeaderIcon to="/explore" icon={Compass} label="Explore" active={p.startsWith("/explore")} />
        {user && <HeaderIcon to="/upload" icon={PlusSquare} label="Upload" active={p.startsWith("/upload")} />}
        {user && <HeaderIcon to="/chat" icon={MessageCircle} label="Messages" active={p.startsWith("/chat")} badge={unread} />}
      </nav>

      {/* right: account */}
      <div className="flex items-center gap-2 flex-1 justify-end min-w-0">
        {user ? (
          <>
          <NotificationBell />
          <DropdownMenu>
            <DropdownMenuTrigger data-testid="account-menu-trigger" className="outline-none rounded-full focus:ring-2 focus:ring-[#0066FF]">
              <Avatar src={user.avatar_url} name={user.username} size={40} testid="account-avatar" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="bg-[#0A0A0A] border-[#1C1C1F] text-[#FFFFFF] w-56 shadow-[0_12px_28px_rgba(0,0,0,0.5)]">
              <DropdownMenuItem asChild>
                <Link to={`/u/${user.username}`} data-testid="menu-profile" className="cursor-pointer focus:bg-[#141414]"><User size={16} className="mr-2" /> Your Profile</Link>
              </DropdownMenuItem>
              <DropdownMenuItem asChild>
                <Link to="/upload" data-testid="menu-upload" className="cursor-pointer focus:bg-[#141414]"><UploadIcon size={16} className="mr-2" /> Upload</Link>
              </DropdownMenuItem>
              <DropdownMenuItem asChild>
                <Link to="/import" data-testid="menu-import" className="cursor-pointer focus:bg-[#141414]"><Link2 size={16} className="mr-2" /> Import</Link>
              </DropdownMenuItem>
              {(user.role === "admin" || user.role === "moderator") && (
                <DropdownMenuItem asChild>
                  <Link to="/admin" data-testid="menu-admin" className="cursor-pointer focus:bg-[#141414]"><Shield size={16} className="mr-2" /> {user.role === "admin" ? "Admin panel" : "Moderator"}</Link>
                </DropdownMenuItem>
              )}
              <DropdownMenuSeparator className="bg-[#1C1C1F]" />
              <DropdownMenuItem data-testid="menu-logout" onClick={doLogout} className="cursor-pointer focus:bg-[#141414] text-[#E60023]"><LogOut size={16} className="mr-2" /> Log out</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          </>
        ) : (
          <>
            <Link to="/login" data-testid="header-login" className="px-4 py-2 rounded-md text-[#FFFFFF] font-semibold hover:bg-[#141414] transition-colors text-sm">Log in</Link>
            <Link to="/register" data-testid="header-join" className="px-4 py-2 rounded-md bg-[#0066FF] hover:bg-[#0055CC] text-white font-semibold transition-colors text-sm">Join</Link>
          </>
        )}
      </div>

      {/* mobile drawer moved OUT of the backdrop-blurred header so it isn't
          trapped in the header's stacking context (was rendering behind content) */}
    </header>
    {drawer && (
      <div className="lg:hidden fixed inset-0 z-[100]" data-testid="mobile-drawer">
        <div className="absolute inset-0 bg-black/70 backdrop-blur-sm" onClick={() => setDrawer(false)} />
        <div className="absolute left-0 top-0 bottom-0 w-[280px] bg-[#0A0A0A] border-r border-white/10 shadow-[0_0_60px_rgba(0,0,0,0.9)] overflow-y-auto animate-in slide-in-from-left duration-200">
          <div className="h-14 flex items-center px-4 border-b border-white/5">
            <span className="font-heading font-black text-lg text-white">Kink<span className="text-[#00E5FF]">Vault</span></span>
          </div>
          <LeftSidebar onNavigate={() => setDrawer(false)} />
        </div>
      </div>
    )}
    </>
  );
}

function VerifyBanner() {
  const { user, refresh } = useAuth();
  const [dismissed, setDismissed] = useState(false);
  const [sending, setSending] = useState(false);
  if (!user || user.email_verified || dismissed) return null;

  const resend = async () => {
    setSending(true);
    try {
      await api.post("/auth/resend-verification");
      toast.success("Verification email sent — check your inbox");
    } catch {
      toast.error("Couldn't send email. Try again shortly.");
    } finally { setSending(false); }
  };

  return (
    <div data-testid="verify-banner" className="bg-[#00E5FF]/10 border-b border-[#00E5FF]/30">
      <div className="max-w-[1600px] mx-auto px-4 py-2.5 flex items-center gap-3 text-sm">
        <MailWarning size={17} className="text-[#00E5FF] shrink-0" />
        <span className="text-[#E4E6EB] flex-1 min-w-0">Confirm your email to secure your account.</span>
        <button data-testid="verify-resend" onClick={resend} disabled={sending} className="text-[#00E5FF] hover:text-white font-semibold whitespace-nowrap disabled:opacity-50">
          {sending ? "Sending…" : "Resend link"}
        </button>
        <button data-testid="verify-dismiss" onClick={() => setDismissed(true)} className="text-[#52525B] hover:text-white shrink-0" aria-label="Dismiss"><X size={16} /></button>
      </div>
    </div>
  );
}

export default function Layout({ children }) {
  const { user } = useAuth();
  const [unread, setUnread] = useState(0);
  useEffect(() => {
    if (!user) { setUnread(0); return; }
    let alive = true;
    const poll = () => api.get("/conversations-unread/count").then(({ data }) => alive && setUnread(data.unread || 0)).catch(() => {});
    poll();
    const t = setInterval(poll, 20000);
    return () => { alive = false; clearInterval(t); };
  }, [user]);

  return (
    <div className="min-h-screen">
      <AnnouncementBar />
      <Header unread={unread} />
      <VerifyBanner />
      <div className="max-w-[1600px] mx-auto flex gap-0 lg:gap-4 lg:px-4">
        <aside className="hidden lg:block w-[292px] xl:w-[312px] shrink-0 sticky top-[72px] h-[calc(100vh-5rem)] mt-3">
          <div className="h-full rounded-3xl border border-white/[0.08] bg-white/[0.03] backdrop-blur-2xl shadow-[0_24px_70px_-30px_rgba(0,0,0,0.9),inset_0_1px_0_rgba(255,255,255,0.05)] overflow-y-auto custom-scrollbar">
            <LeftSidebar />
          </div>
        </aside>
        <main className="flex-1 min-w-0 pb-20 md:pb-8">{children}</main>
      </div>
      <MobileBottomNav unread={unread} />
      <AssistantWidget />
    </div>
  );
}
