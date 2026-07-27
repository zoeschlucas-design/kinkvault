import { useState, useRef } from "react";
import { useNavigate, Link } from "react-router-dom";
import api, { formatApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { UploadCloud, Loader2, X, Film, Image as ImageIcon, Plus, Check, AlertCircle, Link2 } from "lucide-react";
import { toast } from "sonner";

let _uid = 0;
const baseName = (name) => name.replace(/\.[^.]+$/, "");

export default function Upload() {
  const nav = useNavigate();
  const { user } = useAuth();
  const fileRef = useRef();
  const [items, setItems] = useState([]); // {id, file, preview, isVideo, title, status, progress, mediaId, error}
  const [description, setDescription] = useState("");
  const [tags, setTags] = useState("");
  const [uploading, setUploading] = useState(false);

  const addFiles = (fileList) => {
    const arr = Array.from(fileList || []);
    const valid = [];
    for (const f of arr) {
      if (!f.type.startsWith("image") && !f.type.startsWith("video")) {
        toast.error(`Skipped ${f.name} — only images & videos`);
        continue;
      }
      const isVideo = f.type.startsWith("video");
      valid.push({
        id: ++_uid,
        file: f,
        preview: isVideo ? null : URL.createObjectURL(f),
        isVideo,
        title: baseName(f.name).slice(0, 120),
        status: "queued",
        progress: 0,
        mediaId: null,
        error: null,
      });
    }
    if (valid.length) setItems((prev) => [...prev, ...valid]);
  };

  const removeItem = (id) => setItems((prev) => prev.filter((i) => i.id !== id));
  const setTitle = (id, title) => setItems((prev) => prev.map((i) => (i.id === id ? { ...i, title } : i)));
  const patch = (id, p) => setItems((prev) => prev.map((i) => (i.id === id ? { ...i, ...p } : i)));

  const uploadOne = async (item) => {
    patch(item.id, { status: "uploading", progress: 0, error: null });
    const CHUNK = 8 * 1024 * 1024; // 8MB — safely under proxy/Cloudflare body limits
    const total = item.file.size;
    try {
      const { data: init } = await api.post("/upload/init", {
        filename: item.file.name,
        size: total,
        title: item.title.trim() || baseName(item.file.name),
        description,
        tags,
        content_type: item.file.type || null,
      });
      const uploadId = init.upload_id;
      let sent = 0;
      let index = 0;
      for (let start = 0; start < total; start += CHUNK) {
        const blob = item.file.slice(start, Math.min(start + CHUNK, total));
        // retry each chunk up to 3x so a flaky connection doesn't kill the upload
        let attempt = 0;
        while (true) {
          try {
            await api.post(`/upload/chunk/${uploadId}`, blob, {
              params: { index },
              headers: { "Content-Type": "application/octet-stream" },
              timeout: 0,
            });
            break;
          } catch (e) {
            attempt += 1;
            if (attempt >= 3) throw e;
            await new Promise((r) => setTimeout(r, 800 * attempt));
          }
        }
        sent += blob.size;
        index += 1;
        patch(item.id, { progress: Math.max(1, Math.round((sent / total) * 98)) });
      }
      const { data } = await api.post(`/upload/complete/${uploadId}`, {}, { timeout: 0 });
      patch(item.id, { status: "done", progress: 100, mediaId: data.id });
      return true;
    } catch (err) {
      const status = err.response?.status;
      let msg = formatApiError(err.response?.data?.detail);
      if (status === 413) msg = "Too large";
      else if (!err.response) msg = "Connection dropped — retry";
      patch(item.id, { status: "error", error: msg || "Upload failed" });
      return false;
    }
  };

  const submit = async (e) => {
    e.preventDefault();
    const pending = items.filter((i) => i.status === "queued" || i.status === "error");
    if (pending.length === 0) return toast.error("Add at least one file");
    setUploading(true);
    let ok = 0;
    for (const item of pending) {
      const success = await uploadOne(item);
      if (success) ok += 1;
    }
    setUploading(false);
    // read fresh state for navigation
    setItems((prev) => {
      const done = prev.filter((i) => i.status === "done");
      if (done.length === 1) {
        toast.success("Uploaded! Tags generating…");
        setTimeout(() => nav(`/media/${done[0].mediaId}`), 600);
      } else if (done.length > 1) {
        toast.success(`${done.length} files uploaded! AI tags are generating…`);
        setTimeout(() => nav(`/u/${user.username}`), 800);
      }
      return prev;
    });
    if (ok === 0) toast.error("All uploads failed");
  };

  const total = items.length;
  const doneCount = items.filter((i) => i.status === "done").length;

  return (
    <div className="max-w-3xl mx-auto px-4 sm:px-6 pt-20 pb-16">
      <h1 className="font-heading text-4xl sm:text-5xl uppercase tracking-tighter text-white mb-2">Drop your <span className="text-[#A855F7]">media</span></h1>
      <p className="text-[#B0B3B8] text-sm mb-4">Photos &amp; videos — select as many as you want. Tag them well so they get found.</p>
      <Link to="/import" data-testid="upload-goto-import" className="inline-flex items-center gap-2 mb-8 border border-[#A855F7]/40 text-[#c99bff] hover:bg-[#A855F7]/10 hover:border-[#A855F7] transition-colors px-4 py-2 font-heading uppercase tracking-widest text-xs">
        <Link2 size={14} /> Or import from a URL instead
      </Link>

      <form onSubmit={submit} className="space-y-5">
        {total === 0 ? (
          <div
            data-testid="upload-dropzone"
            onClick={() => fileRef.current?.click()}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => { e.preventDefault(); addFiles(e.dataTransfer.files); }}
            className="border-2 border-dashed border-[#393A3D] hover:border-[#1877F2] transition-colors cursor-pointer py-20 flex flex-col items-center justify-center bg-[#242526]"
          >
            <UploadCloud className="text-[#8A8D91] mb-4" size={48} />
            <p className="font-heading uppercase tracking-widest text-sm text-white">Click or drag files</p>
            <p className="font-mono text-[10px] text-[#8A8D91] mt-2">JPG · PNG · GIF · MP4 · WEBM · select multiple</p>
          </div>
        ) : (
          <div className="space-y-3" data-testid="upload-file-list">
            {items.map((it) => (
              <div key={it.id} data-testid={`upload-item-${it.id}`} className="flex gap-3 border border-[#393A3D] bg-[#242526] p-3">
                <div className="w-20 h-20 shrink-0 bg-black border border-[#393A3D] flex items-center justify-center overflow-hidden relative">
                  {it.preview ? (
                    <img src={it.preview} alt="" className="w-full h-full object-cover" />
                  ) : (
                    <Film className="text-[#8A8D91]" size={26} />
                  )}
                  <div className="absolute top-1 left-1 bg-black/70 text-white px-1 py-0.5 font-mono text-[8px] flex items-center gap-0.5">
                    {it.isVideo ? <Film size={8} /> : <ImageIcon size={8} />}
                  </div>
                </div>
                <div className="flex-1 min-w-0">
                  <input
                    data-testid={`upload-item-title-${it.id}`}
                    value={it.title}
                    onChange={(e) => setTitle(it.id, e.target.value)}
                    disabled={it.status === "uploading" || it.status === "done"}
                    placeholder="Title"
                    className="w-full bg-[#3A3B3C] border border-[#393A3D] text-white text-sm px-3 py-2 focus:outline-none focus:border-[#1877F2] rounded-none disabled:opacity-60"
                  />
                  <p className="font-mono text-[10px] text-[#8A8D91] mt-1 truncate">{it.file.name}</p>
                  {it.status === "uploading" && (
                    <div className="mt-2 h-1.5 bg-[#393A3D] overflow-hidden">
                      <div className="h-full bg-[#1877F2] transition-all duration-200" style={{ width: `${it.progress}%` }} />
                    </div>
                  )}
                  {it.status === "error" && <p className="text-[#1877F2] font-mono text-[10px] mt-1 flex items-center gap-1"><AlertCircle size={11} /> {it.error}</p>}
                </div>
                <div className="shrink-0 flex items-center">
                  {it.status === "done" ? (
                    <span className="text-[#3fb950] flex items-center gap-1 font-mono text-[10px]"><Check size={14} /> Done</span>
                  ) : it.status === "uploading" ? (
                    <span className="text-[#1877F2] font-heading text-sm">{it.progress}%</span>
                  ) : (
                    <button type="button" data-testid={`upload-remove-${it.id}`} onClick={() => removeItem(it.id)} className="text-[#8A8D91] hover:text-[#1877F2] transition-colors p-1"><X size={16} /></button>
                  )}
                </div>
              </div>
            ))}

            <button
              type="button"
              data-testid="upload-add-more"
              onClick={() => fileRef.current?.click()}
              className="w-full border border-dashed border-[#393A3D] hover:border-[#1877F2] text-[#B0B3B8] hover:text-white transition-colors py-3 flex items-center justify-center gap-2 font-heading uppercase tracking-widest text-xs"
            >
              <Plus size={15} /> Add more files
            </button>
          </div>
        )}
        <input ref={fileRef} type="file" accept="image/*,video/*" multiple className="hidden" data-testid="file-input" onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />

        <textarea data-testid="upload-description" value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Description applied to all (optional)" rows={2} className="w-full bg-[#3A3B3C] border border-[#393A3D] text-white px-4 py-3 focus:outline-none focus:border-[#1877F2] transition-colors placeholder:text-[#8A8D91] rounded-none resize-none" />
        <div>
          <input data-testid="upload-tags" value={tags} onChange={(e) => setTags(e.target.value)} placeholder="Tags applied to all, comma separated (e.g. leather, bdsm)" className="w-full bg-[#3A3B3C] border border-[#393A3D] text-white px-4 py-3 focus:outline-none focus:border-[#1877F2] transition-colors placeholder:text-[#8A8D91] rounded-none font-mono text-sm" />
          <p className="text-[#8A8D91] font-mono text-[10px] mt-2">Tags + description apply to every file. AI auto-tags each one after upload and gives generic filenames (IMG_1234, VID_0001…) a real title. Videos up to 2.5 hours supported.</p>
        </div>

        {total > 0 && (
          <button data-testid="upload-submit" disabled={uploading} className="w-full bg-[#1877F2] text-white font-heading uppercase tracking-[0.2em] text-sm py-4 hover:bg-[#166FE5] transition-colors disabled:opacity-50 flex items-center justify-center gap-2">
            {uploading ? <><Loader2 className="animate-spin" size={18} /> Uploading {doneCount}/{total}…</> : `Publish ${total} file${total === 1 ? "" : "s"}`}
          </button>
        )}
      </form>
    </div>
  );
}
