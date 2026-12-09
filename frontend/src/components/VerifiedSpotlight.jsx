import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import api, { mediaSrc } from "../lib/api";
import { VerifiedBadge } from "./VerifiedBadge";
import { BadgeCheck } from "lucide-react";

export function VerifiedSpotlight() {
  const [users, setUsers] = useState(null);
  useEffect(() => {
    api.get("/spotlight/verified", { params: { limit: 8 } }).then(({ data }) => setUsers(data)).catch(() => setUsers([]));
  }, []);
  if (!users) return <section className="mb-8" aria-hidden="true" style={{ minHeight: 213 }} />;
  if (users.length === 0) return null;
  return (
    <section className="mb-8" data-testid="verified-spotlight">
      <div className="flex items-center gap-2 mb-3">
        <BadgeCheck size={20} className="text-[#0066FF]" fill="#0066FF" stroke="#fff" />
        <h2 className="kv-section-title">Verified archivists</h2>
      </div>
      <div className="flex gap-3 overflow-x-auto no-scrollbar pb-1">
        {users.map((u) => (
          <Link key={u.id} to={`/u/${u.username}`} data-testid={`spotlight-${u.username}`}
            className="kv-member-card kv-spotlight-card">
            <div className="kv-spotlight-art">
              {u.thumbs.slice(0, 4).map((t, i) => (
                <img key={i} src={mediaSrc(t)} alt="" className="w-full h-full object-cover" />
              ))}
            </div>
            <div className="kv-spotlight-body">
              <p className="kv-member-name text-sm"><span className="truncate">{u.display_name}</span><VerifiedBadge show size={13} /></p>
              <p className="kv-member-handle truncate">@{u.username} · {u.post_count} post{u.post_count === 1 ? "" : "s"}</p>
            </div>
          </Link>
        ))}
      </div>
    </section>
  );
}
