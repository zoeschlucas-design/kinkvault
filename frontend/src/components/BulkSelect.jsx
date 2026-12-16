import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, CheckSquare, Loader2, Trash2, X } from "lucide-react";
import { toast } from "sonner";
import api, { formatApiError } from "../lib/api";

// Bulk delete (Dec 16 2026): Select mode for media grids the viewer may delete from.
// useBulkSelect owns the selection; BulkSelectControls draws the Select / Select all buttons;
// BulkSelectTile wraps a tile so taps toggle it in select mode; BulkSelectLayer adds the
// sticky action bar and the confirm dialog. The server re-checks ownership per item.
export const BULK_DELETE_MAX = 200;

export function useBulkSelect({ onDeleted } = {}) {
  const [active, setActive] = useState(false);
  const [selected, setSelected] = useState(() => new Set());
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(null);
  const deletedRef = useRef(onDeleted);
  deletedRef.current = onDeleted;

  const start = useCallback(() => { setActive(true); setSelected(new Set()); }, []);
  const cancel = useCallback(() => { setActive(false); setSelected(new Set()); setConfirming(false); }, []);
  const toggle = useCallback((id) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else if (next.size >= BULK_DELETE_MAX) { toast.info(`You can select up to ${BULK_DELETE_MAX} items at a time`); return prev; }
      else next.add(id);
      return next;
    });
  }, []);
  const selectAll = useCallback((ids) => {
    const list = [...new Set(ids)].slice(0, BULK_DELETE_MAX);
    if (ids.length > BULK_DELETE_MAX) toast.info(`Selected the first ${BULK_DELETE_MAX} items (the limit per delete)`);
    setSelected(new Set(list));
  }, []);
  const clear = useCallback(() => setSelected(new Set()), []);

  const runDelete = useCallback(async () => {
    const ids = [...selected];
    if (!ids.length || busy) return;
    setBusy(true);
    setProgress({ done: 0, total: ids.length });
    const deleted = [];
    const failed = [];
    try {
      for (let i = 0; i < ids.length; i += BULK_DELETE_MAX) {
        const chunk = ids.slice(i, i + BULK_DELETE_MAX);
        try {
          const { data } = await api.post("/media/bulk-delete", { ids: chunk });
          for (const r of data.results || []) {
            if (r.status === "deleted") deleted.push(r.id);
            else failed.push(r);
          }
        } catch (err) {
          const reason = formatApiError(err.response?.data?.detail) || "Delete failed";
          chunk.forEach((id) => failed.push({ id, status: "failed", reason }));
        }
        setProgress({ done: Math.min(ids.length, i + chunk.length), total: ids.length });
      }
      if (deleted.length) deletedRef.current?.(deleted);
      const gone = new Set(deleted);
      setSelected((prev) => new Set([...prev].filter((id) => !gone.has(id))));
      if (failed.length === 0) {
        toast.success(`Deleted ${deleted.length} item${deleted.length === 1 ? "" : "s"}`);
        setActive(false);
        setSelected(new Set());
      } else {
        const reasons = [...new Set(failed.map((f) => f.reason).filter(Boolean))].slice(0, 3).join("; ");
        toast.error(`${deleted.length} deleted, ${failed.length} couldn't be deleted${reasons ? `: ${reasons}` : ""}`);
      }
    } finally {
      setBusy(false);
      setProgress(null);
      setConfirming(false);
    }
  }, [selected, busy]);

  return { active, selected, count: selected.size, confirming, setConfirming, busy, progress,
    start, cancel, toggle, selectAll, clear, runDelete };
}

export function BulkSelectControls({ bulk, items, className = "", label = "Select" }) {
  const ids = (items || []).map((it) => it.id);
  const allSelected = ids.length > 0 && ids.every((id) => bulk.selected.has(id));
  return (
    <div className={`kv-bulk-controls ${className}`} data-testid="bulk-select-controls">
      {!bulk.active ? (
        <button type="button" className="nv-pill kv-bulk-btn" onClick={bulk.start} disabled={!ids.length} data-testid="bulk-select-btn">
          <CheckSquare size={16} aria-hidden="true" /> {label}
        </button>
      ) : (
        <>
          <button type="button" className="nv-pill kv-bulk-btn" onClick={() => (allSelected ? bulk.clear() : bulk.selectAll(ids))} data-testid="bulk-select-all">
            {allSelected ? "Clear selection" : `Select all (visible)`}
          </button>
          <button type="button" className="nv-pill kv-bulk-btn" onClick={bulk.cancel} disabled={bulk.busy} data-testid="bulk-select-done">Done</button>
        </>
      )}
    </div>
  );
}

export function BulkSelectTile({ bulk, id, label, children, className = "" }) {
  if (!bulk?.active) return children;
  const on = bulk.selected.has(id);
  return (
    <div className={`kv-bulk-tile ${className}`} data-selected={on ? "true" : "false"} data-testid={`bulk-tile-${id}`}>
      <div className="kv-bulk-tile-inner" inert={true}>{children}</div>
      <button type="button" className="kv-bulk-hit" role="checkbox" aria-checked={on} aria-label={`${on ? "Deselect" : "Select"} ${label || "item"}`}
        onClick={() => bulk.toggle(id)} disabled={bulk.busy} data-testid={`bulk-toggle-${id}`}>
        <span className="kv-bulk-check" aria-hidden="true">{on && <Check size={18} strokeWidth={3} />}</span>
      </button>
    </div>
  );
}

export function BulkSelectLayer({ bulk }) {
  const dialogRef = useRef(null);
  useEffect(() => {
    if (!bulk.confirming) return undefined;
    const onKey = (e) => { if (e.key === "Escape" && !bulk.busy) bulk.setConfirming(false); };
    window.addEventListener("keydown", onKey);
    dialogRef.current?.querySelector("[data-autofocus]")?.focus();
    return () => window.removeEventListener("keydown", onKey);
  }, [bulk.confirming, bulk.busy]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!bulk.active || typeof document === "undefined") return null;
  const n = bulk.count;
  return createPortal(
    <>
      <div className="kv-bulk-bar" role="toolbar" aria-label="Selected items" data-testid="bulk-action-bar">
        <span className="kv-bulk-count" aria-live="polite" data-testid="bulk-count">
          {bulk.busy && bulk.progress ? `Deleting ${bulk.progress.done} of ${bulk.progress.total}…` : `${n} selected`}
        </span>
        <button type="button" className="kv-bulk-delete" disabled={n === 0 || bulk.busy} onClick={() => bulk.setConfirming(true)} data-testid="bulk-delete-btn">
          {bulk.busy ? <Loader2 size={17} className="animate-spin" aria-hidden="true" /> : <Trash2 size={17} aria-hidden="true" />} Delete
        </button>
        <button type="button" className="kv-bulk-cancel" disabled={bulk.busy} onClick={bulk.cancel} data-testid="bulk-cancel-btn">
          <X size={17} aria-hidden="true" /> Cancel
        </button>
      </div>
      {bulk.confirming && (
        <div className="kv-bulk-scrim" onClick={() => !bulk.busy && bulk.setConfirming(false)} data-testid="bulk-confirm-scrim">
          <div className="kv-bulk-dialog" role="alertdialog" aria-modal="true" aria-labelledby="kv-bulk-confirm-title" ref={dialogRef} onClick={(e) => e.stopPropagation()} data-testid="bulk-confirm-dialog">
            <h2 id="kv-bulk-confirm-title">Delete {n} item{n === 1 ? "" : "s"}? This can't be undone.</h2>
            {bulk.busy && bulk.progress && (
              <div className="kv-bulk-progress" role="status">
                <progress max={bulk.progress.total} value={bulk.progress.done} aria-label="Delete progress" />
                <span>Deleting {bulk.progress.done} of {bulk.progress.total}…</span>
              </div>
            )}
            <div className="kv-bulk-dialog-actions">
              <button type="button" className="kv-bulk-cancel" disabled={bulk.busy} onClick={() => bulk.setConfirming(false)} data-autofocus data-testid="bulk-confirm-cancel">Cancel</button>
              <button type="button" className="kv-bulk-delete" disabled={bulk.busy || n === 0} onClick={bulk.runDelete} data-testid="bulk-confirm-delete">
                {bulk.busy ? <Loader2 size={17} className="animate-spin" aria-hidden="true" /> : <Trash2 size={17} aria-hidden="true" />} Delete
              </button>
            </div>
          </div>
        </div>
      )}
    </>,
    document.body
  );
}

// Convenience wrapper used by pages: controls + layer.
const BulkContext = createContext(null);
export const useBulkContext = () => useContext(BulkContext);
export function BulkSelectProvider({ bulk, children }) {
  const value = useMemo(() => bulk, [bulk]);
  return <BulkContext.Provider value={value}>{children}</BulkContext.Provider>;
}
