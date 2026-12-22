// Installed only when the native app provides its main-frame bridge.
const idPattern = /^[a-f0-9]{24}$/;
const base = "/api/mobile/visual/";
const pending = "/iphone-pending.svg";
const rope = "/iphone-rope.svg";

export async function screenResponse(data, lookup) {
  const posts = [];
  function visit(item) {
    if (!item || typeof item !== "object") return;
    if (Array.isArray(item)) { item.forEach(visit); return; }
    for (const key of Object.keys(item)) {
      const value = item[key];
      if (typeof value === "object") visit(value);
      if (!value || typeof value !== "string") continue;
      if (key.endsWith("avatar") || key === "avatar_url" || key === "cover_url") {
        const match = value.match(/^\/api\/files\/.+\/(avatars|covers)\/([a-f0-9]{24})\//);
        item[key] = match ? base + match[2] + "?slot=" + (match[1] === "avatars" ? "avatar" : "cover") : null;
      }
    }
    if (idPattern.test(item.id) && (item.media_type || item.thumb_url || item.text_content)) posts.push(item);
  }
  visit(data);
  const ids = [...new Set(posts.map(p => p.id))];
  const states = {};
  for (let i = 0; i < ids.length; i += 100) {
    try { Object.assign(states, await lookup(ids.slice(i, i+100))); }
    catch { /* Failed checks stay hidden. */ }
  }
  for (const post of posts) {
    const state = states[post.id];
    if (state !== "approved") {
      const blocked = state === "restricted";
      post.title = blocked ? "Available on the web" : "Awaiting review";
      if (post.text_content) post.text_content = post.title;
      post.url = post.thumb_url = blocked ? rope : pending;
      post.media_type = "image";
      post.assets = [];
      post.is_set = false;
      post.asset_count = 1;
      post.processing = false;
      post.allow_download = false;
      post.description = post.ai_caption = "";
    } else if (!post.text_content) {
      const assign = (asset, index) => {
        asset.url = base + post.id + "?index=" + index;
        asset.thumb_url = asset.thumb_url ? asset.url + "&slot=thumb" : (asset.media_type === "image" ? asset.url : null);
      };
      assign(post, -1);
      if (Array.isArray(post.assets)) post.assets.forEach(assign);
    }
  }
}

export function installPhone(api) {
  const bridge = window.webkit?.messageHandlers?.kinkvault;
  if (!bridge || !navigator.userAgent.includes("KinkVaultNative/1")) return;
  try { localStorage.setItem("kv_pwa_dismissed", "1"); } catch { /* Storage disabled */ }
  const lookup = async ids => {
    const res = await fetch("/api/mobile/screen", {
      method: "POST", credentials: "same-origin", headers: {"Content-Type":"application/json"},
      body: JSON.stringify({ids})
    });
    if (!res.ok) throw new Error("Screening unavailable");
    return res.json();
  };
  api.interceptors.response.use(async response => {
    if (response.config.url === "/auth/logout") bridge.postMessage("logout");
    await screenResponse(response.data, lookup);
    return response;
  }, error => {
    if (error.response?.status === 401 && error.config?.url === "/auth/me") bridge.postMessage("logout");
    return Promise.reject(error);
  });
  window.addEventListener("error", e => {
    const img = e.target;
    if (!(img instanceof HTMLImageElement) || !img.src.includes(base)) return;
    if (img.src.includes("slot=cover")) img.src = "/heroes/hero-87.webp";
    else if (img.src.includes("slot=avatar")) img.src = "/iphone-person.svg";
    else img.src = pending;
  }, true);
  bridge.postMessage("ready");
}
