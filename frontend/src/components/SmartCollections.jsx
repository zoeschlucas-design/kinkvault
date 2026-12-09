import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Clock, TrendingUp } from "lucide-react";
import api from "../lib/api";
import MediaCard from "./MediaCard";

// Auto-built rows from KSI concepts: "New this week in <concept>" and "Trending <concept>".
// Renders nothing until rows arrive (no skeletons) and nothing if there are none.
export default function SmartCollections() {
  const [rows, setRows] = useState([]);
  useEffect(() => {
    const controller = new AbortController();
    api.get("/home/smart-collections", { signal: controller.signal })
      .then(({ data }) => setRows((data && data.collections) || []))
      .catch(() => {});
    return () => controller.abort();
  }, []);
  if (!rows.length) return null;
  return (
    <section className="mb-6 space-y-5" data-testid="smart-collections">
      {rows.map((row) => (
        <div key={row.type + row.key} data-testid={"smart-row-" + row.type}>
          <div className="flex items-center justify-between mb-2">
            <h2 className="kv-results-title flex items-center gap-2">
              {row.type === "trending" ? <TrendingUp size={16} /> : <Clock size={16} />}
              {row.title}
            </h2>
            <Link to={"/c/" + encodeURIComponent(row.key)}
              className="font-mono text-[10px] uppercase tracking-wider text-[#A1A1AA] hover:text-[var(--kv-link)]">
              See all
            </Link>
          </div>
          <div className="flex gap-3 overflow-x-auto pb-2 snap-x">
            {row.items.map((it, i) => (
              <div key={it.id} className="shrink-0 w-40 sm:w-48 snap-start">
                <MediaCard item={it} index={i} />
              </div>
            ))}
          </div>
        </div>
      ))}
    </section>
  );
}
