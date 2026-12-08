import { useEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import api, { avatarSrc } from "../lib/api";
import SearchBox from "./SearchBox";
import NotificationBell from "./NotificationBell";
import AnnouncementBar from "./AnnouncementBar";
import { SiteTheme } from "./SiteTheme";
import { PushPrompt } from "./PushControls";
import InstallPrompt from "./InstallPrompt";
import "./community.css";
import {
  Archive as ArchiveIcon, Home, Compass, PlusSquare, MessageCircle, Flame, User, Shield, LogOut,
  Link2, Cloud, HardDrive, Users, Upload as UploadIcon, Hash, Menu, Search, UserPlus, Bookmark, MailWarning, X, Wand2, BookOpen, Sparkles, Network, Heart,
} from "lucide-react";
import { toast } from "sonner";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./ui/dropdown-menu";

function Avatar({ src, name, size = 36, testid }) {
  if (src) return <img data-testid={testid} src={avatarSrc(src)} alt={name} style={{ width: size, height: size }} className="rounded-full object-cover bg-[#161922]" />;
  return (
    <div data-testid={testid} style={{ width: size, height: size }} className="rounded-full bg-[#0066FF] flex items-center justify-center text-white font-semibold">
      {name?.[0]?.toUpperCase() || "?"}
    </div>
  );
}

function SidebarItem({ to, icon: Icon, label, testid, accent = "#0066FF", onClick }) {
  const loc = useLocation();
  const [path, query] = to.split("?");
  const queryMatch = (isActive) => {
    if (!isActive) return false;
    const cur = new URLSearchParams(loc.search);
    if (query) return [...new URLSearchParams(query)].every(([k, v]) => cur.get(k) === v);
    return !(path === "/explore" && cur.get("feed") === "following");
  };
  return (
    <NavLink
      to={to}
      onClick={onClick}
      data-testid={testid}
      end={to === "/"}
      className={({ isActive: rawActive }) => { const isActive = queryMatch(rawActive); return (
        `group relative flex items-center gap-3 px-3 py-2.5 rounded-lg transition-colors ${
          isActive ? "bg-[#0066FF]/[0.12] text-white" : "text-[#9CA3AF] hover:bg-white/[0.05] hover:text-white"
        }`); }
      }
    >
      {({ isActive: rawActive }) => { const isActive = queryMatch(rawActive); return (
        <>
          <span
            className="absolute left-0 top-1/2 -translate-y-1/2 h-6 w-[3px] rounded-r-full transition-opacity duration-200"
            style={{ background: accent, opacity: isActive ? 1 : 0 }}
          />
          <Icon size={20} style={{ color: isActive ? accent : undefined }} className="shrink-0" />
          <span className="text-[15px] font-semibold tracking-tight truncate">{label}</span>
        </>
      ); }}
    </NavLink>
  );
}

function NavSection({ label }) {
  return (
    <div className="flex items-center gap-2 px-3 mt-5 mb-1.5 first:mt-1">
      <span className="text-xs font-semibold tracking-wide text-slate-400">{label}</span>
      <span className="h-px flex-1 bg-white/[0.06]" />
    </div>
  );
}

function LeftSidebar({ onNavigate }) {
  const { user } = useAuth();
  return (
    <nav aria-label="Community" className="kv-sidebar-nav flex flex-col gap-0.5 px-3 py-4">
      {user && (
        <Link
          to={`/u/${user.username}`}
          onClick={onNavigate}
          data-testid="sidebar-profile"
          className="flex items-center gap-3 px-2 py-2.5 mb-2 rounded-xl hover:bg-white/[0.05] transition-colors"
        >
          <Avatar src={user.avatar_url} name={user.username} size={40} />
          <div className="min-w-0">
            <p className="text-white font-bold text-[15px] leading-tight truncate">{user.display_name || user.username}</p>
            <p className="text-[#6B7280] text-xs truncate">@{user.username}</p>
          </div>
        </Link>
      )}

      <NavSection label="Community" />
      <SidebarItem to="/" icon={Home} label="Home" testid="sidebar-home" accent="#0066FF" onClick={onNavigate} />
      <SidebarItem to="/explore" icon={Compass} label="Explore" testid="sidebar-explore" accent="#F1A817" onClick={onNavigate} />
      {user && <SidebarItem to="/foryou" icon={Sparkles} label="For You" testid="sidebar-foryou" accent="#00E5FF" onClick={onNavigate} />}
      <SidebarItem to="/members" icon={Users} label="Members" testid="sidebar-members" accent="#31A24C" onClick={onNavigate} />
      <SidebarItem to="/discover" icon={Wand2} label="AI Discover" testid="sidebar-discover" accent="#00E5FF" onClick={onNavigate} />

      <NavSection label="Library" />
      <SidebarItem to="/archive" icon={ArchiveIcon} label="Archive" testid="sidebar-archive" accent="#00E5FF" onClick={onNavigate} />
      <SidebarItem to="/concepts" icon={Network} label="Concepts" testid="sidebar-concepts" accent="#A855F7" onClick={onNavigate} />
      <SidebarItem to="/stories" icon={BookOpen} label="Stories" testid="sidebar-stories" accent="#00E5FF" onClick={onNavigate} />
      {user && <SidebarItem to="/saved" icon={Bookmark} label="Saved" testid="sidebar-saved" accent="#00E5FF" onClick={onNavigate} />}
      {user && <SidebarItem to="/explore?feed=following" icon={Users} label="Following" testid="sidebar-following" accent="#31A24C" onClick={onNavigate} />}
      <SidebarItem to="/donate" icon={Heart} label="Support KinkVault" testid="sidebar-donate" accent="#FF2A5F" onClick={onNavigate} />

      {user && <NavSection label="Create" />}
      {user && <SidebarItem to="/upload" icon={UploadIcon} label="Upload" testid="sidebar-upload" accent="#E60023" onClick={onNavigate} />}
      {user && <SidebarItem to="/import" icon={Link2} label="Import from URL" testid="sidebar-import" accent="#A855F7" onClick={onNavigate} />}
      {user && <SidebarItem to="/import/seedr" icon={Cloud} label="Seedr import" testid="sidebar-seedr" accent="#00E5FF" onClick={onNavigate} />}
      {user && <SidebarItem to="/import?mode=drive" icon={HardDrive} label="Google Drive" testid="sidebar-drive" accent="#14B8A6" onClick={onNavigate} />}
      {user && <SidebarItem to="/chat" icon={MessageCircle} label="Messages" testid="sidebar-messages" accent="#0066FF" onClick={onNavigate} />}

      {user && (user.role === "admin" || user.role === "moderator") && (
        <>
          <NavSection label="Admin" />
          <SidebarItem to="/admin" icon={Shield} label={user.role === "admin" ? "Admin" : "Moderator"} testid="sidebar-admin" accent="#E60023" onClick={onNavigate} />
        </>
      )}

    </nav>
  );
}

const BOTTOM = [
  { to: "/", icon: Home, label: "Home", key: "home" },
  { to: "/explore", icon: Compass, label: "Explore", key: "explore" },
  { to: "/archive", icon: ArchiveIcon, label: "Archive", key: "archive" },
  { to: "/upload", icon: PlusSquare, label: "Upload", key: "upload", center: true, auth: true },
  { to: "/chat", icon: MessageCircle, label: "Messages", key: "chat", auth: true, badge: true },
];

function MobileBottomNav({ unread }) {
  const { user } = useAuth();
  const loc = useLocation();
  const nav = useNavigate();
  const items = [...BOTTOM, { to: user ? `/u/${user.username}` : "/login", icon: User, label: "Profile", key: "profile" }];
  return (
    <nav data-testid="mobile-bottom-nav" aria-label="Quick navigation" className="kv-mobile-nav fixed bottom-0 inset-x-0 safe-bottom-nav z-50">
      {items.map((it) => {
        const active = it.to === "/" ? loc.pathname === "/" : loc.pathname.startsWith(it.to.split("?")[0]) && it.to !== "/";
        const go = (e) => { if (it.auth && !user) { e.preventDefault(); nav("/login"); } };
        return (
          <Link key={it.key} to={it.to} onClick={go} data-testid={`bottom-nav-${it.key}`}
            aria-current={active ? "page" : undefined} className={`kv-nav-shortcut${it.center ? " kv-nav-create" : ""}`}>
            <it.icon size={20} aria-hidden="true" />
            <span>{it.key === "profile" && !user ? "Log in" : it.label}</span>
            {it.badge && unread > 0 && (
              <span className="kv-nav-badge" aria-label={`${unread} unread messages`}>{unread > 99 ? "99+" : unread}</span>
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
  const [followed, setFollowed] = useState({});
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
    <div className="bg-[#0F1117] border border-white/[0.07] rounded-2xl p-5" data-testid="rail-suggested-people">
      <h3 className="text-white font-heading text-base tracking-tight mb-4 flex items-center gap-2"><Users size={16} className="text-[#0066FF]" /> People to follow</h3>
      <div className="flex flex-col gap-3">
        {visible.map((p) => (
          <div key={p.id} className="flex items-center gap-2" data-testid={`suggested-user-${p.id}`}>
            <Link to={`/u/${p.username}`} className="shrink-0">
              <Avatar src={p.avatar_url} name={p.username} size={38} />
            </Link>
            <Link to={`/u/${p.username}`} className="flex-1 min-w-0">
              <p className="text-[13px] font-semibold text-[#FFFFFF] truncate hover:underline">{p.display_name}</p>
              <p className="text-[11px] text-[#6B7280] truncate">{p.followers} follower{p.followers === 1 ? "" : "s"} · {p.posts} post{p.posts === 1 ? "" : "s"}</p>
            </Link>
            <button data-testid={`suggested-follow-${p.id}`} onClick={() => follow(p)} disabled={busy[p.id]} className="shrink-0 flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#0066FF] hover:bg-[#0055CC] disabled:opacity-50 text-white text-xs font-semibold transition-colors">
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
      <div className="bg-[#0F1117] border border-white/[0.07] rounded-2xl p-5">
        <h3 className="text-white font-heading text-base tracking-tight mb-4 flex items-center gap-2"><Flame size={16} className="text-[#FF2A5F]" /> Trending kinks</h3>
        <div className="flex flex-wrap gap-2">
          {tags.length === 0 && <span className="text-[#6B7280] text-sm">Nothing trending yet.</span>}
          {tags.map((t) => (
            <Link key={t.tag} to={`/explore?tag=${encodeURIComponent(t.tag)}`} data-testid={`rail-tag-${t.tag}`} className="px-3 py-1.5 rounded-full bg-white/[0.04] border border-white/[0.07] text-[#F3F4F6] text-xs font-medium hover:bg-white/10 hover:border-[#0066FF]/40 transition-colors flex items-center gap-1">
              #{t.tag}<span className="text-[#6B7280]">{t.count}</span>
            </Link>
          ))}
        </div>
      </div>
      <div className="bg-[#0F1117] border border-white/[0.07] rounded-2xl overflow-hidden">
        <AdSlot />
      </div>
      <p className="px-2 text-[11px] text-[#6B7280] leading-relaxed">
        <Link to="/about" data-testid="rail-about-link" className="text-[#7fe9ff] hover:text-white transition-colors">KinkVault</Link> · a living archive of queer erotic history · 18+ only · all content is community-submitted.
      </p>
    </div>
  );
}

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
  const drawer = useRef(null);
  useEffect(() => { drawer.current?.close(); }, [loc.key]);
  const doLogout = async () => { await logout(); nav("/"); };
  return (
    <>
    <header data-testid="app-header" className="kv-header sticky top-0 z-50 safe-header flex items-center gap-3 px-3 sm:px-5">
      <div className="flex items-center gap-2 flex-1 min-w-0">
        <button data-testid="mobile-menu-btn" type="button" aria-label="Open navigation" aria-haspopup="dialog" aria-controls="community-menu" onClick={() => drawer.current?.showModal()} className="kv-icon-button lg:hidden"><Menu size={22} /></button>
        <Link to="/" data-testid="logo-home-link" className="group flex items-center gap-2 shrink-0">
          <span className="w-9 h-9 rounded-xl bg-[#0066FF] flex items-center justify-center shadow-[0_4px_16px_rgba(0,102,255,0.5)] transition-transform duration-200 group-hover:scale-105"><Flame size={19} className="text-white" fill="white" /></span>
          <span className="kv-wordmark">Kink<span className="text-[#0066FF]">Vault</span></span>
        </Link>
      </div>
      <div className="hidden sm:block max-w-[460px] w-full"><SearchBox variant="nav" /></div>
      <div className="flex items-center gap-1 sm:gap-2 flex-1 justify-end min-w-0">
        <Link to="/explore#archive-search" aria-label="Search the archive" className="kv-icon-button kv-mobile-search"><Search size={20} /></Link>
        {user && unread > 0 && <Link to="/chat" className="kv-icon-button kv-desktop-messages relative" aria-label={`Messages, ${unread} unread`}><MessageCircle size={20} /><span className="kv-nav-badge" aria-hidden="true">{unread > 99 ? "99+" : unread}</span></Link>}
        {user ? (
          <>
          <NotificationBell />
          <DropdownMenu>
            <DropdownMenuTrigger aria-label="Account menu" data-testid="account-menu-trigger" className="outline-none rounded-full focus:ring-2 focus:ring-[#0066FF]">
              <Avatar src={user.avatar_url} name={user.username} size={38} testid="account-avatar" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="bg-[#0F1117] border-white/10 text-[#F3F4F6] w-56 shadow-[0_12px_28px_rgba(0,0,0,0.6)]">
              <DropdownMenuItem asChild>
                <Link to={`/u/${user.username}`} data-testid="menu-profile" className="cursor-pointer focus:bg-white/[0.06]"><User size={16} className="mr-2" /> Your Profile</Link>
              </DropdownMenuItem>
              <DropdownMenuItem asChild>
                <Link to="/upload" data-testid="menu-upload" className="cursor-pointer focus:bg-white/[0.06]"><UploadIcon size={16} className="mr-2" /> Upload</Link>
              </DropdownMenuItem>
              <DropdownMenuItem asChild>
                <Link to="/import" data-testid="menu-import" className="cursor-pointer focus:bg-white/[0.06]"><Link2 size={16} className="mr-2" /> Import</Link>
              </DropdownMenuItem>
              <DropdownMenuItem asChild>
                <Link to="/import/seedr" data-testid="menu-seedr" className="cursor-pointer focus:bg-white/[0.06]"><Cloud size={16} className="mr-2" /> Seedr import</Link>
              </DropdownMenuItem>
              {(user.role === "admin" || user.role === "moderator") && (
                <DropdownMenuItem asChild>
                  <Link to="/admin" data-testid="menu-admin" className="cursor-pointer focus:bg-white/[0.06]"><Shield size={16} className="mr-2" /> {user.role === "admin" ? "Admin panel" : "Moderator"}</Link>
                </DropdownMenuItem>
              )}
              <DropdownMenuSeparator className="bg-white/10" />
              <DropdownMenuItem data-testid="menu-logout" onClick={doLogout} className="cursor-pointer focus:bg-white/[0.06] text-[#E60023]"><LogOut size={16} className="mr-2" /> Log out</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          </>
        ) : (
          <>
            <Link to="/login" data-testid="header-login" className="px-4 py-2 rounded-lg text-[#F3F4F6] font-semibold hover:bg-white/[0.06] transition-colors text-sm">Log in</Link>
            <Link to="/register" data-testid="header-join" className="px-4 py-2 rounded-lg bg-[#0066FF] hover:bg-[#0055CC] text-white font-semibold transition-colors text-sm">Join</Link>
          </>
        )}
      </div>
    </header>
    <dialog ref={drawer} id="community-menu" aria-labelledby="community-menu-title" className="kv-drawer" data-testid="mobile-drawer"
      onClick={(event) => { if (event.target === event.currentTarget) event.currentTarget.close(); }}>
      <div className="kv-drawer-inner">
        <div className="flex items-center justify-between px-4 py-2 border-b border-white/10">
          <h2 id="community-menu-title" className="kv-wordmark">KinkVault</h2>
          <button type="button" className="kv-icon-button" aria-label="Close navigation" onClick={() => drawer.current?.close()}><X size={22} /></button>
        </div>
        <LeftSidebar onNavigate={() => drawer.current?.close()} />
      </div>
    </dialog>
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
        <button data-testid="verify-dismiss" onClick={() => setDismissed(true)} className="text-[#6B7280] hover:text-white shrink-0" aria-label="Dismiss"><X size={16} /></button>
      </div>
    </div>
  );
}

export default function Layout({ children }) {
  const { user } = useAuth();
  return <CommunityLayout key={JSON.stringify(user?.id ?? null)} user={user}>{children}</CommunityLayout>;
}

function CommunityLayout({ children, user }) {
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
    <div className="kv-community min-h-screen">
      <a href="#main-content" className="kv-skip">Skip to content</a>
      <AnnouncementBar />
      <SiteTheme />
      <PushPrompt />
      <Header unread={unread} />
      <VerifyBanner />
      <div className="flex">
        <aside className="kv-desktop-sidebar hidden lg:block shrink-0 sticky safe-sticky-rail overflow-y-auto custom-scrollbar">
          <LeftSidebar />
        </aside>
        <main id="main-content" tabIndex={-1} className="relative z-[1] flex-1 min-w-0 pb-20 lg:pb-8 safe-main-pb">{children}</main>
      </div>
      <MobileBottomNav unread={unread} />
      <InstallPrompt />
    </div>
  );
}
