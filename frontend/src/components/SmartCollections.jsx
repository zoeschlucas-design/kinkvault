import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Clock, TrendingUp } from "lucide-react";
import api, { mediaSrc } from "../lib/api";

// Featured collections, auto-built from KSI concepts ("New this week in <concept>", "Trending <concept>").
// One image card per concept: the row's first real upload as the cover, the concept's real post count.
// Renders nothing until rows arrive and nothing if there are none.
export default function SmartCollections() {
  const [rows, setRows] = useState([]);
  const [counts, setCounts] = useState({});
  useEffect(() => {
    const controller = new AbortController();
    api.get("/home/smart-collections", { signal: controller.signal })
      .then(({ data }) => setRows((data && data.collections) || []))
      .catch(() => {});
    api.get("/concepts", { signal: controller.signal })
      .then(({ data }) => setCounts(Object.fromEntries(((data && data.concepts) || []).map((c) => [c.key, c.count]))))
      .catch(() => {});
    return () => controller.abort();
  }, []);
  const seen = new Set();
  const cards = rows.filter((row) => row.items && row.items.length && !seen.has(row.key) && seen.add(row.key));
  if (!cards.length) return null;
  return (
    <section className="nv-section" aria-labelledby="featured-collections-title" data-testid="smart-collections">
      <div className="nv-section-head">
        <h2 id="featured-collections-title">Featured Collections</h2>
        <Link to="/concepts" className="nv-see-all">See All</Link>
      </div>
      <div className="nv-collection-row">
        {cards.map((row) => {
          const cover = row.items.find((it) => it.thumb_url);
          const count = counts[row.key];
          return (
            <Link key={row.type + row.key} to={"/c/" + encodeURIComponent(row.key)} className="nv-collection-card" data-testid={"smart-row-" + row.type}>
              {cover && <img src={mediaSrc(cover.thumb_url)} alt="" loading="lazy" decoding="async" />}
              <span className="nv-collection-fade" aria-hidden="true" />
              <span className="nv-collection-copy">
                <strong>{row.label}</strong>
                <small>
                  {row.type === "trending" ? <TrendingUp size={12} aria-hidden="true" /> : <Clock size={12} aria-hidden="true" />}
                  {row.type === "trending" ? "Trending" : row.items.length + " new this week"}
                  {typeof count === "number" ? " · " + count.toLocaleString() + " posts" : ""}
                </small>
              </span>
            </Link>
          );
        })}
      </div>
    </section>
  );
}
