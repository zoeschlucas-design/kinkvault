import { useState } from "react";
import { Loader2, Globe, Users, UserCheck } from "lucide-react";
import { toast } from "sonner";
import api, { formatApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";

const DEFAULTS = { profile_visibility: "public", incognito: false, blur_nsfw: false, discoverable: true };

const VISIBILITY = [
  ["public", "Public", "Anyone, including people who aren't signed in.", Globe],
  ["members", "Members only", "Signed-in KinkVault members.", Users],
  ["followers", "Followers only", "Members who follow you. Following doesn't need approval, so block anyone you want to remove.", UserCheck],
];

const TOGGLES = [
  ["show_activity", "Show activity status", "Others can see your online dot and when you were last active."],
  ["discoverable", "Discoverable", "Appear in member search, the members directory, suggestions and recommendations. Your followers can still find you."],
  ["incognito", "Incognito browsing", "Never list you as a viewer of someone else's profile or posts. Anonymous view counts still go up."],
  ["blur_nsfw", "Blur previews", "Blur photos and videos in feeds and grids until you tap them. Only changes what you see."],
];

export function privacyOf(user) {
  return { ...DEFAULTS, ...(user?.privacy || {}), show_activity: user?.show_activity !== false };
}

export default function PrivacySettings() {
  const { user, setUser } = useAuth();
  const [saving, setSaving] = useState(null);
  if (!user) return null;
  const current = privacyOf(user);

  const save = async (key, value) => {
    setSaving(key);
    try {
      const { data } = await api.put("/auth/profile", { privacy: { [key]: value } });
      setUser(data.user);
      toast.success("Privacy setting saved");
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Could not save this setting");
    } finally {
      setSaving(null);
    }
  };

  return (
    <section data-testid="privacy-settings" aria-labelledby="privacy-heading" className="kv-post-card p-4 sm:p-6 space-y-6">
      <div>
        <h2 id="privacy-heading" className="font-heading text-2xl text-white">Privacy &amp; Visibility</h2>
        <p className="text-sm text-[#9CA3AF] mt-1">Changes apply right away. You and KinkVault staff can always see your profile.</p>
      </div>

      <fieldset>
        <legend className="text-white font-semibold text-sm mb-2">Who can see your profile and posts</legend>
        <div role="radiogroup" className="grid gap-2 sm:grid-cols-3">
          {VISIBILITY.map(([value, label, help, Icon]) => {
            const active = current.profile_visibility === value;
            return (
              <button key={value} type="button" role="radio" aria-checked={active} data-testid={"privacy-visibility-" + value}
                disabled={saving !== null} onClick={() => !active && save("profile_visibility", value)}
                className={"text-left rounded-xl border px-3 py-3 transition-colors disabled:opacity-60 " + (active ? "border-[#0066FF] bg-[#0066FF]/10" : "border-white/10 hover:border-white/30")}>
                <span className="flex items-center gap-2 text-white font-semibold text-sm">
                  {saving === "profile_visibility" && active ? <Loader2 size={15} className="animate-spin text-[#0066FF]" /> : <Icon size={15} />}
                  {label}
                </span>
                <span className="block text-xs text-[#9CA3AF] mt-1 leading-snug">{help}</span>
              </button>
            );
          })}
        </div>
      </fieldset>

      <div className="divide-y divide-white/[0.06]">
        {TOGGLES.map(([key, label, help]) => {
          const on = Boolean(current[key]);
          return (
            <div key={key} className="flex items-start justify-between gap-4 py-3">
              <div className="min-w-0">
                <p id={"privacy-label-" + key} className="text-white font-semibold text-sm">{label}</p>
                <p className="text-xs text-[#9CA3AF] mt-0.5 leading-snug">{help}</p>
              </div>
              <button type="button" role="switch" aria-checked={on} aria-labelledby={"privacy-label-" + key}
                data-testid={"privacy-toggle-" + key} disabled={saving !== null} onClick={() => save(key, !on)}
                className={"relative shrink-0 w-12 h-7 rounded-full transition-colors disabled:opacity-60 " + (on ? "bg-[#0066FF]" : "bg-white/15")}>
                {saving === key ? (
                  <Loader2 size={14} className="absolute inset-0 m-auto animate-spin text-white" />
                ) : (
                  <span className={"absolute top-1 w-5 h-5 rounded-full bg-white transition-all " + (on ? "left-6" : "left-1")} />
                )}
              </button>
            </div>
          );
        })}
      </div>
    </section>
  );
}
