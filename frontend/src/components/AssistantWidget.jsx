import { useState, useRef, useEffect } from "react";
import { useAuth } from "../context/AuthContext";
import { API } from "../lib/api";
import { Sparkles, Send, X, Loader2 } from "lucide-react";

const SUGGESTIONS = [
  "What tags fit a rubber pup at a dungeon?",
  "How do I import a whole channel?",
  "Suggest a search for leather daddies",
];

export default function AssistantWidget() {
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  const [msgs, setMsgs] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const sessionRef = useRef(null);
  const scrollRef = useRef(null);

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [msgs, open]);

  if (!user) return null;

  const send = async (preset) => {
    const text = (preset ?? input).trim();
    if (!text || busy) return;
    setInput("");
    setMsgs((m) => [...m, { role: "user", content: text }, { role: "assistant", content: "" }]);
    setBusy(true);
    try {
      const token = localStorage.getItem("kv_token");
      const res = await fetch(`${API}/ai/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        credentials: "include",
        body: JSON.stringify({ session_id: sessionRef.current, message: text }),
      });
      if (!res.ok || !res.body) throw new Error("stream failed");
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const parts = buf.split("\n\n");
        buf = parts.pop();
        for (const p of parts) {
          const line = p.replace(/^data:\s?/, "").trim();
          if (!line) continue;
          let obj;
          try { obj = JSON.parse(line); } catch { continue; }
          if (obj.session_id) sessionRef.current = obj.session_id;
          if (obj.delta) {
            setMsgs((m) => {
              const c = [...m];
              c[c.length - 1] = { role: "assistant", content: c[c.length - 1].content + obj.delta };
              return c;
            });
          }
        }
      }
    } catch {
      setMsgs((m) => {
        const c = [...m];
        c[c.length - 1] = { role: "assistant", content: (c[c.length - 1].content || "") + "\n\n(Connection error — please try again.)" };
        return c;
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {!open && (
        <button
          data-testid="assistant-fab"
          onClick={() => setOpen(true)}
          aria-label="Open AI assistant"
          className="fixed bottom-20 md:bottom-6 safe-above-nav right-4 md:right-6 z-[70] w-14 h-14 rounded-full bg-[#0066FF] hover:bg-[#0055CC] shadow-[0_8px_30px_rgba(0,102,255,0.5)] flex items-center justify-center text-white transition-all hover:scale-105"
        >
          <Sparkles size={24} />
        </button>
      )}

      {open && (
        <div
          data-testid="assistant-panel"
          className="fixed bottom-20 md:bottom-6 safe-above-nav right-2 md:right-6 z-[70] w-[calc(100vw-1rem)] sm:w-[380px] h-[70vh] sm:h-[560px] max-h-[620px] bg-[#0A0A0A] border border-[#1C1C1F] rounded-2xl shadow-[0_20px_60px_rgba(0,0,0,0.7)] flex flex-col overflow-hidden animate-in slide-in-from-bottom-4 duration-200"
        >
          <div className="flex items-center justify-between px-4 h-14 border-b border-[#1C1C1F] shrink-0 bg-gradient-to-r from-[#0066FF]/15 to-transparent">
            <div className="flex items-center gap-2">
              <span className="w-8 h-8 rounded-full bg-[#0066FF] flex items-center justify-center"><Sparkles size={16} className="text-white" /></span>
              <div className="leading-tight">
                <p className="text-white font-heading uppercase tracking-widest text-xs">Vault AI</p>
                <p className="text-[#52525B] font-mono text-[9px]">your kink concierge</p>
              </div>
            </div>
            <button data-testid="assistant-close" onClick={() => setOpen(false)} className="text-[#52525B] hover:text-white transition-colors"><X size={20} /></button>
          </div>

          <div ref={scrollRef} className="flex-1 overflow-y-auto p-3 space-y-3 custom-scrollbar" data-testid="assistant-messages">
            {msgs.length === 0 && (
              <div className="text-center py-6">
                <p className="text-[#A1A1AA] text-sm mb-4">Ask me anything — finding content, tags, gear, or how to use KinkVault.</p>
                <div className="flex flex-col gap-2">
                  {SUGGESTIONS.map((s) => (
                    <button key={s} data-testid="assistant-suggestion" onClick={() => send(s)} className="text-left text-[#0066FF] hover:text-white border border-[#1C1C1F] hover:border-[#0066FF] rounded-lg px-3 py-2 text-xs transition-colors">{s}</button>
                  ))}
                </div>
              </div>
            )}
            {msgs.map((m, i) => (
              <div key={i} data-testid={`assistant-message-${m.role}`} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
                <div className={`max-w-[85%] px-3 py-2 rounded-2xl text-sm whitespace-pre-wrap ${m.role === "user" ? "bg-[#0066FF] text-white rounded-br-sm" : "bg-[#141414] text-[#E4E6EB] border border-[#1C1C1F] rounded-bl-sm"}`}>
                  {m.content || (busy && i === msgs.length - 1 ? <Loader2 size={14} className="animate-spin" /> : "")}
                </div>
              </div>
            ))}
          </div>

          <div className="border-t border-[#1C1C1F] p-2.5 shrink-0">
            <div className="flex items-end gap-2">
              <textarea
                data-testid="assistant-input"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
                rows={1}
                placeholder="Message Vault AI…"
                className="flex-1 resize-none bg-[#141414] border border-[#1C1C1F] text-white px-3 py-2 rounded-xl focus:outline-none focus:border-[#0066FF] text-sm placeholder:text-[#52525B] max-h-28"
              />
              <button data-testid="assistant-send" onClick={() => send()} disabled={busy || !input.trim()} className="w-10 h-10 shrink-0 rounded-xl bg-[#0066FF] hover:bg-[#0055CC] disabled:opacity-40 flex items-center justify-center text-white transition-colors">
                {busy ? <Loader2 size={17} className="animate-spin" /> : <Send size={17} />}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
