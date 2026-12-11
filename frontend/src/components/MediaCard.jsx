import { Link } from "react-router-dom";
import { Heart, MessageCircle, Play, Eye, Lock, Layers } from "lucide-react";
import { mediaSrc } from "../lib/api";
import { VerifiedBadge } from "./VerifiedBadge";
import { SaveButton } from "./SaveButton";

export default function MediaCard({ item }) {
  const video = item.media_type === "video";

  return (
    <article className="kv-gallery-card group">
      <Link to={`/media/${item.id}`} data-testid={`media-card-${item.id}`} className="kv-gallery-link" aria-label={item.title || "View media"}>
        <div className="kv-gallery-art">
          {video ? (
            <video
              src={mediaSrc(item.url)}
              poster={item.thumb_url ? mediaSrc(item.thumb_url) : undefined}
              muted loop playsInline preload="none"
              onMouseEnter={(event) => event.currentTarget.play().catch(() => {})}
              onMouseLeave={(event) => { event.currentTarget.pause(); event.currentTarget.currentTime = 0; }}
            />
          ) : (
            <img src={mediaSrc(item.thumb_url || item.url)} alt={item.ai_caption || ""} loading="lazy" decoding="async" />
          )}
          <div className="kv-sweep" />
          <div className="kv-topper" data-testid={`card-topper-${item.id}`} />
          <div data-testid={`card-vignette-${item.id}`} className="kv-gallery-vignette" />
          {item.asset_count > 1 ? (
            <span className="kv-gallery-badge" data-testid={`set-badge-${item.id}`}><Layers size={13} /> {item.asset_count}</span>
          ) : video ? <span className="kv-gallery-badge"><Play size={13} fill="currentColor" /> Video</span> : null}
          {item.is_private && <span className="kv-gallery-draft" data-testid={`draft-badge-${item.id}`}><Lock size={12} /> Draft</span>}
        </div>
        <div className="kv-gallery-caption">
          {item.category && <p className="kv-gallery-category">{item.category}</p>}
          <p className="kv-gallery-title">{item.title || "Untitled post"}</p>
          <p className="kv-gallery-author">
            <span className="truncate">{item.author_display_name || item.author_username}</span>
            <VerifiedBadge show={item.author_verified} size={12} testId={`card-verified-${item.id}`} />
          </p>
          <div className="kv-gallery-stats">
            <span><Heart size={13} aria-hidden="true" /> <span className="sr-only">Likes</span>{item.likes_count ?? 0}</span>
            <span><MessageCircle size={13} aria-hidden="true" /> <span className="sr-only">Comments</span>{item.comments_count ?? 0}</span>
            <span><Eye size={13} aria-hidden="true" /> <span className="sr-only">Views</span>{item.views ?? 0}</span>
          </div>
        </div>
      </Link>
      <SaveButton item={item} />
    </article>
  );
}
