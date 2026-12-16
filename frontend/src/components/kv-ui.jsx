// Shared Neon Vault UI primitives (Dec 16 2026 redesign). Styles live in components/neon-vault.css.
import { Link } from "react-router-dom";
import { ChevronRight } from "lucide-react";

export function GlassCard({ as: Tag = "div", glow = false, className = "", ...props }) {
  return <Tag className={"nv-card" + (glow ? " nv-card-glow" : "") + (className ? " " + className : "")} {...props} />;
}

export function Pill({ active = false, count, children, className = "", ...props }) {
  return (
    <button type="button" aria-pressed={active} className={"nv-pill" + (active ? " is-active" : "") + (className ? " " + className : "")} {...props}>
      {children}
      {typeof count === "number" && <span className="nv-pill-count">{count.toLocaleString()}</span>}
    </button>
  );
}

export function PillRow({ label, className = "", children, ...props }) {
  return <div role="group" aria-label={label} className={"nv-pill-row" + (className ? " " + className : "")} {...props}>{children}</div>;
}

export function PageHeader({ crumbs = [], title, subtitle, children, className = "" }) {
  return (
    <header className={"nv-page-header" + (className ? " " + className : "")}>
      {crumbs.length > 0 && (
        <nav aria-label="Breadcrumb" className="nv-crumbs">
          {crumbs.map((c, i) => (
            <span key={c.label} className="inline-flex items-center gap-1.5">
              {i > 0 && <ChevronRight size={12} aria-hidden="true" />}
              {c.to ? <Link to={c.to}>{c.label}</Link> : <span>{c.label}</span>}
            </span>
          ))}
        </nav>
      )}
      <h1 className="nv-page-title">{title}</h1>
      {subtitle && <div className="nv-page-sub">{subtitle}</div>}
      {children}
    </header>
  );
}

export function StatTile({ icon: Icon, value, label, onClick, testId }) {
  const body = (
    <>
      {Icon && <Icon size={18} aria-hidden="true" />}
      <span className="nv-stat-value">{typeof value === "number" ? value.toLocaleString() : value}</span>
      <span className="nv-stat-label">{label}</span>
    </>
  );
  return onClick
    ? <button type="button" className="nv-stat" onClick={onClick} data-testid={testId}>{body}</button>
    : <div className="nv-stat" data-testid={testId}>{body}</div>;
}

// Mockup hero: full-bleed art on the right, fading into the page at the bottom and left; title over the dark side.
export function MxHero({ title, sub, crumbs = [], art = "/heroes/hero-87.webp", className = "", children }) {
  return (
    <header className={"mx-hero mx-page-hero" + (className ? " " + className : "")}>
      <img src={art} alt="" aria-hidden="true" className="mx-hero-img mx-hero-art" decoding="async" fetchPriority="high" />
      <div className="mx-hero-fade" aria-hidden="true" />
      <div className="mx-hero-copy">
        {crumbs.length > 0 && (
          <nav aria-label="Breadcrumb" className="mx-crumbs">
            {crumbs.map((c, i) => (
              <span key={c.label} className="inline-flex items-center gap-1.5">
                {i > 0 && <span aria-hidden="true">›</span>}
                {c.to ? <Link to={c.to}>{c.label}</Link> : <span>{c.label}</span>}
              </span>
            ))}
          </nav>
        )}
        <h1 className="mx-title">{title}</h1>
        {sub && <p className="mx-sub">{sub}</p>}
        {children}
      </div>
    </header>
  );
}
