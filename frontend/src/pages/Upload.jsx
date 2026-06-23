import { useState, useRef } from "react";
import { useNavigate } from "react-router-dom";
import api, { formatApiError } from "../lib/api";
import { UploadCloud, Loader2, X, Film, Image as ImageIcon } from "lucide-react";
import { toast } from "sonner";

export default function Upload() {
  const nav = useNavigate();
  const fileRef = useRef();
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [tags, setTags] = useState("");
  const [loading, setLoading] = useState(false);
  const [progress, setProgress] = useState(0);

  const pick = (f) => {
    if (!f) return;
    if (!f.type.startsWith("image") && !f.type.startsWith("video")) {
      toast.error("Only images and videos allowed");
      return;
    }
    setFile(f);
    setPreview(URL.createObjectURL(f));
  };

  const submit = async (e) => {
    e.preventDefault();
    if (!file) return toast.error("Choose a file");
    if (!title.trim()) return toast.error("Add a title");
    setLoading(true);
    setProgress(0);
    const fd = new FormData();
    fd.append("file", file);
    fd.append("title", title);
    fd.append("description", description);
    fd.append("tags", tags);
    try {
      const { data } = await api.post("/media", fd, {
        headers: { "Content-Type": "multipart/form-data" },
        timeout: 0,
        onUploadProgress: (evt) => {
          if (evt.total) setProgress(Math.round((evt.loaded / evt.total) * 100));
        },
      });
      setProgress(100);
      toast.success("Uploaded!");
      nav(`/media/${data.id}`);
    } catch (err) {
      const status = err.response?.status;
      let msg = formatApiError(err.response?.data?.detail);
      if (status === 413) msg = "File too large — it exceeds the server's upload size limit.";
      else if (!err.response) msg = "Upload failed — the connection dropped or the file exceeded the server limit.";
      else if (status === 502 || status === 504) msg = msg || "Server couldn't process the file (it may be too large).";
      toast.error(msg || "Upload failed");
      console.error("Upload error:", status, err.response?.data || err.message);
    } finally {
      setLoading(false);
    }
  };

  const isVideo = file?.type.startsWith("video");

  return (
    <div className="max-w-3xl mx-auto px-4 sm:px-6 py-10">
      <h1 className="font-heading text-4xl sm:text-5xl uppercase tracking-tighter text-white mb-2">Drop your <span className="text-[#e50000]">media</span></h1>
      <p className="text-[#a0a0a0] text-sm mb-8">Photos &amp; videos. Tag it well so it gets found.</p>

      <form onSubmit={submit} className="space-y-5">
        {!preview ? (
          <div
            data-testid="upload-dropzone"
            onClick={() => fileRef.current?.click()}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => { e.preventDefault(); pick(e.dataTransfer.files[0]); }}
            className="border-2 border-dashed border-[#222] hover:border-[#e50000] transition-colors cursor-pointer py-20 flex flex-col items-center justify-center bg-[#0a0a0a]"
          >
            <UploadCloud className="text-[#555] mb-4" size={48} />
            <p className="font-heading uppercase tracking-widest text-sm text-white">Click or drag a file</p>
            <p className="font-mono text-[10px] text-[#555] mt-2">JPG · PNG · GIF · MP4 · WEBM</p>
          </div>
        ) : (
          <div className="relative border border-[#222] bg-black">
            <button type="button" data-testid="clear-file-btn" onClick={() => { setFile(null); setPreview(null); }} className="absolute top-2 right-2 z-10 bg-black/70 text-white p-2 hover:bg-[#e50000] transition-colors"><X size={16} /></button>
            <div className="absolute top-2 left-2 z-10 bg-black/70 text-white px-2 py-1 font-mono text-[10px] flex items-center gap-1">{isVideo ? <Film size={11} /> : <ImageIcon size={11} />} {isVideo ? "VIDEO" : "PHOTO"}</div>
            {isVideo ? <video src={preview} controls className="w-full max-h-[420px]" /> : <img src={preview} alt="preview" className="w-full max-h-[420px] object-contain" />}
          </div>
        )}
        <input ref={fileRef} type="file" accept="image/*,video/*" className="hidden" data-testid="file-input" onChange={(e) => pick(e.target.files[0])} />

        <input data-testid="upload-title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Title" className="w-full bg-[#111] border border-[#222] text-white px-4 py-3 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none" />
        <textarea data-testid="upload-description" value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Description (optional)" rows={3} className="w-full bg-[#111] border border-[#222] text-white px-4 py-3 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none resize-none" />
        <div>
          <input data-testid="upload-tags" value={tags} onChange={(e) => setTags(e.target.value)} placeholder="Tags, comma separated (e.g. leather, bdsm, bondage)" className="w-full bg-[#111] border border-[#222] text-white px-4 py-3 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none font-mono text-sm" />
          <p className="text-[#555] font-mono text-[10px] mt-2">Tags make your content searchable &amp; indexed. Videos up to 2.5 hours supported.</p>
        </div>

        {loading && (
          <div data-testid="upload-progress" className="border border-[#222] bg-[#0a0a0a] p-4">
            <div className="flex items-center justify-between mb-2">
              <span className="font-mono text-[10px] uppercase tracking-widest text-[#a0a0a0]">{progress < 100 ? "Uploading…" : "Processing…"}</span>
              <span className="font-heading text-lg text-[#e50000]" data-testid="upload-progress-pct">{progress}%</span>
            </div>
            <div className="h-1.5 bg-[#1a1a1a] overflow-hidden">
              <div className="h-full bg-[#e50000] transition-all duration-200" style={{ width: `${progress}%` }} />
            </div>
          </div>
        )}

        <button data-testid="upload-submit" disabled={loading} className="w-full bg-[#e50000] text-white font-heading uppercase tracking-[0.2em] text-sm py-4 hover:bg-[#ff1a1a] transition-colors disabled:opacity-50 flex items-center justify-center gap-2">
          {loading ? <><Loader2 className="animate-spin" size={18} /> {progress < 100 ? `Uploading ${progress}%` : "Finishing…"}</> : "Publish"}
        </button>
      </form>
    </div>
  );
}
