import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import api from "../lib/api";
import MediaCard from "../components/MediaCard";
import { Loader2, Hash } from "lucide-react";

export default function ConceptPage() {
  const { key } = useParams();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    api.get(`/c/${key}`)
      .then(({ data }) => setData(data))
      .catch(() => setData(null))
      .finally(() => setLoading(false));
    document.title = `${key} — KinkVault`;
  }, [key]);

  if (loading) return <div className="flex justify-center py-32"><Loader2 className="animate-spin text-[#00E5FF]" size={30} /></div>;
  if (!data) return <div className="text-center py-32 text-[#52525B] font-mono text-sm" data-testid="concept-404">Concept not found.</div>;

  return (
    <div className="max-w-[1200px] mx-auto px-4 sm:px-6 pt-16 pb-16" data-testid="concept-page">
      <div className="flex items-center gap-3 mb-1">
        <span className="w-10 h-10 rounded-xl flex items-center justify-center bg-[#00E5FF]/12 border border-[#00E5FF]/25"><Hash size={20} className="text-[#00E5FF]" /></span>
        <h1 className="font-heading text-4xl sm:text-5xl uppercase tracking-tighter text-white">{data.concept.label}</h1>
        <span className="text-[10px] font-mono uppercase tracking-widest text-[#00E5FF] bg-[#00E5FF]/10 border border-[#00E5FF]/25 px-2 py-0.5 rounded-full">{data.concept.kind}</span>
      </div>
      <p className="text-[#A1A1AA] text-sm mb-8">{data.count} items · understood by the Semantic Index{data.concept.synonyms?.length ? ` · also: ${data.concept.synonyms.slice(0, 6).join(", ")}` : ""}</p>
      {data.items.length ? (
        <div className="columns-2 sm:columns-3 lg:columns-4 xl:columns-5 gap-2 sm:gap-3" data-testid="concept-grid">
          {data.items.map((it, i) => <MediaCard key={it.id} item={it} index={i} />)}
        </div>
      ) : (
        <div className="border border-dashed border-[#1C1C1F] rounded-2xl py-20 text-center text-[#52525B] font-mono text-xs uppercase tracking-widest">Nothing indexed for this concept yet</div>
      )}
    </div>
  );
}
