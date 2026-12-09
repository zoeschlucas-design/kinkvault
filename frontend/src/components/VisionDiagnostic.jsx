import { useState } from "react";
import { useAuth } from "../context/AuthContext";
import api from "../lib/api";
import { visionErrorMessage } from "../lib/visionStatus";

export default function VisionDiagnostic() {
  const { user } = useAuth();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  if (user?.role !== "admin") return null;

  async function run() {
    setBusy(true);
    setMessage("");
    try {
      const { data } = await api.post("/admin/ai/diagnose", undefined, { timeout: 25000 });
      setMessage(data.ok ? "Workers AI returned usable metadata for the test image."
        : visionErrorMessage(data.status) || "The vision test failed.");
    } catch {
      setMessage("Couldn’t complete the vision test.");
    } finally {
      setBusy(false);
    }
  }

  return <div className="kv-admin-flow flex flex-wrap items-center gap-3 mb-4">
    <button type="button" onClick={run} disabled={busy} className="kv-button">
      {busy ? "Testing Workers AI…" : "Test Workers AI vision"}
    </button>
    <span role="status" className="text-sm">{message}</span>
  </div>;
}
