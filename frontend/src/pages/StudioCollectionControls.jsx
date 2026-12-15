import { useState } from "react";
import { Link } from "react-router-dom";
import { Film, MoreHorizontal } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/ui/dialog";
import { mediaSrc } from "../lib/api";

export function collectionPath(slug, id) {
  return "/studios/" + encodeURIComponent(slug) + "/collections/" + encodeURIComponent(id);
}

export function CollectionCards({ slug, collections, manage, onNavigate }) {
  return (
    <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3" data-testid="studio-collections">
      {collections.map((group) => (
        <article key={group.id} className="relative min-w-0 overflow-visible rounded-xl border border-white/10 bg-[#0B0B0D]">
          <Link to={collectionPath(slug, group.id)} onClick={onNavigate} className="block rounded-xl hover:bg-white/5 focus-visible:outline focus-visible:outline-2">
            <div className="aspect-video overflow-hidden rounded-t-xl bg-[#111827] flex items-center justify-center">
              {group.cover_url
                ? <img src={mediaSrc(group.cover_url)} alt="" loading="lazy" decoding="async" className="h-full w-full object-cover" />
                : <Film size={22} className="opacity-50" aria-hidden="true" />}
            </div>
            <div className="p-3">
              <h3 className="font-semibold break-words">{group.name}</h3>
              {group.description && <p className="mt-1 text-sm text-[#A1A1AA] line-clamp-2">{group.description}</p>}
              <p className="mt-2 text-xs text-[#D4D4D8]">{group.photos} photos · {group.videos} videos</p>
              <p className="text-xs text-[#A1A1AA]">{group.total} total</p>
            </div>
          </Link>
          {manage && <button type="button" onClick={() => manage("edit", group)}
            aria-label={"Manage " + group.name}
            className="absolute top-1 right-1 h-11 w-11 rounded-lg border border-white/20 bg-black/80 flex items-center justify-center">
            <MoreHorizontal size={19} />
          </button>}
        </article>
      ))}
    </div>
  );
}

const TITLES = {
  create: "Create collection", edit: "Manage collection", add: "Add to collection",
  move: "Move to collection", merge: "Merge collections", move_studio: "Move collection to another studio",
  suggestions: "AI and KSI suggestions",
};
const SELECT_STYLE = "kv-input w-full bg-[#141414]";

function Destination({ collections, exclude, label }) {
  return (
    <label className="block text-sm">{label}
      <select name="destination" required defaultValue="" className={SELECT_STYLE}>
        <option value="" disabled>Choose a collection</option>
        {collections.filter((group) => group.id !== exclude).map((group) =>
          <option key={group.id} value={group.id}>{group.name}</option>)}
      </select>
    </label>
  );
}

export function CollectionDialog({ control, close, collections, selected, items, run, pending, onEdit }) {
  const [suggestions, setSuggestions] = useState(null);
  const [suggestionTarget, setSuggestionTarget] = useState("");
  const [error, setError] = useState("");
  const { mode, group } = control;
  const media = [...selected];
  const covers = items.filter((item) => item.thumb_url);
  const change = async (payload, confirmation) => {
    if (confirmation && !window.confirm(confirmation)) return;
    setError("");
    try {
      const result = await run(payload);
      if (payload.action === "suggestions") setSuggestions(result);
      else close();
    } catch (err) {
      setError(err.message);
    }
  };

  const submit = (event) => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    if (mode === "create") change({ action: mode, name: values.get("name"), media });
    if (mode === "edit") {
      const payload = { action: mode, id: group.id, name: values.get("name"), description: values.get("description") };
      const cover = values.get("cover");
      if (cover !== "keep") payload.cover = cover || null;
      change(payload);
    }
    if (mode === "add" || mode === "move") change({ action: mode, id: values.get("destination"), media });
    if (mode === "merge") change({ action: mode, id: values.get("destination"), source: group.id },
      "Merge this collection into the selected collection? All original media will be kept.");
    if (mode === "move_studio") change({ action: mode, id: group.id, target_studio: values.get("studio") },
      "Move this collection to the destination studio? The posts keep their existing studio attribution.");
  };

  const index = group ? collections.findIndex((entry) => entry.id === group.id) : -1;
  const reorder = (direction) => {
    const order = collections.map((entry) => entry.id);
    [order[index], order[index + direction]] = [order[index + direction], order[index]];
    change({ action: "reorder", order });
  };

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !pending) close(); }}>
      <DialogContent className="max-h-[85vh] overflow-y-auto bg-[#0B0B0D] text-white border-white/10">
        <DialogHeader>
          <DialogTitle>{TITLES[mode]}</DialogTitle>
          <DialogDescription>
            {mode === "suggestions"
              ? "Suggestions use existing AI tags and KSI concepts. Review them before applying."
              : group?.name || (media.length ? media.length + " selected" : "Studio collections")}
          </DialogDescription>
        </DialogHeader>
        {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
        {mode === "suggestions" ? (
          <div className="space-y-3">
            {!suggestions && <button type="button" disabled={pending || !media.length} className="kv-button"
              onClick={() => change({ action: "suggestions", media })}>{pending ? "Checking…" : "Check selected media"}</button>}
            {suggestions?.name && <div className="space-y-2">
              <p>Suggested name <strong>{suggestions.name}</strong></p>
              <label className="block text-sm">Collection to rename
                <select value={suggestionTarget} onChange={(event) => setSuggestionTarget(event.target.value)} className={SELECT_STYLE}>
                  <option value="">Choose a collection</option>
                  {collections.filter((entry) => !entry.name_locked).map((entry) =>
                    <option key={entry.id} value={entry.id}>{entry.name}</option>)}
                </select>
              </label>
              <button type="button" disabled={pending || !suggestionTarget} className="kv-button"
                onClick={() => change({ action: "suggest", id: suggestionTarget, name: suggestions.name })}>Apply suggested name</button>
            </div>}
            {suggestions?.assignments.map((entry) => <button key={entry.id} type="button" disabled={pending} className="kv-button block"
              onClick={() => change({ action: "suggest", id: entry.id, media: entry.media })}>
              Add {entry.media.length} to {entry.name}
            </button>)}
            {suggestions && !suggestions.name && !suggestions.assignments.length && <p>No suggestions for this selection.</p>}
          </div>
        ) : (
          <form className="space-y-3" onSubmit={submit}>
            {(mode === "create" || mode === "edit") && <label className="block text-sm">Name
              <input className={SELECT_STYLE} name="name" required maxLength={120} defaultValue={group?.name} />
            </label>}
            {mode === "edit" && <>
              <label className="block text-sm">Description
                <textarea className={SELECT_STYLE} name="description" maxLength={1000} rows={3} defaultValue={group.description} />
              </label>
              <label className="block text-sm">Cover
                <select className={SELECT_STYLE} name="cover" defaultValue="keep">
                  <option value="keep">Keep current cover</option>
                  <option value="">Automatic cover</option>
                  {covers.map((item) => <option value={item.id} key={item.id}>{item.title || "Untitled"}</option>)}
                </select>
              </label>
              {group.name_locked && <span className="text-xs opacity-70">Name locked</span>}
              {group.cover_locked && <span className="text-xs opacity-70 ml-2">Cover locked</span>}
            </>}
            {["add", "move", "merge"].includes(mode) &&
              <Destination collections={collections} exclude={mode === "merge" ? group.id : null} label="Destination collection" />}
            {mode === "move_studio" && <label className="block text-sm">Destination studio name
              <input className={SELECT_STYLE} name="studio" required maxLength={120} />
            </label>}
            <button type="submit" disabled={pending} className="kv-button">{pending ? "Saving…" : mode === "edit" ? "Save" : TITLES[mode]}</button>
          </form>
        )}
        {mode === "edit" && <div className="flex flex-wrap gap-2 pt-2 border-t border-white/10">
          {group.name_locked && <button type="button" disabled={pending} className="kv-button"
            onClick={() => change({ action: "unlock", id: group.id, name: true })}>Unlock name</button>}
          {group.cover_locked && <button type="button" disabled={pending} className="kv-button"
            onClick={() => change({ action: "unlock", id: group.id, cover: true })}>Unlock cover</button>}
          <button type="button" disabled={pending || index < 1} className="kv-button" onClick={() => reorder(-1)}>Move earlier</button>
          <button type="button" disabled={pending || index < 0 || index >= collections.length - 1}
            className="kv-button" onClick={() => reorder(1)}>Move later</button>
          <button type="button" disabled={pending || collections.length < 2} className="kv-button"
            onClick={() => onEdit("merge", group)}>Merge…</button>
          <button type="button" disabled={pending} className="kv-button" onClick={() => onEdit("move_studio", group)}>Move to studio…</button>
          <button type="button" disabled={pending} className="kv-button text-red-300"
            onClick={() => change({ action: "delete", id: group.id }, "Delete this collection? Its media files will be kept.")}>
            Delete collection
          </button>
        </div>}
      </DialogContent>
    </Dialog>
  );
}
