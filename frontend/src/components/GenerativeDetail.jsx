import { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import api, { formatApiError } from "../lib/api";

// KV-008 generative detail: Real-ESRGAN textures + GFPGAN faces for enhanced photos. Default on.
export default function GenerativeDetail() {
  const { user } = useAuth();
  const [conf, setConf] = useState(null);
  const [message, setMessage] = useState("");
  const isAdmin = user?.role === "admin";

  useEffect(() => {
    if (!isAdmin) return;
    api.get("/admin/enhance-media/generative").then(({ data }) => setConf(data)).catch(() => setConf(null));
  }, [isAdmin]);
  if (!isAdmin || !conf) return null;

  async function save(patch) {
    try {
      const { data } = await api.post("/admin/enhance-media/generative", patch);
      setConf(data);
      setMessage("");
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t save the setting.");
    }
  }

  return <div className="mb-4 flex flex-wrap items-center gap-3 text-sm">
    <label className="flex items-center gap-2">
      <input type="checkbox" checked={conf.generative} onChange={(e) => save({ generative: e.target.checked })} />
      Generative detail (faces + textures)
    </label>
    <label className="flex items-center gap-2">
      Face strength
      <input type="range" min="0" max="1" step="0.1" value={conf.strength} disabled={!conf.generative}
        onChange={(e) => setConf({ ...conf, strength: Number(e.target.value) })}
        onMouseUp={(e) => save({ strength: Number(e.target.value) })}
        onTouchEnd={(e) => save({ strength: Number(e.target.value) })} />
      {Math.round(conf.strength * 100)}%
    </label>
    <span className="text-xs opacity-70">{conf.model} · {conf.enhanced} photos so far</span>
    <span role="status">{message}</span>
  </div>;
}
