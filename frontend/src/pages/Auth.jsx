import { useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { formatApiError } from "../lib/api";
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

  const oauthSoon = (p) => toast.info(`${p} login coming soon — needs OAuth credentials.`);

  return (
    <div className="min-h-[calc(100vh-4rem)] flex items-center justify-center px-4 py-10">
      <div className="w-full max-w-md fade-up">
        <div className="flex items-center justify-center gap-2 mb-8">
          <Flame className="text-[#e50000]" size={28} strokeWidth={2.5} />
          <span className="font-heading text-3xl uppercase tracking-tighter text-white">Kink<span className="text-[#e50000]">Vault</span></span>
        </div>

        <div className="border border-[#222] bg-[#0a0a0a] p-8">
          <h1 className="font-heading text-3xl uppercase tracking-tight text-white mb-1">{isLogin ? "Log in" : "Join the vault"}</h1>
          <p className="text-[#a0a0a0] text-sm mb-6">{isLogin ? "Welcome back, freak." : "Create your account. 18+ only."}</p>

          {error && <div data-testid="auth-error" className="bg-[#1a0000] border border-[#e50000] text-[#ff6666] text-sm px-4 py-2.5 mb-4 font-mono">{error}</div>}

          <form onSubmit={submit} className="space-y-4">
            {!isLogin && (
              <input data-testid="auth-username" value={username} onChange={(e) => setUsername(e.target.value)} placeholder="Username" required className="w-full bg-[#111] border border-[#222] text-white px-4 py-3 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none" />
            )}
            <input data-testid="auth-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email" required className="w-full bg-[#111] border border-[#222] text-white px-4 py-3 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none" />
            <input data-testid="auth-password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Password" required className="w-full bg-[#111] border border-[#222] text-white px-4 py-3 focus:outline-none focus:border-[#e50000] transition-colors placeholder:text-[#555] rounded-none" />
            <button data-testid="auth-submit" disabled={loading} className="w-full bg-[#e50000] text-white font-heading uppercase tracking-[0.2em] text-sm py-3.5 hover:bg-[#ff1a1a] transition-colors disabled:opacity-50 flex items-center justify-center gap-2">
              {loading ? <Loader2 className="animate-spin" size={18} /> : isLogin ? "Log in" : "Create account"}
            </button>
          </form>

          <div className="flex items-center gap-3 my-5">
            <span className="flex-1 h-px bg-[#222]" />
            <span className="font-mono text-[10px] text-[#555] uppercase">or</span>
            <span className="flex-1 h-px bg-[#222]" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <button data-testid="oauth-google" onClick={() => oauthSoon("Google")} className="border border-[#222] text-[#a0a0a0] hover:text-white hover:border-[#444] transition-colors py-2.5 font-mono text-xs uppercase">Google</button>
            <button data-testid="oauth-discord" onClick={() => oauthSoon("Discord")} className="border border-[#222] text-[#a0a0a0] hover:text-white hover:border-[#444] transition-colors py-2.5 font-mono text-xs uppercase">Discord</button>
          </div>

          <p className="text-center text-sm text-[#a0a0a0] mt-6">
            {isLogin ? "No account? " : "Already in? "}
            <Link to={isLogin ? "/register" : "/login"} className="text-[#e50000] hover:text-[#ff1a1a] font-semibold">{isLogin ? "Join now" : "Log in"}</Link>
          </p>
        </div>
      </div>
    </div>
  );
}
