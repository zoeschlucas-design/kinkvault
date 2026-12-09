import { useCallback, useEffect, useState } from "react";
import api, { formatApiError } from "../lib/api";
import { toast } from "sonner";
import { Cpu, Loader2, RotateCcw } from "lucide-react";

const pill = "text-[11px] px-3 h-8 rounded-full border transition-colors disabled:opacity-60";
const card = "bg-[#0B0B0D] border border-[#1C1C1F] rounded-2xl p-4 mb-4";
const errText = (e, fallback) => { try { return formatApiError(e?.response?.data?.detail) || fallback; } catch (_) { return fallback; } };

export function AiModelsPanel() {
  const [info, setInfo] = useState(null);
  const [saving, setSaving] = useState(false);
  const [comparing, setComparing] = useState(false);
  const [compare, setCompare] = useState(null);
  const load = useCallback(() => {
    api.get("/admin/ai/vision").then(({ data }) => setInfo(data)).catch(() => setInfo({ error: true }));
  }, []);
  useEffect(() => { load(); }, [load]);

  const choose = (name) => {
    if (!info || !name || name === info.active) return;
    setSaving(true);
    api.put("/admin/ai/vision", { active: name })
      .then(({ data }) => { toast.success("Vision model: " + data.active); load(); })
      .catch((e) => toast.error(errText(e, "Could not switch model")))
      .finally(() => setSaving(false));
  };
  const runCompare = () => {
    setComparing(true);
    api.post("/admin/ai/compare", { limit: 3 })
      .then(({ data }) => setCompare(data))
      .catch((e) => toast.error(errText(e, "Compare failed")))
      .finally(() => setComparing(false));
  };

  if (!info) return <div className="flex justify-center py-6"><Loader2 className="animate-spin text-[#0066FF]" size={30} /></div>;
  if (info.error) return <div className={card + " text-xs text-[#A1A1AA]"}>Model settings are unavailable right now.</div>;
  const names = Object.keys(info.choices || {});
  return (
    <div className={card} data-testid="ai-models-panel">
      <div className="flex items-center gap-2 mb-3">
        <Cpu size={16} className="text-[var(--kv-link)]" />
        <h3 className="text-white text-sm font-semibold">Vision model</h3>
        <span className="text-[11px] text-[#52525B]">tags, captions and categories</span>
      </div>
      <div className="flex flex-wrap items-center gap-2 mb-3">
        {names.map((n) => (
          <button key={n} type="button" disabled={saving} onClick={() => choose(n)} data-testid={"vision-choice-" + n}
            className={pill + (n === info.active ? " bg-[#0066FF] border-[#0066FF] text-white" : " border-[#1C1C1F] text-[#A1A1AA] hover:text-white")}>
            {n === "mistral" ? "Mistral Small 3.1" : "Llama 3.2 Vision"}{n === info.active ? " · active" : ""}
          </button>
        ))}
        {names.length > 1 && (
          <button type="button" disabled={saving} onClick={() => choose(names.find((n) => n !== info.active))}
            className={pill + " border-[#1C1C1F] text-[#A1A1AA] hover:text-white flex items-center gap-1"} title="Switch back to the other model">
            <RotateCcw size={12} /> Switch back
          </button>
        )}
        <button type="button" disabled={comparing} onClick={runCompare} data-testid="vision-compare"
          className={pill + " border-[#1C1C1F] text-[#A1A1AA] hover:text-white flex items-center gap-1"}>
          {comparing && <Loader2 className="animate-spin text-[#0066FF]" size={12} />} Compare on 3 photos
        </button>
      </div>
      <div className="text-[11px] text-[#A1A1AA] mb-1">
        Produced by: {(info.provenance || []).map((p) => String(p.model).split("/").pop() + " " + p.count).join(" · ") || "none recorded yet"}
        {info.unrecorded ? " · before tracking " + info.unrecorded : ""}
      </div>
      {compare && (
        <div className="mt-3" data-testid="vision-compare-results">
          <div className="text-[11px] text-[#52525B] mb-2">{"Estimated cost of this compare: $" + compare.est_cost_usd + ". Nothing was saved to the posts."}</div>
          {compare.items.map((it) => (
            <div key={it.media_id} className="border-t border-[#1C1C1F] py-2">
              <div className="text-[11px] text-white mb-1 truncate">{it.title || it.media_id}</div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {names.map((n) => {
                  const r = it.results[n] || {};
                  return (
                    <div key={n} className="text-[11px] text-[#A1A1AA]">
                      <div className="text-[var(--kv-link)]">{n}{r.ms ? " · " + (r.ms / 1000).toFixed(1) + "s" : ""}</div>
                      {r.error ? <div>{"Error: " + r.error}</div> : (<>
                        <div className="text-[#D4D4D8]">{r.caption}</div>
                        <div>{(r.tags || []).join(", ")}{r.category ? " · " + r.category : ""}</div>
                      </>)}
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}


export function VideoScenesPanel() {
  const [info, setInfo] = useState(null);
  const [saving, setSaving] = useState(false);
  const load = useCallback(() => {
    api.get("/admin/ai/scenes").then(({ data }) => setInfo(data)).catch(() => setInfo({ error: true }));
  }, []);
  useEffect(() => { load(); }, [load]);
  const toggle = () => {
    setSaving(true);
    api.put("/admin/ai/scenes", { enabled: !info.enabled })
      .then(() => load())
      .catch((e) => toast.error(errText(e, "Could not change the setting")))
      .finally(() => setSaving(false));
  };
  if (!info || info.error) return null;
  const est = info.backfill_estimate || {};
  return (
    <div className={card} data-testid="video-scenes-panel">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-white text-sm font-semibold">Video scene analysis</h3>
        <button type="button" disabled={saving} onClick={toggle} data-testid="video-scenes-toggle"
          className={pill + (info.enabled ? " bg-[#0066FF] border-[#0066FF] text-white" : " border-[#1C1C1F] text-[#A1A1AA] hover:text-white")}>
          {saving ? <Loader2 className="animate-spin" size={12} /> : info.enabled ? "On for new videos" : "Off"}
        </button>
      </div>
      <div className="text-[11px] text-[#A1A1AA] mt-2">
        {"4 keyframes per video, one vision call, short scene captions added to search. "
          + info.with_scenes + " of " + info.videos + " videos have scenes. "
          + "Backfill not started; the remaining " + est.videos + " videos would cost about $" + est.est_cost_usd + "."}
      </div>
    </div>
  );
}

