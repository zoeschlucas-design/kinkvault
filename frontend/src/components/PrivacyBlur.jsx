import { useEffect } from "react";
import { useAuth } from "../context/AuthContext";
import "./privacy-blur.css";

// Previews in feeds and grids. Detail pages are not blurred.
export const PREVIEW_SELECTOR = [
  '[data-testid^="media-card-"]',
  '[data-testid^="post-media-"]',
  '[data-testid^="post-set-"]',
  '[data-testid^="fyp-slide-"]',
].join(",");

// Viewer-only display preference: blurs previews until tapped. Changes nobody's data.
export default function PrivacyBlur() {
  const { user } = useAuth();
  const on = Boolean(user?.privacy?.blur_nsfw);
  useEffect(() => {
    document.body.classList.toggle("kv-blur-previews", on);
    if (!on) return undefined;
    const reveal = (event) => {
      const preview = event.target.closest?.(PREVIEW_SELECTOR);
      if (!preview || preview.hasAttribute("data-kv-revealed")) return;
      event.preventDefault();
      event.stopPropagation();
      preview.setAttribute("data-kv-revealed", "");
    };
    document.addEventListener("click", reveal, true);
    return () => {
      document.removeEventListener("click", reveal, true);
      document.body.classList.remove("kv-blur-previews");
    };
  }, [on]);
  return null;
}
