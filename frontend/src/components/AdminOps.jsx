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



function Tile({ title, children, testid }) {
  return (
    <div className="bg-[#0B0B0D] border border-[#1C1C1F] rounded-2xl p-3 min-w-0" data-testid={testid}>
      <div className="text-[10px] font-mono uppercase tracking-wider text-[#52525B] mb-1">{title}</div>
      <div className="text-[12px] text-[#D4D4D8] leading-5">{children}</div>
    </div>
  );
}

export function AdminDashboard() {
  const [d, setD] = useState(null);
  useEffect(() => {
    const get = (url) => api.get(url).then((r) => r.data).catch(() => null);
    Promise.all([get("/admin/jobs"), get("/admin/ai-usage"), get("/admin/ksi/latency"), get("/admin/integrity-summary"), get("/admin/ksi/stats")])
      .then(([jobs, usage, latency, integrity, ksi]) => setD({ jobs, usage, latency, integrity, ksi }));
  }, []);
  if (!d) return <div className="flex justify-center py-6"><Loader2 className="animate-spin text-[#0066FF]" size={30} /></div>;
  const jobList = (d.jobs && (d.jobs.jobs || d.jobs.items)) || [];
  const running = jobList.filter((j) => j.status === "running").length;
  const failed = jobList.reduce((n, j) => n + (j.failed || 0), 0);
  const money = (x) => "$" + Number(x || 0).toFixed(2);
  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-2 mb-4" data-testid="admin-dashboard">
      <Tile title="Jobs" testid="dash-jobs">
        {d.jobs ? (<>{running} running · {failed} failed items<br />{jobList[0] ? (jobList[0].kind + ": " + (jobList[0].state || jobList[0].status)) : "No recent jobs"}</>) : "Admins only"}
      </Tile>
      <Tile title="AI cost (est.)" testid="dash-cost">
        {d.usage ? (<>Today {money(d.usage.today?.est_cost_usd)} · 30d {money(d.usage.last_30_days?.est_cost_usd)}<br />All time {money(d.usage.all_time?.est_cost_usd)}</>) : "Unavailable"}
      </Tile>
      <Tile title="KSI search" testid="dash-ksi">
        {d.latency && d.latency.count ? (<>p50 {d.latency.p50_ms} ms · p95 {d.latency.p95_ms} ms<br />{d.latency.count + " searches since restart"}</>) : "No searches since restart"}
        {d.ksi ? <><br />{d.ksi.ksi_indexed + " of " + d.ksi.media_total + " indexed"}</> : null}
      </Tile>
      <Tile title="Integrity" testid="dash-integrity">
        {d.integrity ? (<>{d.integrity.missing_file} missing file · {d.integrity.missing_thumbnail} no thumb<br />{d.integrity.ai_failed_or_unreadable} AI failed/unreadable</>) : "Unavailable"}
      </Tile>
    </div>
  );
}

