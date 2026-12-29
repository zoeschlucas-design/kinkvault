import { useEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import api, { avatarSrc } from "../lib/api";
import SearchBox from "./SearchBox";
import NotificationBell from "./NotificationBell";
import AnnouncementBar from "./AnnouncementBar";
import { SiteTheme } from "./SiteTheme";
import { PushPrompt, PushToggle } from "./PushControls";
import { ActivityToggle } from "./ActivityStatus";
import InstallPrompt from "./InstallPrompt";
import "./community.css";
import "./neon-vault.css";
import {
  Archive as ArchiveIcon, Home, Compass, MessageCircle, Flame, User, Shield, LogOut,
  Link2, Cloud, HardDrive, Users, Upload as UploadIcon, Menu, Search, UserPlus, Bookmark, MailWarning, X, Wand2, BookOpen, Sparkles, Network, Heart, ShieldCheck, Film,
} from "lucide-react";
import { toast } from "sonner";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./ui/dropdown-menu";

function Avatar({ src, name, size = 36, testid }) {
  if (src) return <img data-testid={testid} src={avatarSrc(src)} alt={name} style={{ width: size, height: size }} className="rounded-full object-cover bg-[#161922]" />;
  return (
    <div data-testid={testid} style={{ width: size, height: size }} className="rounded-full kv-avatar-fallback flex items-center justify-center font-semibold">
      {name?.[0]?.toUpperCase() || "?"}
    </div>
  );
}

function SidebarItem({ to, icon: Icon, label, testid, onClick }) {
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
      className={({ isActive }) => `kv-sidebar-link${queryMatch(isActive) ? " kv-sidebar-active" : ""}`}
    >
      <Icon size={18} aria-hidden="true" />
      <span>{label}</span>
    </NavLink>
  );
}

function NavSection({ label }) {
  return (
    <div className="kv-sidebar-section">
      <span className="kv-sidebar-label">{label}</span>
      <span className="h-px flex-1 bg-white/[0.06]" />
    </div>
  );
}

function LeftSidebar({ onNavigate }) {
  const { user } = useAuth();
  return (
    <nav aria-label="Community" className="kv-sidebar-nav flex flex-col gap-0.5 px-3 py-4">
      <Link to="/" className="kv-sidebar-brand" data-testid="sidebar-brand">
        <span className="kv-brand-mark" aria-hidden="true">K</span>
        <span className="min-w-0"><span className="kv-wordmark block">inkVault</span><span className="kv-sidebar-tagline block">Discover. Connect. Explore.</span></span>
      </Link>
      {user && (
        <Link
          to={`/u/${user.username}`}
          onClick={onNavigate}
          data-testid="sidebar-profile"
          className="flex items-center gap-3 px-2 py-2.5 mb-2 rounded-xl hover:bg-[#17243F] transition-colors"
        >
          <Avatar src={user.avatar_url} name={user.username} size={40} />
          <div className="min-w-0">
            <p className="text-white font-bold text-[15px] leading-tight truncate">{user.display_name || user.username}</p>
            <p className="kv-sidebar-profile-handle text-xs truncate">@{user.username}</p>
          </div>
        </Link>
      )}

      <NavSection label="Discover" />
      <SidebarItem to="/" icon={Home} label="Home" testid="sidebar-home" onClick={onNavigate} />
      <SidebarItem to="/explore" icon={Compass} label="Explore" testid="sidebar-explore" onClick={onNavigate} />
      {user && <SidebarItem to="/foryou" icon={Sparkles} label="For You" testid="sidebar-foryou" onClick={onNavigate} />}
      <SidebarItem to="/members" icon={Users} label="Members" testid="sidebar-members" onClick={onNavigate} />
      <SidebarItem to="/discover" icon={Wand2} label="AI Search" testid="sidebar-discover" onClick={onNavigate} />

      <NavSection label="Library" />
      <SidebarItem to="/archive" icon={ArchiveIcon} label="Browse media" testid="sidebar-archive" onClick={onNavigate} />
      <SidebarItem to="/concepts" icon={Network} label="Concepts" testid="sidebar-concepts" onClick={onNavigate} />
      <SidebarItem to="/studios" icon={Film} label="Studios" testid="sidebar-studios" onClick={onNavigate} />
      <SidebarItem to="/stories" icon={BookOpen} label="Stories" testid="sidebar-stories" onClick={onNavigate} />
      <SidebarItem to="/kink-history" icon={BookOpen} label="Queer Kink History" testid="sidebar-kink-history" onClick={onNavigate} />
      {user && <SidebarItem to="/saved" icon={Bookmark} label="Saved" testid="sidebar-saved" onClick={onNavigate} />}
      {user && <SidebarItem to="/explore?feed=following" icon={Users} label="Following" testid="sidebar-following" onClick={onNavigate} />}
      <SidebarItem to="/support" icon={Heart} label="Support KinkVault" testid="sidebar-support" onClick={onNavigate} />

      {user && <NavSection label="Create" />}
      {user && <SidebarItem to="/upload" icon={UploadIcon} label="Upload" testid="sidebar-upload" onClick={onNavigate} />}
      {user && <SidebarItem to="/import" icon={Link2} label="Import from URL" testid="sidebar-import" onClick={onNavigate} />}
      {user && <SidebarItem to="/import/seedr" icon={Cloud} label="Seedr import" testid="sidebar-seedr" onClick={onNavigate} />}
      {user && <SidebarItem to="/import?mode=drive" icon={HardDrive} label="Google Drive" testid="sidebar-drive" onClick={onNavigate} />}
      {user && <SidebarItem to="/chat" icon={MessageCircle} label="Messages" testid="sidebar-messages" onClick={onNavigate} />}

      {user && (user.role === "admin" || user.role === "moderator") && (
        <>
          <NavSection label="Management" />
          <SidebarItem to="/admin" icon={Shield} label={user.role === "admin" ? "Admin" : "Moderator"} testid="sidebar-admin" onClick={onNavigate} />
        </>
      )}

    </nav>
  );
}

const BOTTOM = [
  { to: "/", icon: Home, label: "Home", key: "home" },
  { to: "/explore", icon: Compass, label: "Explore", key: "explore" },
  { to: "/archive", icon: ArchiveIcon, label: "Archive", key: "archive" },
  { to: "/discover", icon: Sparkles, label: "AI Search", key: "ksi", center: true },
  { to: "/upload", icon: UploadIcon, label: "Uploads", key: "upload", auth: true },
  { to: "/chat", icon: MessageCircle, label: "Messages", key: "chat", auth: true, badge: true },
];

// While a text field is focused or the on-screen keyboard is open, flag <html> so CSS can hide the
// floating bottom pill (it would otherwise ride up with the keyboard). Restored on blur.
const TEXT_TYPES = /^(text|search|email|url|tel|password|number|date|datetime-local|month|time|week)?$/i;
function isTextField(el) {
  if (!el || el.nodeType !== 1) return false;
  if (el.isContentEditable) return true;
  const tag = el.tagName;
  if (tag === "TEXTAREA") return !el.readOnly;
  return tag === "INPUT" && TEXT_TYPES.test(el.getAttribute("type") || "") && !el.readOnly;
}
function useKeyboardNavGuard() {
  useEffect(() => {
    const root = document.documentElement;
    const vv = window.visualViewport;
    let timer = 0;
    const sync = () => {
      const typing = isTextField(document.activeElement);
      const keyboard = !!vv && window.innerHeight - vv.height > 120;
      root.toggleAttribute("data-kv-typing", typing || keyboard);
      root.toggleAttribute("data-kv-keyboard", keyboard);
      window.dispatchEvent(new Event("kv-keyboard"));
    };
    const onFocusIn = () => { clearTimeout(timer); sync(); };
    const onFocusOut = () => { clearTimeout(timer); timer = setTimeout(sync, 60); };  // focus may hop to another field
    document.addEventListener("focusin", onFocusIn);
    document.addEventListener("focusout", onFocusOut);
    vv?.addEventListener("resize", sync);
    sync();
    return () => {
      clearTimeout(timer);
      document.removeEventListener("focusin", onFocusIn);
      document.removeEventListener("focusout", onFocusOut);
      vv?.removeEventListener("resize", sync);
      root.removeAttribute("data-kv-typing");
      root.removeAttribute("data-kv-keyboard");
    };
  }, []);
}

function MobileBottomNav({ unread }) {
  const { user } = useAuth();
  const loc = useLocation();
  const nav = useNavigate();
  // Seven equal navigation slots keep AI Search centered; profile remains in the account menu.
  const items = BOTTOM;
  return (
    <nav data-testid="mobile-bottom-nav" aria-label="Quick navigation" className="kv-mobile-nav">
      {items.map((it) => {
        const active = it.to === "/" ? loc.pathname === "/" : loc.pathname.startsWith(it.to.split("?")[0]) && it.to !== "/";
        const go = (e) => { if (it.auth && !user) { e.preventDefault(); nav("/login"); } };
        return (
          <Link key={it.key} to={it.to} onClick={go} data-testid={`bottom-nav-${it.key}`}
            aria-current={active ? "page" : undefined} className={`kv-nav-shortcut${it.center ? " kv-nav-create" : ""}${it.extra ? " kv-nav-profile" : ""}`}>
            {it.center ? <span className="kv-ksi-mark" aria-hidden="true">K</span> : <it.icon size={20} aria-hidden="true" />}
            <span className={it.center ? "sr-only" : ""}>{it.label}</span>
            {it.badge && unread > 0 && (
              <span className="kv-nav-badge" aria-label={`${unread} unread messages`}>{unread > 99 ? "99+" : unread}</span>
            )}
          </Link>
        );
      })}
      <button type="button" className="kv-nav-shortcut" onClick={() => document.getElementById("community-menu")?.showModal()} aria-label="More navigation"><Menu size={20}/><span>More</span></button>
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
    <div className="kv-rail-panel" data-testid="rail-suggested-people">
      <h3 className="text-white font-heading text-base tracking-tight mb-4 flex items-center gap-2"><Users size={16} className="text-[#A9D3FF]" /> People to follow</h3>
      <div className="flex flex-col gap-3">
        {visible.map((p) => (
          <div key={p.id} className="flex items-center gap-2" data-testid={`suggested-user-${p.id}`}>
            <Link to={`/u/${p.username}`} className="shrink-0">
              <Avatar src={p.avatar_url} name={p.username} size={38} />
            </Link>
            <Link to={`/u/${p.username}`} className="flex-1 min-w-0">
              <p className="text-[13px] font-semibold text-[#EEF3FC] truncate hover:underline">{p.display_name}</p>
              <p className="text-xs text-[#8FA0BD] truncate">{p.followers} follower{p.followers === 1 ? "" : "s"} · {p.posts} post{p.posts === 1 ? "" : "s"}</p>
            </Link>
            <button data-testid={`suggested-follow-${p.id}`} onClick={() => follow(p)} disabled={busy[p.id]} className="shrink-0 flex items-center gap-1 px-3 min-h-[36px] rounded-full bg-[#0066FF] hover:bg-[#0052D6] disabled:opacity-50 text-white text-xs font-semibold transition-colors">
              <UserPlus size={13} /> Follow
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}

const PRIVACY_FACTS = [
  "Drafts stay private until you publish.",
  "Saved for later is visible only to you.",
  "You choose whether your activity status shows.",
  "18+ confirmation on your first visit.",
];

export function PrivacyCallout() {
  return (
    <section className="kv-callout" aria-labelledby="privacy-callout-title" data-testid="privacy-callout">
      <p className="kv-overline">Privacy by Design</p>
      <h2 id="privacy-callout-title" className="mt-1">Your archive, your <em className="kv-accent">terms</em></h2>
      <ul className="kv-callout-list">
        {PRIVACY_FACTS.map((fact) => <li key={fact}><ShieldCheck size={16} aria-hidden="true" /><span>{fact}</span></li>)}
      </ul>
    </section>
  );
}

// Re-uses the two real privacy controls (activity status and phone alerts); no new settings.
export function PrivacyPanel() {
  const { user, setUser } = useAuth();
  if (!user) return null;
  return (
    <section className="kv-rail-panel kv-privacy-panel" aria-labelledby="privacy-panel-title" data-testid="rail-privacy">
      <h3 id="privacy-panel-title" className="text-white"><ShieldCheck size={16} className="text-[#A9D3FF]" aria-hidden="true" /> Your privacy</h3>
      <ActivityToggle user={user} setUser={setUser} />
      <PushToggle />
      <Link to="/settings" data-testid="rail-privacy-settings" className="kv-rail-link inline-flex items-center min-h-[44px] text-sm font-semibold">All privacy settings</Link>
    </section>
  );
}

export function RightRail() {
  const [tags, setTags] = useState([]);
  useEffect(() => {
    api.get("/tags/popular", { params: { limit: 14 } }).then(({ data }) => setTags(data)).catch(() => {});
  }, []);
  return (
    <div className="flex flex-col gap-4 py-4">
      <PrivacyPanel />
      <SuggestedPeople />
      <div className="kv-rail-panel">
        <h3 className="text-white font-heading text-base tracking-tight mb-4 flex items-center gap-2"><Flame size={16} className="text-[#A9D3FF]" /> Trending kinks</h3>
        <div className="flex flex-wrap gap-2">
          {tags.length === 0 && <span className="text-[#8FA0BD] text-sm">Nothing trending yet.</span>}
          {tags.map((t) => (
            <Link key={t.tag} to={`/explore?tag=${encodeURIComponent(t.tag)}`} data-testid={`rail-tag-${t.tag}`} className="kv-chip">
              #{t.tag}<span className="kv-chip-count">{t.count}</span>
            </Link>
          ))}
        </div>
      </div>
      <div className="kv-rail-panel overflow-hidden">
        <AdSlot />
      </div>
      <p className="px-2 text-xs text-[#8FA0BD] leading-relaxed">
        <Link to="/about" data-testid="rail-about-link" className="kv-rail-link">KinkVault</Link> · a living archive of queer erotic history · 18+ only · all content is community-submitted.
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
        <Link to="/" data-testid="logo-home-link" className="group flex items-center gap-2 shrink-0 lg:hidden">
          <span className="kv-brand-mark" aria-hidden="true">K</span>
          <span className="kv-wordmark">inkVault</span>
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
            <DropdownMenuTrigger aria-label="Account menu" data-testid="account-menu-trigger" className="outline-none rounded-full focus:ring-2 focus:ring-[#8CC4FF]">
              <Avatar src={user.avatar_url} name={user.username} size={38} testid="account-avatar" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="kv-sheet border-white/10 text-[#EEF3FC] w-56">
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
              <DropdownMenuItem data-testid="menu-logout" onClick={doLogout} className="cursor-pointer focus:bg-white/[0.06] text-[#FF7B97]"><LogOut size={16} className="mr-2" /> Log out</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          </>
        ) : (
          <>
            <Link to="/login" data-testid="header-login" className="kv-button">Log in</Link>
            <Link to="/register" data-testid="header-join" className="kv-button kv-button-primary">Join</Link>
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
  const { user } = useAuth();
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
    <div data-testid="verify-banner" className="bg-[rgb(0_102_255_/_0.10)] border-b border-[rgb(106_168_255_/_0.30)]">
      <div className="max-w-[1600px] mx-auto px-4 py-2.5 flex items-center gap-3 text-sm">
        <MailWarning size={17} className="text-[var(--kv-link)] shrink-0" />
        <span className="text-[#E4E6EB] flex-1 min-w-0">Confirm your email to secure your account.</span>
        <button data-testid="verify-resend" onClick={resend} disabled={sending} className="text-[var(--kv-link)] hover:text-white font-semibold whitespace-nowrap disabled:opacity-50">
          {sending ? "Sending…" : "Resend link"}
        </button>
        <button data-testid="verify-dismiss" onClick={() => setDismissed(true)} className="text-[#6B7280] hover:text-white shrink-0" aria-label="Dismiss"><X size={16} /></button>
      </div>
    </div>
  );
}

export default function Layout({ children }) {
  const { user } = useAuth();
  const [personal,setPersonal]=useState({});
  const [allowMinimal,setAllowMinimal]=useState(false);
  useEffect(()=>{let active=true;api.get("/experimental-display").then(({data})=>{if(active)setAllowMinimal(data.minimal_home===true)}).catch(()=>{});if(user?.id)api.get("/me/display-preferences").then(({data})=>{if(active){setPersonal(data && typeof data === "object" ? data : {});try{localStorage.setItem("kv-personal:"+user.id,JSON.stringify(data))}catch{}}}).catch(()=>{});return()=>{active=false}},[user?.id]);
  useEffect(()=>{const read=()=>{try{setPersonal(user?.id?(JSON.parse(localStorage.getItem("kv-personal:"+user.id)||"{}")||{}):{})}catch{setPersonal({})}};read();window.addEventListener("kv-personal-change",read);return ()=>window.removeEventListener("kv-personal-change",read)},[user?.id]);
  return <CommunityLayout key={JSON.stringify(user?.id ?? null)} user={user} personal={personal} allowMinimal={allowMinimal}>{children}</CommunityLayout>;
}

function CommunityLayout({ children, user, personal = {}, allowMinimal = false }) {
  useKeyboardNavGuard();
  const [unread, setUnread] = useState(0);
  const mockLoc = useLocation();
  useEffect(() => {
    if (!user) { setUnread(0); return; }
    let alive = true;
    let pending = false;
    const controller = new AbortController();
    const poll = async () => {
      if (document.hidden || pending) return;
      pending = true;
      try { const {data} = await api.get("/conversations-unread/count", {signal:controller.signal}); if (alive) setUnread(data.unread || 0); }
      catch {} finally { pending = false; }
    };
    poll();
    const t = setInterval(poll, 45000);
    document.addEventListener("visibilitychange", poll);
    return () => { alive = false; controller.abort(); clearInterval(t); document.removeEventListener("visibilitychange", poll); };
    // Restart polling only when the signed-in account changes, not on every user object refresh.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id]);

  const mockPath = mockLoc.pathname.replace(/\/+$/, "") || "/";
  const mockPage = { "/": "home", "/explore": "explore", "/archive": "archive", "/chat": "chat", "/studios": "studios", "/saved": "saved", "/upload": "upload", "/settings": "settings", "/foryou": "foryou", "/members": "members", "/login": "auth", "/register": "auth" }[mockPath] || (mockPath.startsWith("/u/") ? "profile" : mockPath.startsWith("/media/") ? "media" : undefined);
  return (
    <div data-mock={mockPage} data-kv-chat={mockPath === "/chat" ? "list" : mockPath.startsWith("/chat/") ? "thread" : undefined} className={"kv-community min-h-screen"+(user?.id&&personal.compact?" kv-personal-compact":"")+(user?.id&&personal.reduceMotion?" kv-personal-motion":"")+(user?.id&&allowMinimal&&personal.hideFeatured?" kv-personal-minimal":"")}>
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
      <div className="kv-bottom-nav-strip" aria-hidden="true" data-testid="bottom-nav-strip" />
      <MobileBottomNav unread={unread} />
      <InstallPrompt />
    </div>
  );
}
