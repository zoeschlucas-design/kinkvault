import { useState, useEffect, useRef, useCallback } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import api, { mediaSrc, avatarSrc, formatApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import NewChatModal from "../components/NewChatModal";
import { Plus, Send, ImagePlus, Loader2, ArrowLeft, Users, MessageCircle, X } from "lucide-react";
import { toast } from "sonner";

export default function Chat() {
  const { id } = useParams();
  const nav = useNavigate();
  const { user } = useAuth();
  const [convos, setConvos] = useState([]);
  const [loadingList, setLoadingList] = useState(true);
  const [showNew, setShowNew] = useState(false);

  const loadList = useCallback(async () => {
    try {
      const { data } = await api.get("/conversations");
      setConvos(data);
    } finally { setLoadingList(false); }
  }, []);

  useEffect(() => { loadList(); }, [loadList]);
  useEffect(() => {
    const t = setInterval(loadList, 10000);
    return () => clearInterval(t);
  }, [loadList]);

  return (
    <div className="max-w-[1500px] mx-auto px-0 sm:px-6 lg:px-8 pt-16 sm:pt-20 sm:pb-6">
      <div className="flex h-[calc(100dvh-4.5rem)] sm:h-[calc(100dvh-6.5rem)] border border-[#1C1C1F] bg-[#0A0A0A] overflow-hidden">
        {/* Conversation list */}
        <div className={`w-full sm:w-[320px] shrink-0 border-r border-[#1C1C1F] flex flex-col ${id ? "hidden sm:flex" : "flex"}`}>
          <div className="flex items-center justify-between px-4 h-14 border-b border-[#1C1C1F] shrink-0">
            <h1 className="font-heading uppercase tracking-widest text-sm text-white flex items-center gap-2"><MessageCircle size={16} className="text-[#0066FF]" /> Messages</h1>
            <button data-testid="new-chat-btn" onClick={() => setShowNew(true)} className="bg-[#0066FF] text-white p-2 hover:bg-[#0055CC] transition-colors" title="New chat"><Plus size={16} /></button>
          </div>
          <div className="flex-1 overflow-y-auto" data-testid="conversation-list">
            {loadingList ? (
              <div className="flex justify-center py-10"><Loader2 className="animate-spin text-[#0066FF]" size={24} /></div>
            ) : convos.length === 0 ? (
              <div className="text-center py-16 px-4">
                <p className="font-heading uppercase text-[#2A2A2E] text-xl mb-2">No chats yet</p>
                <p className="text-[#52525B] text-xs mb-4">Start a direct message or create a group.</p>
                <button onClick={() => setShowNew(true)} className="bg-[#0066FF] text-white font-heading uppercase tracking-widest text-xs px-5 py-2.5 hover:bg-[#0055CC] transition-colors">New chat</button>
              </div>
            ) : (
              convos.map((c) => (
                <Link key={c.id} to={`/chat/${c.id}`} data-testid={`conversation-item-${c.id}`}
                  className={`flex items-center gap-3 px-4 py-3 border-b border-[#0A0A0A] transition-colors ${id === c.id ? "bg-[#0A2540]" : "hover:bg-[#141414]"}`}>
                  <ConvAvatar c={c} />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-white text-sm font-semibold truncate">{c.title}</p>
                      {c.type === "group" && <Users size={12} className="text-[#52525B] shrink-0" />}
                    </div>
                    <p className="font-mono text-[10px] text-[#52525B] truncate">{c.last_message_preview || "No messages yet"}</p>
                  </div>
                  {c.unread > 0 && <span className="min-w-[20px] h-5 px-1.5 bg-[#0066FF] text-white text-[10px] font-mono flex items-center justify-center rounded-full">{c.unread}</span>}
                </Link>
              ))
            )}
          </div>
        </div>

        {/* Thread */}
        <div className={`flex-1 min-w-0 ${id ? "flex" : "hidden sm:flex"} flex-col`}>
          {id ? <Thread key={id} convId={id} me={user} onActivity={loadList} /> : (
            <div className="flex-1 flex flex-col items-center justify-center text-center px-6">
              <MessageCircle size={48} className="text-[#1C1C1F] mb-4" />
              <p className="font-heading uppercase text-[#2A2A2E] text-2xl">Select a conversation</p>
              <p className="text-[#52525B] text-sm mt-2">Or start a new one to get chatting.</p>
            </div>
          )}
        </div>
      </div>

      {showNew && <NewChatModal onClose={() => setShowNew(false)} onCreated={loadList} />}
    </div>
  );
}

function ConvAvatar({ c }) {
  if (c.avatar_url) return <img src={avatarSrc(c.avatar_url)} alt={c.title} className="w-11 h-11 object-cover border border-[#2A2A2E] shrink-0" />;
  if (c.type === "group") return <div className="w-11 h-11 bg-[#1C1C1F] border border-[#2A2A2E] flex items-center justify-center text-[#0066FF] shrink-0"><Users size={18} /></div>;
  return <div className="w-11 h-11 bg-[#0066FF] flex items-center justify-center font-heading text-white shrink-0">{c.title?.[0]?.toUpperCase()}</div>;
}

function Thread({ convId, me, onActivity }) {
  const nav = useNavigate();
  const [conv, setConv] = useState(null);
  const [messages, setMessages] = useState([]);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [uploadPct, setUploadPct] = useState(null);
  const fileRef = useRef();
  const scrollRef = useRef();
  const lastTs = useRef(null);

  const scrollToBottom = () => {
    requestAnimationFrame(() => { if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight; });
  };

  useEffect(() => {
    let active = true;
    setMessages([]); lastTs.current = null;
    api.get(`/conversations/${convId}`).then(({ data }) => { if (active) setConv(data); }).catch(() => nav("/chat"));
    api.get(`/conversations/${convId}/messages`).then(({ data }) => {
      if (!active) return;
      setMessages(data);
      if (data.length) lastTs.current = data[data.length - 1].created_at;
      scrollToBottom();
      api.post(`/conversations/${convId}/read`).then(onActivity).catch(() => {});
    });
    return () => { active = false; };
  }, [convId, nav]);

  useEffect(() => {
    const poll = async () => {
      if (!lastTs.current) return;
      try {
        const { data } = await api.get(`/conversations/${convId}/messages`, { params: { after: lastTs.current } });
        if (data.length) {
          setMessages((prev) => {
            const seen = new Set(prev.map((m) => m.id));
            return [...prev, ...data.filter((d) => !seen.has(d.id))];
          });
          lastTs.current = data[data.length - 1].created_at;
          scrollToBottom();
          api.post(`/conversations/${convId}/read`).then(onActivity).catch(() => {});
        }
      } catch (e) { console.error("chat poll failed", e); }
    };
    const t = setInterval(poll, 3000);
    return () => clearInterval(t);
  }, [convId, onActivity]);

  const appendOwn = (msg) => {
    setMessages((prev) => prev.find((m) => m.id === msg.id) ? prev : [...prev, msg]);
    lastTs.current = msg.created_at;
    scrollToBottom();
    onActivity && onActivity();
  };

  const sendText = async (e) => {
    e.preventDefault();
    if (!text.trim()) return;
    setSending(true);
    try {
      const { data } = await api.post(`/conversations/${convId}/messages`, { text });
      setText("");
      appendOwn(data);
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail));
    } finally { setSending(false); }
  };

  const sendImage = async (file) => {
    if (!file) return;
    if (!file.type.startsWith("image")) return toast.error("Only images can be sent");
    if (file.size > 500 * 1024 * 1024) return toast.error("Image exceeds the 500 MB limit");
    setUploadPct(0);
    const fd = new FormData();
    fd.append("file", file);
    try {
      const { data } = await api.post(`/conversations/${convId}/attachment`, fd, {
        headers: { "Content-Type": "multipart/form-data" }, timeout: 0,
        onUploadProgress: (evt) => { if (evt.total) setUploadPct(Math.round((evt.loaded / evt.total) * 100)); },
      });
      appendOwn(data);
    } catch (err) {
      toast.error(formatApiError(err.response?.data?.detail) || "Upload failed");
    } finally { setUploadPct(null); }
  };

  if (!conv) return <div className="flex-1 flex items-center justify-center"><Loader2 className="animate-spin text-[#0066FF]" size={28} /></div>;

  return (
    <>
      <div className="flex items-center gap-3 px-4 h-14 border-b border-[#1C1C1F] shrink-0">
        <button onClick={() => nav("/chat")} className="sm:hidden text-[#A1A1AA] hover:text-white" data-testid="thread-back-btn"><ArrowLeft size={18} /></button>
        <ConvAvatar c={conv} />
        <div className="min-w-0">
          <p data-testid="thread-title" className="text-white text-sm font-semibold truncate">{conv.title}</p>
          <p className="font-mono text-[10px] text-[#52525B] truncate">
            {conv.type === "group" ? `${conv.member_count} members · ${conv.members.map((m) => "@" + m.username).slice(0, 4).join(", ")}` : `@${conv.members.find((m) => m.id !== me.id)?.username || ""}`}
          </p>
        </div>
      </div>

      <div ref={scrollRef} className="flex-1 overflow-y-auto p-4 space-y-3" data-testid="messages-container">
        {messages.length === 0 && <p className="text-center text-[#52525B] font-mono text-xs py-10">Say hello 👋</p>}
        {messages.map((m) => {
          const own = m.sender_id === me.id;
          return (
            <div key={m.id} data-testid={`message-${m.id}`} className={`flex gap-2 ${own ? "flex-row-reverse" : ""}`}>
              {!own && (m.sender_avatar ? <img src={avatarSrc(m.sender_avatar)} alt="" className="w-7 h-7 object-cover border border-[#1C1C1F] shrink-0 self-end" /> : <div className="w-7 h-7 bg-[#1C1C1F] border border-[#1C1C1F] flex items-center justify-center font-heading text-[#A1A1AA] text-[10px] shrink-0 self-end">{m.sender_username?.[0]?.toUpperCase()}</div>)}
              <div className={`max-w-[78%] ${own ? "items-end" : "items-start"} flex flex-col`}>
                {!own && conv.type === "group" && <span className="font-mono text-[9px] text-[#52525B] mb-0.5 px-1">@{m.sender_username}</span>}
                <div className={`px-3 py-2 text-sm ${own ? "bg-[#0066FF] text-white" : "bg-[#1C1C1F] text-[#FFFFFF] border border-[#1C1C1F]"}`}>
                  {m.attachment_url && (
                    <a href={mediaSrc(m.attachment_url)} target="_blank" rel="noreferrer" className="block mb-1">
                      <img src={mediaSrc(m.attachment_url)} alt={m.attachment_name} className="max-w-full max-h-72 object-contain bg-black" />
                    </a>
                  )}
                  {m.text && <p className="whitespace-pre-wrap break-words">{m.text}</p>}
                </div>
                <span className="font-mono text-[9px] text-[#52525B] mt-0.5 px-1">{new Date(m.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
              </div>
            </div>
          );
        })}
      </div>

      {uploadPct !== null && (
        <div className="px-4 py-2 border-t border-[#1C1C1F]" data-testid="chat-upload-progress">
          <div className="flex items-center justify-between mb-1"><span className="font-mono text-[10px] text-[#A1A1AA] uppercase">Sending image…</span><span className="font-heading text-[#0066FF] text-sm">{uploadPct}%</span></div>
          <div className="h-1 bg-[#1C1C1F]"><div className="h-full bg-[#0066FF] transition-all duration-200" style={{ width: `${uploadPct}%` }} /></div>
        </div>
      )}

      <form onSubmit={sendText} className="flex items-center gap-2 p-3 border-t border-[#1C1C1F] shrink-0">
        <input ref={fileRef} type="file" accept="image/*" className="hidden" data-testid="chat-file-input" onChange={(e) => { sendImage(e.target.files[0]); e.target.value = ""; }} />
        <button type="button" data-testid="chat-image-btn" onClick={() => fileRef.current?.click()} className="text-[#A1A1AA] hover:text-[#0066FF] transition-colors p-2 shrink-0" title="Send image (up to 500MB)"><ImagePlus size={20} /></button>
        <input data-testid="chat-message-input" value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a message…" className="flex-1 bg-[#141414] border border-[#1C1C1F] text-white text-sm px-4 py-2.5 focus:outline-none focus:border-[#0066FF] rounded-xl placeholder:text-[#52525B]" />
        <button type="submit" data-testid="chat-send-btn" disabled={sending || !text.trim()} className="bg-[#0066FF] text-white px-4 py-2.5 hover:bg-[#0055CC] transition-colors disabled:opacity-40 shrink-0">{sending ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />}</button>
      </form>
    </>
  );
}
