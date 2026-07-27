import { useState, useEffect } from "react";
import { useNavigate, Link, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { API, formatApiError } from "../lib/api";
import { Flame, Loader2 } from "lucide-react";
import { toast } from "sonner";

export default function Auth({ mode }) {
  const isLogin = mode === "login";
  const { login, register } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [username, setUsername] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [params] = useSearchParams();

  useEffect(() => {
    const err = params.get("error");
    if (err) toast.error(`${err === "google" ? "Google" : "Discord"} sign-in failed. Try again.`);
  }, [params]);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      if (isLogin) await login(email, password);
      else await register(email, password, username);
      toast.success(isLogin ? "Welcome back" : "Account created");
      nav("/");
    } catch (err) {
      setError(formatApiError(err.response?.data?.detail) || err.message);
    } finally {
      setLoading(false);
    }
  };

  const oauth = (p) => { window.location.href = `${API}/auth/${p}/start`; };

  return (
    <div className="min-h-[calc(100vh-4rem)] flex items-center justify-center px-4 py-10">
      <div className="w-full max-w-md fade-up">
        <div className="flex items-center justify-center gap-2 mb-8">
          <Flame className="text-[#1877F2]" size={28} strokeWidth={2.5} />
          <span className="font-heading text-3xl uppercase tracking-tighter text-white">Kink<span className="text-[#1877F2]">Vault</span></span>
        </div>

        <div className="border border-[#393A3D] bg-[#242526] p-8">
          <h1 className="font-heading text-3xl uppercase tracking-tight text-white mb-1">{isLogin ? "Log in" : "Join the vault"}</h1>
          <p className="text-[#B0B3B8] text-sm mb-6">{isLogin ? "Welcome back, freak." : "Create your account. 18+ only."}</p>

          {error && <div data-testid="auth-error" className="bg-[#263951] border border-[#1877F2] text-[#ff6666] text-sm px-4 py-2.5 mb-4 font-mono">{error}</div>}

          <form onSubmit={submit} className="space-y-4">
            {!isLogin && (
              <input data-testid="auth-username" value={username} onChange={(e) => setUsername(e.target.value)} placeholder="Username" required className="w-full bg-[#3A3B3C] border border-[#393A3D] text-white px-4 py-3 focus:outline-none focus:border-[#1877F2] transition-colors placeholder:text-[#8A8D91] rounded-none" />
            )}
            <input data-testid="auth-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email" required className="w-full bg-[#3A3B3C] border border-[#393A3D] text-white px-4 py-3 focus:outline-none focus:border-[#1877F2] transition-colors placeholder:text-[#8A8D91] rounded-none" />
            <input data-testid="auth-password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Password" required className="w-full bg-[#3A3B3C] border border-[#393A3D] text-white px-4 py-3 focus:outline-none focus:border-[#1877F2] transition-colors placeholder:text-[#8A8D91] rounded-none" />
            <button data-testid="auth-submit" disabled={loading} className="w-full bg-[#1877F2] text-white font-heading uppercase tracking-[0.2em] text-sm py-3.5 hover:bg-[#166FE5] transition-colors disabled:opacity-50 flex items-center justify-center gap-2">
              {loading ? <Loader2 className="animate-spin" size={18} /> : isLogin ? "Log in" : "Create account"}
            </button>
          </form>

          <div className="flex items-center gap-3 my-5">
            <span className="flex-1 h-px bg-[#393A3D]" />
            <span className="font-mono text-[10px] text-[#8A8D91] uppercase">or</span>
            <span className="flex-1 h-px bg-[#393A3D]" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <button data-testid="oauth-google" onClick={() => oauth("google")} className="flex items-center justify-center gap-2 border border-[#393A3D] text-[#B0B3B8] hover:text-white hover:border-[#4E4F50] transition-colors py-2.5 font-mono text-xs uppercase">
              <svg width="15" height="15" viewBox="0 0 24 24"><path fill="#EA4335" d="M12 10.8v3.6h5.1c-.2 1.3-1.6 3.9-5.1 3.9-3.1 0-5.6-2.5-5.6-5.7s2.5-5.7 5.6-5.7c1.8 0 2.9.7 3.6 1.4l2.5-2.4C16.5 3.9 14.5 3 12 3 6.9 3 3 7 3 12s3.9 9 9 9c5.2 0 8.6-3.6 8.6-8.7 0-.6-.1-1-.2-1.5H12z"/></svg>
              Google
            </button>
            <button data-testid="oauth-discord" onClick={() => oauth("discord")} className="flex items-center justify-center gap-2 border border-[#393A3D] text-[#B0B3B8] hover:text-white hover:border-[#4E4F50] transition-colors py-2.5 font-mono text-xs uppercase">
              <svg width="15" height="15" viewBox="0 0 24 24"><path fill="#5865F2" d="M20.3 4.4A19.8 19.8 0 0 0 15.4 3l-.3.5c1.7.4 2.9 1 4.1 1.8a16.6 16.6 0 0 0-14.4 0C6 4.5 7.2 3.9 8.9 3.5L8.6 3a19.8 19.8 0 0 0-4.9 1.4C1.3 8 0.6 11.5.9 14.9A19.9 19.9 0 0 0 6.9 18l.5-.7c-1-.3-2-.8-2.8-1.4l.5-.4a14.2 14.2 0 0 0 12 0l.5.4c-.9.6-1.8 1-2.8 1.4l.5.7a19.9 19.9 0 0 0 6-3.1c.4-4-.7-7.4-3-10.5zM8.5 13c-1 0-1.7-.9-1.7-1.9s.8-1.9 1.7-1.9 1.7.9 1.7 1.9-.7 1.9-1.7 1.9zm7 0c-1 0-1.7-.9-1.7-1.9s.8-1.9 1.7-1.9 1.7.9 1.7 1.9-.7 1.9-1.7 1.9z"/></svg>
              Discord
            </button>
          </div>

          <p className="text-center text-sm text-[#B0B3B8] mt-6">
            {isLogin ? "No account? " : "Already in? "}
            <Link to={isLogin ? "/register" : "/login"} className="text-[#1877F2] hover:text-[#166FE5] font-semibold">{isLogin ? "Join now" : "Log in"}</Link>
          </p>
        </div>
      </div>
    </div>
  );
}
