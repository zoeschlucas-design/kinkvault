import { Link } from "react-router-dom";
import { Flame } from "lucide-react";

export default function AuthShell({ children }) {
  return (
    <main className="kv-auth-shell">
      <div className="kv-auth-layout">
        <Link to="/" className="kv-auth-brand" aria-label="KinkVault home">
          <span className="kv-brand-mark"><Flame size={20} fill="currentColor" aria-hidden="true" /></span>
          <span className="kv-wordmark">Kink<span>Vault</span></span>
        </Link>
        <div className="kv-auth-panel">{children}</div>
      </div>
    </main>
  );
}
