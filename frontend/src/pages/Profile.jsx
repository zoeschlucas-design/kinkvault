import { useEffect, useState, useCallback, useRef } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import api, { avatarSrc, formatApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import MediaCard from "../components/MediaCard";
import { useFeedCache, readFeedCache, restoreScroll } from "../hooks/useFeedCache";
import { Loader2, UserPlus, UserCheck, Pencil, Check, X, Camera, Download, Shield } from "lucide-react";
import { toast } from "sonner";

export default function Profile() {
  const { username } = useParams();
  const cacheKey = `profile:${username}`;
  const nav = useNavigate();
  const { user, setUser } = useAuth();
  const [profile, setProfile] = useState(null);
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState(false);
  const [displayName, setDisplayName] = useState("");
  const [uname, setUname] = useState("");
  const [bio, setBio] = useState("");
  const [saving, setSaving] = useState(false);
  const [uploadingAvatar, setUploadingAvatar] = useState(false);
  const avatarRef = useRef();
  const restored = useRef(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await api.get(`/users/${username}`);
      setProfile(data);
      setDisplayName(data.display_name || "");
      setUname(data.username || "");
      setBio(data.bio || "");
      const { data: m } = await api.get("/media", { params: { author: username, limit: 60 } });
      setItems(m);
    } catch {
      setProfile(false);
    } finally {
      setLoading(false);
    }
  }, [username]);

  useEffect(() => { restored.current = false; load(); }, [load]);
  // once the grid is on screen, jump back to where the user left off
  useEffect(() => {
    if (!restored.current && !loading && items.length) {
      const c = readFeedCache(cacheKey);
      if (c?.scrollY) restoreScroll(c.scrollY);
      restored.current = true;
    }
  }, [loading, items.length, cacheKey]);
  useFeedCache(cacheKey, items);

  const follow = async () => {
    if (!user) return;
    const { data } = await api.post(`/users/${profile.id}/follow`);
    setProfile((p) => ({ ...p, is_following: data.following, followers: data.followers }));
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
  if (!profile) return <div className="text-center py-32 font-heading text-3xl uppercase text-[#2A2A2E]">User not found</div>;

  const isMe = user && user.id === profile.id;

  return (
    <div>
      <div className="border-b border-[#1C1C1F] bg-[#0A0A0A]">
        <div className="max-w-[1600px] mx-auto px-4 sm:px-6 lg:px-8 pt-20 pb-12">
          <div className="flex flex-col sm:flex-row items-start sm:items-center gap-6">
            <div className="relative shrink-0">
              {profile.avatar_url ? (
                <img data-testid="profile-avatar" src={avatarSrc(profile.avatar_url)} alt={profile.username} className="w-24 h-24 object-cover bg-[#1C1C1F]" />
              ) : (
                <div className="w-24 h-24 bg-[#0066FF] flex items-center justify-center font-heading text-white text-4xl">{profile.username[0].toUpperCase()}</div>
              )}
              {isMe && editing && (
                <>
                  <button data-testid="avatar-upload-btn" onClick={() => avatarRef.current?.click()} disabled={uploadingAvatar} className="absolute inset-0 bg-black/70 flex items-center justify-center text-white hover:bg-black/85 transition-colors">
                    {uploadingAvatar ? <Loader2 size={22} className="animate-spin" /> : <Camera size={22} />}
                  </button>
                  <input ref={avatarRef} type="file" accept="image/*" className="hidden" data-testid="avatar-file-input" onChange={(e) => uploadAvatar(e.target.files[0])} />
                </>
              )}
            </div>

            <div className="flex-1 w-full">
              {editing ? (
                <div className="space-y-2 max-w-md">
                  <input value={displayName} onChange={(e) => setDisplayName(e.target.value)} data-testid="edit-displayname" placeholder="Display name" className="w-full bg-[#141414] border border-[#1C1C1F] text-white text-2xl font-heading uppercase px-3 py-1 focus:outline-none focus:border-[#0066FF] rounded-xl" />
                  <div className="relative">
                    <span className="absolute left-3 top-1/2 -translate-y-1/2 text-[#0066FF] font-mono text-sm">@</span>
                    <input value={uname} onChange={(e) => setUname(e.target.value)} data-testid="edit-username" placeholder="username" className="w-full bg-[#141414] border border-[#1C1C1F] text-white font-mono text-sm pl-7 pr-3 py-2 focus:outline-none focus:border-[#0066FF] rounded-xl" />
                  </div>
                </div>
              ) : (
                <>
                  <h1 data-testid="profile-name" className="font-heading text-4xl uppercase tracking-tight text-white leading-none">{profile.display_name}</h1>
                  <p className="font-mono text-xs text-[#0066FF] mt-1">@{profile.username}</p>
                </>
              )}
              {editing ? (
                <textarea value={bio} onChange={(e) => setBio(e.target.value)} data-testid="edit-bio" rows={2} placeholder="Bio" className="mt-2 w-full max-w-md bg-[#141414] border border-[#1C1C1F] text-white text-sm px-3 py-2 focus:outline-none focus:border-[#0066FF] rounded-xl resize-none" />
              ) : profile.bio ? (
                <p className="text-[#A1A1AA] text-sm mt-3 max-w-md">{profile.bio}</p>
              ) : null}
              <div className="flex items-center gap-6 mt-4 font-mono text-xs">
                <span className="text-white">{profile.media_count} <span className="text-[#52525B]">POSTS</span></span>
                <span className="text-white">{profile.followers} <span className="text-[#52525B]">FOLLOWERS</span></span>
                <span className="text-white">{profile.following} <span className="text-[#52525B]">FOLLOWING</span></span>
              </div>
            </div>

            <div className="flex gap-2">
              {isMe ? (
                editing ? (
                  <>
                    <button data-testid="save-profile-btn" onClick={saveProfile} disabled={saving} className="flex items-center gap-2 bg-[#0066FF] text-white font-heading uppercase tracking-widest text-xs px-5 py-3 hover:bg-[#0055CC] transition-colors disabled:opacity-50">{saving ? <Loader2 size={15} className="animate-spin" /> : <Check size={15} />} Save</button>
                    <button data-testid="cancel-profile-btn" onClick={() => { setEditing(false); setDisplayName(profile.display_name); setUname(profile.username); setBio(profile.bio || ""); }} className="flex items-center gap-2 border border-[#1C1C1F] text-[#A1A1AA] font-heading uppercase tracking-widest text-xs px-4 py-3 hover:text-white transition-colors"><X size={15} /></button>
                  </>
                ) : (
                  <>
                    <button data-testid="edit-profile-btn" onClick={() => setEditing(true)} className="flex items-center gap-2 border border-[#1C1C1F] text-white font-heading uppercase tracking-widest text-xs px-5 py-3 hover:border-[#3B82F6] transition-colors"><Pencil size={14} /> Edit</button>
                    <Link to="/import" data-testid="profile-import-link" className="flex items-center gap-2 border border-[#3B82F6]/40 text-[#93c5fd] font-heading uppercase tracking-widest text-xs px-4 py-3 hover:bg-[#3B82F6]/10 hover:border-[#3B82F6] transition-colors"><Download size={14} /> Import</Link>
                    {(user.role === "admin" || user.role === "moderator") && (
                      <Link to="/admin" data-testid="profile-admin-link" className="flex items-center gap-2 border border-[#1C1C1F] text-[#A1A1AA] font-heading uppercase tracking-widest text-xs px-4 py-3 hover:text-white hover:border-[#3B82F6] transition-colors"><Shield size={14} /> {user.role === "admin" ? "Admin" : "Mod"}</Link>
                    )}
                  </>
                )
              ) : user ? (
                <button data-testid="follow-btn" onClick={follow} className={`flex items-center gap-2 font-heading uppercase tracking-widest text-xs px-5 py-3 transition-colors border ${profile.is_following ? "border-[#1C1C1F] text-white hover:border-[#0066FF]" : "bg-[#0066FF] border-[#0066FF] text-white hover:bg-[#0055CC]"}`}>
                  {profile.is_following ? <><UserCheck size={15} /> Following</> : <><UserPlus size={15} /> Follow</>}
                </button>
              ) : null}
            </div>
          </div>
        </div>
      </div>

      <div className="max-w-[1600px] mx-auto px-4 sm:px-6 lg:px-8 py-8 pb-16">
        {items.length === 0 ? (
          <p className="text-center py-20 font-heading text-2xl uppercase text-[#2A2A2E]">No posts yet</p>
        ) : (
          <div className="columns-2 sm:columns-3 lg:columns-4 xl:columns-5 gap-2 sm:gap-3" data-testid="profile-media-grid">
            {items.map((item, i) => <MediaCard key={item.id} item={item} index={i} />)}
          </div>
        )}
      </div>
    </div>
  );
}
