import { useEffect, useState, useRef } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import api, { avatarSrc, mediaSrc, formatApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { OnlineDot } from "../components/OnlineDot";
import { ConnectionsModal } from "../components/ConnectionsModal";
import { PushToggle } from "../components/PushControls";
import { CoverControls } from "../components/CoverControls";
import { ProfileSongPlayer, ProfileSongEditor } from "../components/ProfileSong";
import { ActiveText, ActivityToggle } from "../components/ActivityStatus";
import MediaCard from "../components/MediaCard";
import { useFeedCache, readFeedCache, restoreScroll } from "../hooks/useFeedCache";
import { Loader2, UserPlus, UserCheck, Pencil, Check, X, Camera, Download, Shield, Grid3x3, UserSquare, MessageCircle, Repeat2, Archive, Bookmark, Lock, Settings as SettingsIcon, ShieldCheck, ChevronDown } from "lucide-react";
import { toast } from "sonner";
import { VerifiedBadge } from "../components/VerifiedBadge";
import { DonorBadge } from "../components/DonorBadge";
import { VerificationRequest } from "../components/VerificationRequest";

const ALERT_LABELS = { on: "Alerts on", off: "Alerts off", denied: "Alerts blocked", "needs-install": "Alerts need Home Screen" };

// Compact disclosure for the two existing privacy controls (activity status, phone alerts).
// Collapsed by default; the toggles inside are unchanged.
function ProfilePrivacy({ user, setUser }) {
  const [open, setOpen] = useState(false);
  const [alerts, setAlerts] = useState("loading");
  const activityOn = user?.show_activity !== false;
  const parts = [`Activity ${activityOn ? "on" : "off"}`];
  if (ALERT_LABELS[alerts]) parts.push(ALERT_LABELS[alerts]);
  return (
    <section className="kv-rail-panel kv-privacy-panel kv-privacy-disclosure w-full max-w-md order-last" aria-labelledby="profile-privacy-title" data-open={open ? "true" : "false"} data-testid="profile-privacy">
      <button type="button" className="kv-privacy-disclosure-toggle" aria-expanded={open} aria-controls="profile-privacy-body" onClick={() => setOpen((o) => !o)} data-testid="profile-privacy-toggle">
        <ShieldCheck size={16} className="text-[#A9D3FF] shrink-0" aria-hidden="true" />
        <span id="profile-privacy-title" className="kv-privacy-disclosure-label">Privacy</span>
        <span className="kv-privacy-disclosure-summary" data-testid="profile-privacy-summary">{parts.join(" · ")}</span>
        <ChevronDown size={16} className="kv-privacy-disclosure-chevron shrink-0" aria-hidden="true" />
      </button>
      <div id="profile-privacy-body" className="kv-privacy-disclosure-body" hidden={!open}>
        <ActivityToggle user={user} setUser={setUser} />
        <PushToggle onStatus={setAlerts} />
      </div>
    </section>
  );
}

export default function Profile() {
  const { username } = useParams();
  const { user, setUser } = useAuth();
  const scope = JSON.stringify([user?.id, username]);
  return <ProfileContent key={scope} username={username} user={user} setUser={setUser} />;
}

function ProfileContent({ username, user, setUser }) {
  const nav = useNavigate();
  const cacheKey = `profile:${user?.id || "guest"}:${username}`;
  const [profile, setProfile] = useState(null);
  const [connKind, setConnKind] = useState(null);
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [profileError, setProfileError] = useState(null);
  const [postsStatus, setPostsStatus] = useState("loading");
  const [attempt, setAttempt] = useState(0);
  const retry = () => setAttempt((value) => value + 1);
  const [editing, setEditing] = useState(false);
  const [displayName, setDisplayName] = useState("");
  const [uname, setUname] = useState("");
  const [bio, setBio] = useState("");
  const [saving, setSaving] = useState(false);
  const [uploadingAvatar, setUploadingAvatar] = useState(false);
  const avatarRef = useRef();
  const restored = useRef(false);
  const [tab, setTab] = useState("posts");
  const [tagged, setTagged] = useState(null);
  const [reblogs, setReblogs] = useState(null);
  const [bookmarks, setBookmarks] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    restored.current = false;
    setTab("posts");
    setTagged(null);
    setReblogs(null);
    setBookmarks(null);
    setProfile(null);
    setLoading(true);
    setProfileError(null);
    setPostsStatus("loading");
    setItems([]);
    const load = async () => {
      try {
        const { data } = await api.get(`/users/${username}`, { signal });
        if (signal.aborted) return;
        setProfile(data);
        setDisplayName(data.display_name || "");
        setUname(data.username || "");
        setBio(data.bio || "");
        setLoading(false);
        if (data.restricted) {
          setPostsStatus("restricted");
          return;
        }
      } catch (error) {
        if (signal.aborted) return;
        setProfileError(error.response?.status === 404 ? "missing" : "unavailable");
        setLoading(false);
        return;
      }
      try {
        const { data } = await api.get("/media", { params: { author: username, limit: 60 }, signal });
        if (signal.aborted) return;
        setItems(data);
        setPostsStatus("ready");
      } catch {
        if (!signal.aborted) setPostsStatus("unavailable");
      }
    };
    load();
    return () => controller.abort();
  }, [username, user?.id, attempt]);
  useEffect(() => {
    if (tab !== "tagged" || tagged) return;
    api.get("/media", { params: { tagged: username, limit: 60 } }).then(({ data }) => setTagged(data)).catch(() => setTagged([]));
  }, [tab, tagged, username]);
  useEffect(() => {
    if (tab !== "reblogs" || reblogs) return;
    api.get(`/users/${username}/reblogs`).then(({ data }) => setReblogs(data)).catch(() => setReblogs([]));
  }, [tab, reblogs, username]);
  useEffect(() => {
    if (tab !== "bookmarks" || bookmarks) return;
    api.get("/saved").then(({ data }) => setBookmarks(data)).catch(() => setBookmarks([]));
  }, [tab, bookmarks]);
  const extra = { tagged, reblogs, bookmarks };
  const shown = tab === "posts" ? items : (extra[tab] || []);
  const EMPTY = { posts: "No posts yet", tagged: "No tagged posts yet", reblogs: "No reblogs yet", bookmarks: "Nothing bookmarked yet — tap the bookmark on any post" };
  useEffect(() => {
    if (!restored.current && !loading && items.length) {
      const c = readFeedCache(cacheKey);
      if (c?.scrollY) restoreScroll(c.scrollY);
      restored.current = true;
    }
  }, [loading, items.length, cacheKey]);
  useFeedCache(cacheKey, null);

  const follow = async () => {
    if (!user) return;
    const { data } = await api.post(`/users/${profile.id}/follow`);
    setProfile((p) => ({ ...p, is_following: data.following, followers: data.followers }));
    if (profile.restricted === "followers" && data.following) retry();
  };

  const [opening, setOpening] = useState(false);
  const message = async () => {
    setOpening(true);
    try {
      const { data } = await api.post("/conversations", { type: "dm", member_ids: [profile.id] });
      nav(`/chat/${data.id}`);
    } catch (e) { toast.error(formatApiError(e.response?.data?.detail)); }
    finally { setOpening(false); }
  };

  const saveProfile = async () => {
    setSaving(true);
    try {
      const { data } = await api.put("/auth/profile", { display_name: displayName, bio, username: uname });
      setUser(data.user);
      setEditing(false);
      toast.success("Profile updated");
      if (data.user.username !== username) {
        nav(`/u/${data.user.username}`, { replace: true });
      } else {
        setProfile((p) => ({ ...p, display_name: data.user.display_name, bio: data.user.bio }));
      }
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Update failed");
    } finally {
      setSaving(false);
    }
  };

  const uploadAvatar = async (file) => {
    if (!file) return;
    if (!file.type.startsWith("image")) return toast.error("Avatar must be an image");
    setUploadingAvatar(true);
    const fd = new FormData();
    fd.append("file", file);
    try {
      const { data } = await api.post("/auth/avatar", fd, { headers: { "Content-Type": "multipart/form-data" } });
      setUser(data.user);
      setProfile((p) => ({ ...p, avatar_url: data.avatar_url }));
      toast.success("Avatar updated");
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Upload failed");
    } finally {
      setUploadingAvatar(false);
    }
  };

  if (loading) return <div className="flex justify-center py-32"><Loader2 className="animate-spin text-[#0066FF]" size={32} /></div>;
  if (profileError === "missing") return <div className="text-center py-32 font-heading text-3xl text-[#2A2A2E]">User not found</div>;
  if (!profile) return <div className="text-center py-32" role="status">Couldn’t load this profile. <button type="button" className="underline" onClick={retry}>Try again</button></div>;

  const isMe = user && user.id === profile.id;
  const bannerItem = items.find((i) => i.thumb_url || i.url);
  const bannerSrc = bannerItem ? mediaSrc(bannerItem.thumb_url || bannerItem.url) : null;

  return (
    <div className="kv-profile">
      <div className="kv-profile-cover relative overflow-hidden" data-testid="profile-banner">
        {profile.cover_url ? (
          <img data-testid="profile-cover-img" src={avatarSrc(profile.cover_url)} alt="" className="absolute inset-0 w-full h-full object-cover" />
        ) : bannerSrc ? (
          <img src={bannerSrc} alt="" className="absolute inset-0 w-full h-full object-cover scale-110 blur-[2px] opacity-60" />
        ) : (
          <div className="absolute inset-0 kv-profile-default-cover" />
        )}
        <div className="absolute inset-0 kv-profile-cover-fade" />
        {isMe && <CoverControls profile={profile} setProfile={setProfile} setUser={setUser} />}
        {profile.profile_song && <ProfileSongPlayer key={profile.profile_song.url} song={profile.profile_song} />}
      </div>

      <div className="kv-profile-intro relative z-10">
        <div className="kv-profile-identity">
          <div className="relative shrink-0">
            {profile.avatar_url ? (
              <img data-testid="profile-avatar" src={avatarSrc(profile.avatar_url)} alt={profile.username} className="kv-profile-avatar object-cover" />
            ) : (
              <div data-testid="profile-avatar" className="kv-profile-avatar kv-avatar-fallback flex items-center justify-center">{profile.username[0].toUpperCase()}</div>
            )}
            <OnlineDot username={profile.username} size={20} className="-bottom-1 -right-1 ring-4 ring-[#08090C]" />
            {isMe && editing && (
              <>
                <button data-testid="avatar-upload-btn" onClick={() => avatarRef.current?.click()} disabled={uploadingAvatar} className="absolute inset-0 rounded-2xl bg-black/70 flex items-center justify-center text-white hover:bg-black/85 transition-colors">
                  {uploadingAvatar ? <Loader2 size={22} className="animate-spin" /> : <Camera size={22} />}
                </button>
                <input ref={avatarRef} type="file" accept="image/*" className="hidden" data-testid="avatar-file-input" onChange={(e) => uploadAvatar(e.target.files[0])} />
              </>
            )}
          </div>

          <div className="flex-1 w-full pb-1">
            {editing ? (
              <div className="space-y-2 max-w-md">
                <input value={displayName} onChange={(e) => setDisplayName(e.target.value)} data-testid="edit-displayname" placeholder="Display name" className="w-full bg-[#161922] border border-white/10 text-white text-2xl font-heading px-3 py-1.5 focus:outline-none focus:border-[#0066FF] rounded-xl" />
                <div className="relative">
                  <span className="absolute left-3 top-1/2 -translate-y-1/2 text-[#0066FF] font-mono text-sm">@</span>
                  <input value={uname} onChange={(e) => setUname(e.target.value)} data-testid="edit-username" placeholder="username" className="w-full bg-[#161922] border border-white/10 text-white font-mono text-sm pl-7 pr-3 py-2 focus:outline-none focus:border-[#0066FF] rounded-xl" />
                </div>
              </div>
            ) : (
              <>
                <h1 data-testid="profile-name" className="kv-profile-name">{profile.display_name}<VerifiedBadge show={profile.verified} size={26} testId="profile-verified-badge" /><DonorBadge tier={profile.donor_tier} size={24} testId="profile-donor-badge" /></h1>
                <p className="kv-profile-handle mt-1.5">@{profile.username}<ActiveText username={profile.username} /></p>
              </>
            )}
            {editing ? (
              <textarea value={bio} onChange={(e) => setBio(e.target.value)} data-testid="edit-bio" rows={2} placeholder="Bio" className="mt-2 w-full max-w-md bg-[#161922] border border-white/10 text-white text-sm px-3 py-2 focus:outline-none focus:border-[#0066FF] rounded-xl resize-none" />
            ) : profile.bio ? (
              <p className="text-[#9CA3AF] text-sm mt-3 max-w-md leading-relaxed">{profile.bio}</p>
            ) : null}
            <div className="kv-profile-stats">
              <span className="text-white font-semibold">{profile.media_count ?? "—"} <span className="text-[#6B7280] font-normal">Uploads</span></span>
              <button data-testid="followers-btn" onClick={() => setConnKind("followers")} className="text-white font-semibold hover:text-[var(--kv-link)] transition-colors">{profile.followers} <span className="text-[#6B7280] font-normal">Followers</span></button>
              <button data-testid="following-btn" onClick={() => setConnKind("following")} className="text-white font-semibold hover:text-[var(--kv-link)] transition-colors">{profile.following} <span className="text-[#6B7280] font-normal">Following</span></button>
              <ConnectionsModal userId={profile.id} kind={connKind} onClose={() => setConnKind(null)} />
            </div>
          </div>

          <div className="flex flex-wrap gap-2 pb-1">
            {isMe ? (
              editing ? (
                <>
                  <button data-testid="save-profile-btn" onClick={saveProfile} disabled={saving} className="flex items-center gap-2 bg-[#0066FF] text-white font-semibold text-sm px-5 py-2.5 rounded-lg hover:bg-[#0055CC] transition-colors disabled:opacity-50">{saving ? <Loader2 size={15} className="animate-spin" /> : <Check size={15} />} Save</button>
                  <button data-testid="cancel-profile-btn" onClick={() => { setEditing(false); setDisplayName(profile.display_name); setUname(profile.username); setBio(profile.bio || ""); }} className="flex items-center gap-2 border border-white/10 text-[#9CA3AF] font-semibold text-sm px-4 py-2.5 rounded-lg hover:text-white transition-colors"><X size={15} /></button>
                </>
              ) : (
                <>
                  <button data-testid="edit-profile-btn" onClick={() => setEditing(true)} className="flex items-center gap-2 border border-white/10 text-white font-semibold text-sm px-5 py-2.5 rounded-lg hover:border-[#0066FF] transition-colors"><Pencil size={14} /> Edit</button>
                  <Link to="/settings" data-testid="profile-settings-link" className="flex items-center gap-2 border border-white/10 text-white font-semibold text-sm px-4 py-2.5 rounded-lg hover:border-[#0066FF] transition-colors"><SettingsIcon size={14} /> Settings</Link>
                  <Link to="/import" data-testid="profile-import-link" className="flex items-center gap-2 border border-[#0066FF]/40 text-[#93c5fd] font-semibold text-sm px-4 py-2.5 rounded-lg hover:bg-[#0066FF]/10 hover:border-[#0066FF] transition-colors"><Download size={14} /> Import</Link>
                  {!profile.verified && <VerificationRequest />}
                  <ProfilePrivacy user={user} setUser={setUser} />
                  <ProfileSongEditor song={profile.profile_song} onChange={(profile_song) => setProfile((p) => ({ ...p, profile_song }))} />
                  {(user.role === "admin" || user.role === "moderator") && (
                    <Link to="/admin" data-testid="profile-admin-link" className="flex items-center gap-2 border border-white/10 text-[#9CA3AF] font-semibold text-sm px-4 py-2.5 rounded-lg hover:text-white hover:border-[#0066FF] transition-colors"><Shield size={14} /> {user.role === "admin" ? "Admin" : "Mod"}</Link>
                  )}
                </>
              )
            ) : user ? (
              <div className="flex items-center gap-2">
                <button data-testid="follow-btn" onClick={follow} className={`flex items-center gap-2 font-semibold text-sm px-5 py-2.5 rounded-lg transition-colors border ${profile.is_following ? "border-white/10 text-white hover:border-[#0066FF]" : "bg-[#0066FF] border-[#0066FF] text-white hover:bg-[#0055CC]"}`}>
                  {profile.is_following ? <><UserCheck size={15} /> Following</> : <><UserPlus size={15} /> Follow</>}
                </button>
                <button data-testid="message-btn" onClick={message} disabled={opening} className="flex items-center gap-2 font-semibold text-sm px-5 py-2.5 rounded-lg border border-white/10 text-white hover:border-[#0066FF] transition-colors disabled:opacity-50">
                  {opening ? <Loader2 size={15} className="animate-spin" /> : <MessageCircle size={15} />} Message
                </button>
              </div>
            ) : null}
          </div>
        </div>
      </div>

      {postsStatus === "restricted" ? (
        <div className="kv-profile-gallery">
          <p data-testid="profile-restricted" className="kv-state flex flex-col items-center gap-2">
            <Lock size={22} />
            {profile.restricted === "followers"
              ? (user ? "Only followers can see this member's posts. Follow to see them." : "Only followers can see this member's posts. Sign in and follow to see them.")
              : "Only signed-in members can see this profile. Sign in to see posts."}
            {!user && <Link to="/login" className="underline">Sign in</Link>}
          </p>
        </div>
      ) : (
      <div className="kv-profile-gallery">
        <div className="kv-profile-tabs" data-testid="profile-tabs" role="tablist">
          {[["posts", "Posts", Grid3x3], ["reblogs", "Reblogs", Repeat2], ["tagged", "Tagged", UserSquare], ["archive", "Archive", Archive], ...(isMe ? [["bookmarks", "Bookmarks", Bookmark], ["history", "History", Archive], ["collections", "Collections", Bookmark], ["achievements", "Achievements", Grid3x3], ["recap", "Recap", Archive], ["preferences", "Settings", Grid3x3]] : [])].map(([k, label, Ic]) => (
            <button key={k} role="tab" aria-selected={tab === k} data-testid={`profile-tab-${k}`} onClick={() => (k === "archive" ? nav(`/archive?user=${profile.username}`) : setTab(k))}
              className={`flex-1 sm:flex-none sm:px-4 min-w-0 flex items-center justify-center gap-1.5 sm:gap-2 pb-3 -mb-px border-b-2 text-[12px] sm:text-sm font-semibold transition-colors ${tab === k ? "border-[#0066FF] text-white" : "border-transparent text-[#8A8D91] hover:text-white"}`}>
              <Ic size={16} className="hidden sm:block shrink-0" /> <span className="truncate">{label}</span>
            </button>
          ))}
        </div>
        {tab === "preferences" && isMe ? <PersonalPreferences userId={user.id}/> : tab === "recap" && isMe ? <MemberRecap userId={user.id} username={username}/> : tab === "achievements" && isMe ? <MemberMilestones count={profile.media_count}/> : tab === "collections" && isMe ? <PersonalCollections userId={user.id}/> : tab === "history" && isMe ? <PrivateHistory userId={user.id}/> : tab !== "posts" && extra[tab] === null ? (
          <div className="flex justify-center py-20"><Loader2 className="animate-spin text-[#0066FF]" size={22} /></div>
        ) : tab === "posts" && postsStatus === "loading" ? (
          <div role="status" aria-label="Loading posts" className="flex justify-center py-20"><Loader2 className="animate-spin text-[#0066FF]" size={24} /></div>
        ) : tab === "posts" && postsStatus === "unavailable" ? (
          <p role="status" className="text-center py-20">Couldn’t load posts. <button type="button" className="underline" onClick={retry}>Try again</button></p>
        ) : shown.length === 0 ? (
          <p data-testid={`profile-empty-${tab}`} className="kv-state">{EMPTY[tab]}</p>
        ) : (
          <div className="aurora-media-grid" data-testid={tab === "posts" ? "profile-media-grid" : `profile-${tab}-grid`}>
            {shown.map((item, i) => <MediaCard key={item.id} item={item} index={i} />)}
          </div>
        )}
      </div>
      )}
    </div>
  );
}

function PrivateHistory({userId}) {
  const key="kv-history:"+userId;
  const [enabled,setEnabled]=useState(false);
  const [entries,setEntries]=useState([]);
  const [busy,setBusy]=useState(true);
  const [error,setError]=useState("");
  const reload=async()=>{setBusy(true);try{const {data}=await api.get("/me/viewing-history");setEnabled(data.enabled);setEntries(data.entries||[]);setError("")}catch{setError("Unable to load account history.")}finally{setBusy(false)}};
  useEffect(()=>{reload()},[userId]);
  const change=async clear=>{setBusy(true);try{if(clear)await api.delete("/me/viewing-history");else await api.put("/me/viewing-history",{enabled:!enabled});try{localStorage.removeItem(key);localStorage.removeItem(key+":enabled")}catch{}await reload()}catch{setError("Unable to change history settings.")}finally{setBusy(false)}};
  return <section className="aurora-history"><h2>Viewing history</h2><p>Optional account-private history of public media, synchronized across devices. Turning it off or clearing it deletes recorded account history. Existing browser history is not imported.</p><div className="kv-actions"><button type="button" className="kv-button" disabled={busy} onClick={()=>change(false)}>{enabled?"Turn off and delete history":"Enable synced history"}</button><button type="button" className="kv-button" disabled={busy} onClick={()=>change(true)}>Clear and disable history</button></div>{error&&<p role="alert">{error}</p>}{entries.length===0?<p>No recorded visits.</p>:entries.map(e=><Link className="kv-button" key={e.id} to={"/media/"+encodeURIComponent(e.id)}>Open media · {new Date(e.at).toLocaleString()}</Link>)}</section>;
}

function PersonalCollections({userId}) {
  const key="kv-collections:"+userId;
  const [rows,setRows]=useState(()=>{try{return JSON.parse(localStorage.getItem(key)||"[]")}catch{return []}});
  const [selected,setSelected]=useState(null);
  const [revision,setRevision]=useState(null);
  const [syncBusy,setSyncBusy]=useState(false);
  const reload=async()=>{try{const {data}=await api.get("/me/collections");setRows(data.rows);setRevision(data.revision);setError("")}catch{setError("Unable to load account collections.")}};
  useEffect(()=>{reload()},[userId]);
  const [items,setItems]=useState([]);
  const [error,setError]=useState("");
  const [loading,setLoading]=useState(false);
  const active=rows.find(c=>c.id===selected);
  useEffect(()=>{setItems([]);if(!active)return;const controller=new AbortController();setLoading(true);(async()=>{const result=[];for(let i=0;i<active.items.length;i+=6){if(controller.signal.aborted)return;const batch=await Promise.all(active.items.slice(i,i+6).map(async id=>{try{const {data}=await api.get("/media/"+encodeURIComponent(id),{signal:controller.signal});return data.is_private?null:data}catch{return null}}));result.push(...batch.filter(Boolean));if(!controller.signal.aborted)setItems([...result])}if(!controller.signal.aborted)setLoading(false)})();return ()=>controller.abort()},[active]);
  const write=async next=>{if(syncBusy||revision===null)return;setSyncBusy(true);try{const {data}=await api.put("/me/collections",{rows:next,revision});setRows(data.rows);setRevision(data.revision);setError("")}catch{setError("Unable to save. Reload collections before retrying.")}finally{setSyncBusy(false)}};
  return <section className="aurora-collections"><h2>Personal collections</h2><p>Private account collections sync across devices.</p><button type="button" className="kv-button" disabled={syncBusy} onClick={reload}>Reload collections</button>{revision===0&&<button type="button" className="kv-button" disabled={syncBusy} onClick={()=>{try{const local=JSON.parse(localStorage.getItem(key)||"[]");if(local.length&&window.confirm("Import your existing browser collections into your account?"))write(local)}catch{setError("Unable to read local collections.")}}}>Import browser collections</button>}{rows.length===0&&<p>Create a collection from any public media page.</p>}<div className="kv-actions">{rows.map(c=><button type="button" className="kv-button" aria-pressed={selected===c.id} key={c.id} onClick={()=>setSelected(c.id)}>{c.name} ({c.items.length})</button>)}</div>{active&&<><h3>{active.name}</h3><button type="button" className="kv-button" onClick={()=>{if(window.confirm("Delete this collection?")){write(rows.filter(c=>c.id!==active.id));setSelected(null)}}}>Delete collection</button>{loading&&<p role="status">Loading collection…</p>}<div className="aurora-media-grid">{items.map((item,i)=><div key={item.id}><MediaCard item={item} index={i}/><button type="button" className="kv-button" onClick={()=>write(rows.map(c=>c.id===active.id?{...c,items:c.items.filter(id=>id!==String(item.id))}:c))}>Remove</button></div>)}</div></>}{error&&<p role="alert">{error}</p>}</section>;
}

function MemberMilestones({count}) {
  const valid=typeof count==="number" && Number.isFinite(count) && count>=0;
  return <section className="aurora-history"><h2>Achievements</h2><p>Private milestones based on your current upload count.</p>{!valid?<p>Upload statistics unavailable.</p>:<div className="grid grid-cols-2 sm:grid-cols-3 gap-3">{[1,10,25,50,100,250,500,1000].map(n=><div key={n} className="rounded-xl border border-white/10 p-4"><strong>{n===1?"First upload":n+" uploads"}</strong><p>{count>=n?"Unlocked":Math.min(count,n)+" / "+n}</p><progress aria-label={n+" upload milestone"} max={n} value={Math.min(count,n)}/></div>)}</div>}</section>;
}

function MemberRecap({userId,username}) {
  const [months,setMonths]=useState(null);
  const [failed,setFailed]=useState(false);
  const [period,setPeriod]=useState("year");
  const now=new Date();
  useEffect(()=>{const c=new AbortController();api.get("/archive/months",{params:{user:username},signal:c.signal}).then(({data})=>{if(!c.signal.aborted)setMonths(Array.isArray(data)?data:[])}).catch(()=>{if(!c.signal.aborted)setFailed(true)});return ()=>c.abort()},[username]);
  const selected=(months||[]).filter(m=>Number(m.year)===now.getFullYear()&&(period==="year"||Number(m.month)===now.getMonth()+1));
  const total=selected.reduce((sum,m)=>sum+(Number(m.count)||0),0);
  return <section className="aurora-history"><h2>Your recap</h2><p>Archive contributions for the current period, using available archive counts.</p><div className="kv-actions">{["month","year"].map(p=><button type="button" className="kv-button" key={p} aria-pressed={period===p} onClick={()=>setPeriod(p)}>{p==="month"?"This month":"This year"}</button>)}</div>{failed?<p role="alert">Recap unavailable.</p>:months===null?<p role="status">Loading recap…</p>:<><h3>{total} archived items</h3><p>{selected.filter(m=>Number(m.count)>0).length} active months</p>{selected.map(m=><div key={m.year+"-"+m.month}><span>{new Date(Number(m.year),Number(m.month)-1,1).toLocaleDateString(undefined,{month:"long"})}: {m.count}</span><progress aria-label="Share of period contributions" max={Math.max(total,1)} value={Number(m.count)||0}/></div>)}</>}</section>;
}
function PersonalPreferences({userId}) {
  const key="kv-personal:"+userId;
  const [prefs,setPrefs]=useState(()=>{try{return JSON.parse(localStorage.getItem(key)||"{}")}catch{return {}}});
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const save=async next=>{setBusy(true);try{const {data}=await api.put("/me/display-preferences",next);localStorage.setItem(key,JSON.stringify(data));setPrefs(data);window.dispatchEvent(new Event("kv-personal-change"));setError("")}catch{setError("Unable to synchronize preferences.")}finally{setBusy(false)}};
  useEffect(()=>{let active=true;api.get("/me/display-preferences").then(({data})=>{if(active){setPrefs(data);localStorage.setItem(key,JSON.stringify(data));window.dispatchEvent(new Event("kv-personal-change"))}}).catch(()=>{if(active)setError("Unable to load synced preferences.")});return()=>{active=false}},[key]);
  return <section className="aurora-history kv-account-settings"><h2>Appearance</h2><p>Display preferences synchronize with your account.</p><label><input type="checkbox" disabled={busy} checked={!!prefs.compact} onChange={e=>save({...prefs,compact:e.target.checked})}/> Compact media grids</label><label><input type="checkbox" disabled={busy} checked={!!prefs.reduceMotion} onChange={e=>save({...prefs,reduceMotion:e.target.checked})}/> Reduce animations</label><h2>Experimental features</h2><label><input type="checkbox" disabled={busy} checked={!!prefs.hideFeatured} onChange={e=>save({...prefs,hideFeatured:e.target.checked})}/> Minimal homepage (hide featured discovery)</label><button type="button" className="kv-button" disabled={busy} onClick={()=>save({})}>Reset preferences</button>{error&&<p role="alert">{error}</p>}</section>;
}
