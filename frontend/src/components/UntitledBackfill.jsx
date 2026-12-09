import { useState } from "react";
import { useAuth } from "../context/AuthContext";
import api, { formatApiError } from "../lib/api";

// Estimated Workers AI cost per analyzed frame, from the admin usage estimator.
const PER_FRAME_USD = 0.00019;

export default function UntitledBackfill() {
  const { user } = useAuth();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  if (user?.role !== "admin") return null;

  async function run() {
    setBusy(true);
    setMessage("");
    try {
      const { data: preview } = await api.post("/admin/backfill-untitled?dry_run=true", undefined, { timeout: 60000 });
      if (!preview.matched) {
        setMessage("Every post already has a proper name.");
        return;
      }
      const low = (preview.matched * PER_FRAME_USD).toFixed(2);
      const high = (preview.matched * PER_FRAME_USD * 4).toFixed(2);
      if (!window.confirm(`Name ${preview.matched} posts without proper titles? Estimated Workers AI cost $${low}–$${high}. Posts with real titles are skipped.`)) return;
      const { data } = await api.post("/admin/backfill-untitled", undefined, { timeout: 60000 });
      setMessage(`Naming ${data.queued} untitled posts in the background. Progress appears below.`);
    } catch (error) {
      setMessage(formatApiError(error.response?.data?.detail) || "Couldn’t start the job.");
    } finally {
      setBusy(false);
    }
  }

  return <div className="kv-admin-flow flex flex-wrap items-center gap-3 mb-4">
    <button type="button" onClick={run} disabled={busy} className="kv-button">
      {busy ? "Checking…" : "Name untitled posts"}
    </button>
    <span role="status" className="text-sm">{message}</span>
  </div>;
}
