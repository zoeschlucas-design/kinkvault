import { useState, useEffect, useRef, useCallback } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import api, { mediaSrc, avatarSrc, formatApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { OnlineDot } from "../components/OnlineDot";
import { ReadReceipt } from "../components/ActivityStatus";
import { useFitHeight } from "../lib/useFitHeight";
import NewChatModal from "../components/NewChatModal";
import { VerifiedBadge } from "../components/VerifiedBadge";
import { Send, ImagePlus, Loader2, ArrowLeft, Users, MessageCircle, Search, SquarePen, MessageSquare, Mail, Ban, SlidersHorizontal, ChevronRight } from "lucide-react";
import { toast } from "sonner";

function shortTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  const s = (Date.now() - d.getTime()) / 1000;
  if (s < 86400 && d.getDate() === new Date().getDate()) return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (s < 604800) return d.toLocaleDateString([], { weekday: "short" });
  return d.toLocaleDateString([], { month: "short", day: "numeric" });
}

function dayLabel(iso) {
  const d = new Date(iso);
  const today = new Date();
  const y = new Date(); y.setDate(today.getDate() - 1);
  if (d.toDateString() === today.toDateString()) return "Today";
  if (d.toDateString() === y.toDateString()) return "Yesterday";
  return d.toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
}


// iOS Safari pans the whole layout viewport when the keyboard opens, which drags a
// document-flow chat (and its composer) up under the keyboard. On phones, pin the chat box to
// the visual viewport with position: fixed and snap any document scroll back to 0.
function useMobileChatViewport(boxRef, enabled) {
  useEffect(() => {
    if (!enabled || typeof window === "undefined" || !window.matchMedia) return undefined;
    const mq = window.matchMedia("(max-width: 639px)");
    const vv = window.visualViewport;
    const html = document.documentElement;
    const body = document.body;
    let raf = 0;
    let active = false;
    const saved = {};
    const resetDoc = () => {
      if (window.scrollY || window.pageYOffset || html.scrollTop || body.scrollTop) {
        window.scrollTo(0, 0);
        html.scrollTop = 0;
        body.scrollTop = 0;
      }
    };
    const apply = () => {
      const el = boxRef.current;
      if (!el) return;
      const h = vv ? vv.height : window.innerHeight;
      const top = vv ? vv.offsetTop : 0;
      el.style.setProperty("--kv-vvh", Math.round(h) + "px");
      el.style.setProperty("--kv-vvtop", Math.round(top) + "px");
      const keyboard = !!vv && window.innerHeight - vv.height > 120;
      el.classList.toggle("kv-chat-keyboard", keyboard);
      resetDoc();
    };
    const schedule = () => {
      if (raf) return;
      raf = requestAnimationFrame(() => { raf = 0; apply(); });
    };
    const lock = () => {
      if (active) return;
      active = true;
      const el = boxRef.current;
      if (!el) { active = false; return; }
      saved.htmlOverflow = html.style.overflow;
      saved.bodyOverflow = body.style.overflow;
      saved.htmlOverscroll = html.style.overscrollBehavior;
      saved.bodyOverscroll = body.style.overscrollBehavior;
      html.style.overflow = "hidden";
      body.style.overflow = "hidden";
      html.style.overscrollBehavior = "none";
      body.style.overscrollBehavior = "none";
      el.classList.add("kv-chat-fixed");
      apply();
      vv?.addEventListener("resize", schedule);
      vv?.addEventListener("scroll", schedule);
      window.addEventListener("scroll", schedule, { passive: true });
      window.addEventListener("orientationchange", schedule);
      document.addEventListener("focusin", schedule);
      document.addEventListener("focusout", schedule);
    };
    const unlock = () => {
      if (!active) return;
      active = false;
      const el = boxRef.current;
      if (el) {
        el.classList.remove("kv-chat-fixed", "kv-chat-keyboard");
        el.style.removeProperty("--kv-vvh");
        el.style.removeProperty("--kv-vvtop");
      }
      html.style.overflow = saved.htmlOverflow;
      body.style.overflow = saved.bodyOverflow;
      html.style.overscrollBehavior = saved.htmlOverscroll;
      body.style.overscrollBehavior = saved.bodyOverscroll;
      vv?.removeEventListener("resize", schedule);
      vv?.removeEventListener("scroll", schedule);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("orientationchange", schedule);
      document.removeEventListener("focusin", schedule);
      document.removeEventListener("focusout", schedule);
    };
    const sync = () => (mq.matches ? lock() : unlock());
    sync();
    if (mq.addEventListener) mq.addEventListener("change", sync);
    return () => {
      if (mq.removeEventListener) mq.removeEventListener("change", sync);
      unlock();
      if (raf) cancelAnimationFrame(raf);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled]);
}

export default function Chat() {
  const { id } = useParams();
  const [convos, setConvos] = useState([]);
  const [loadingList, setLoadingList] = useState(true);
  const [showNew, setShowNew] = useState(false);
  const [filter, setFilter] = useState("");
  const [inbox, setInbox] = useState("all");
  const [unreadFirst, setUnreadFirst] = useState(false);
  const [blocked, setBlocked] = useState(null);
  useEffect(() => {
    if (inbox !== "blocked" || blocked) return;
    api.get("/me/blocks").then(({ data }) => setBlocked(Array.isArray(data) ? data : [])).catch(() => setBlocked([]));
  }, [inbox, blocked]);
  const pendingList = useRef(false);

  const loadList = useCallback(async () => {
    if (document.hidden || pendingList.current) return;
    pendingList.current = true;
    try {
      const { data } = await api.get("/conversations");
      setConvos(data);
    } catch { /* keep last list */ } finally { pendingList.current = false; setLoadingList(false); }
  }, []);

  useEffect(() => {
    loadList();
    const t = setInterval(loadList, 15000);
    document.addEventListener("visibilitychange", loadList);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", loadList); };
  }, [loadList]);

  const shown = convos.filter(c => (inbox === "all" || (inbox === "unread" ? c.unread > 0 : c.type === "group")) && (!filter || (c.title || "").toLowerCase().includes(filter.trim().toLowerCase())));
  if (unreadFirst) shown.sort((a, b) => (b.unread > 0) - (a.unread > 0));
  const unreadChats = convos.filter((c) => c.unread > 0).length;
  const [fitRef, boxH] = useFitHeight();
  const chatBoxRef = useRef(null);
  const boxRef = useCallback((node) => { chatBoxRef.current = node; fitRef(node); }, [fitRef]);
  useMobileChatViewport(chatBoxRef, !!id);

  return (
    <div className="max-w-[1200px] mx-auto px-0 sm:px-6 lg:px-8 sm:pt-4 sm:pb-6" data-testid="chat-page">
      <div ref={boxRef} style={boxH ? { height: boxH } : undefined} className={`kv-message-shell ${id ? "kv-message-thread" : "kv-message-inbox"} flex h-[calc(100dvh-8.5rem)] md:h-[calc(100dvh-6.5rem)] sm:border sm:border-white/10 sm:rounded-2xl bg-[#03070D] overflow-hidden`}>
        <aside className={`kv-message-sidebar w-full sm:w-[320px] shrink-0 border-r border-white/10 flex flex-col bg-[#08192D] ${id ? "hidden sm:flex" : "flex"}`}>
          <div className="kv-message-heading mx-msg-head">
            <h1 className="mx-title">Messages</h1>
            <button data-testid="new-chat-btn" onClick={() => setShowNew(true)} className="mx-compose" aria-label="New chat"><SquarePen size={19} /></button>
          </div>
          <div className="kv-inbox-filters mx-msg-tabs" role="group" aria-label="Conversation filters">
            {[["all", "Chats", MessageSquare], ["unread", "Unread", Mail], ["group", "Groups", Users], ["blocked", "Blocked", Ban]].map(([key, label, Ic]) => (
              <button type="button" key={key} aria-pressed={inbox === key} onClick={() => setInbox(key)} data-testid={"inbox-tab-" + key}>
                <Ic size={14} aria-hidden="true" />{label}
                {key === "unread" && unreadChats > 0 && <span className="mx-tab-badge" aria-label={unreadChats + " unread"}>{unreadChats}</span>}
              </button>
            ))}
          </div>
          <div className="mx-msg-search">
            <label className="mx-search">
              <Search size={15} aria-hidden="true" />
              <input data-testid="chat-search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Search messages..." aria-label="Search conversations" />
            </label>
            <button type="button" className={"mx-sq" + (unreadFirst ? " is-active" : "")} aria-pressed={unreadFirst} aria-label="Show unread conversations first" onClick={() => setUnreadFirst((v) => !v)} data-testid="chat-unread-first"><SlidersHorizontal size={16} /></button>
          </div>
          <div className="flex-1 min-h-0 overflow-y-auto custom-scrollbar" data-testid="conversation-list">
            {inbox === "blocked" ? (
              blocked === null ? <div className="flex justify-center py-10"><Loader2 className="animate-spin text-[#0066FF]" size={24} /></div>
              : blocked.length === 0 ? <div className="text-center py-16 px-4" data-testid="chat-blocked-empty"><Ban size={30} className="mx-auto text-[#334155] mb-3" /><p className="text-white font-semibold">You haven’t blocked anyone</p></div>
              : blocked.map((b) => (
                <Link key={b.id} to={"/u/" + b.username} className="aurora-conversation mx-conv" data-testid={"blocked-user-" + b.id}>
                  {b.avatar_url ? <img src={avatarSrc(b.avatar_url)} alt="" className="mx-conv-avatar" /> : <span className="mx-conv-avatar mx-conv-fallback">{(b.username || "?")[0].toUpperCase()}</span>}
                  <span className="mx-conv-body"><span className="mx-conv-name">{b.display_name || b.username}</span><span className="mx-conv-preview">@{b.username} · Blocked</span></span>
                  <ChevronRight size={18} className="mx-conv-chev" aria-hidden="true" />
                </Link>
              ))
            ) : loadingList ? (
              <div className="flex justify-center py-10"><Loader2 className="animate-spin text-[#0066FF]" size={24} /></div>
            ) : shown.length === 0 ? (
              <div className="text-center py-16 px-4" data-testid="chat-empty">
                <MessageCircle size={32} className="mx-auto text-[#334155] mb-3" />
                <p className="text-white font-semibold mb-4">{filter ? "No matches" : inbox === "unread" ? "You’re all caught up" : inbox === "group" ? "No group chats" : "No chats yet"}</p>
                {!filter && inbox === "all" && <button onClick={() => setShowNew(true)} className="bg-[#0066FF] hover:bg-[#0052CC] text-white font-semibold text-sm px-5 py-2 rounded-full transition-colors">Start a chat</button>}
              </div>
            ) : shown.map((c) => (
              <Link key={c.id} to={`/chat/${c.id}`} data-testid={`conversation-item-${c.id}`}
                className={`aurora-conversation mx-conv ${c.unread > 0 ? "kv-conversation-unread" : ""} ${id === c.id ? "is-current" : ""}`}>
                <ConvAvatar c={c} size="mx-conv-avatar" />
                <span className="mx-conv-body">
                  <span className="mx-conv-top">
                    <span className="mx-conv-name"><span className="truncate">{c.title}</span>{c.type === "group" && <Users size={12} className="shrink-0 text-[var(--nv-accent-2)]" aria-label="Group" />}</span>
                    <span className="mx-conv-time">{shortTime(c.last_message_at)}</span>
                  </span>
                  <span className="mx-conv-bottom">
                    <span className="mx-conv-preview">{c.last_message_preview || "No messages yet"}</span>
                    {c.unread > 0 && <span className="mx-conv-badge" data-testid={`conversation-unread-${c.id}`}>{c.unread}</span>}
                  </span>
                </span>
                <ChevronRight size={18} className="mx-conv-chev" aria-hidden="true" />
              </Link>
            ))}
          </div>
        </aside>

        <section className={`flex-1 min-w-0 ${id ? "flex" : "hidden sm:flex"} flex-col`}>
          {id ? <Thread key={id} convId={id} onActivity={loadList} /> : (
            <div className="flex-1 flex flex-col items-center justify-center text-center px-6">
              <MessageCircle size={44} className="text-[#334155] mb-4" />
              <p className="text-white font-semibold text-lg">Your messages</p>
              <button onClick={() => setShowNew(true)} className="mt-4 bg-[#0066FF] hover:bg-[#0052CC] text-white font-semibold text-sm px-5 py-2 rounded-full transition-colors">New message</button>
            </div>
          )}
        </section>
      </div>

      {showNew && <NewChatModal onClose={() => setShowNew(false)} onCreated={loadList} />}
    </div>
  );
}

function ConvAvatar({ c, size = "w-11 h-11" }) {
  const [broken, setBroken] = useState(false);
  const { user: me } = useAuth();
  const other = c.type !== "group" ? c.members?.find((m) => m.id !== me?.id)?.username : null;
  const img = c.avatar_url && !broken ? <img src={avatarSrc(c.avatar_url)} alt={c.title} loading="lazy" decoding="async" onError={() => setBroken(true)} className={`${size} rounded-full object-cover bg-[#0B101D] shrink-0`} />
    : c.type === "group" ? <div className={`${size} rounded-full bg-[#0B101D] border border-white/10 flex items-center justify-center text-[#0066FF] shrink-0`}><Users size={18} /></div>
    : <div className={`${size} rounded-full bg-[#0066FF] flex items-center justify-center font-semibold text-white shrink-0`}>{c.title?.[0]?.toUpperCase()}</div>;
  return <span className="relative shrink-0">{img}{other && <OnlineDot username={other} size={11} />}</span>;
}

function Thread({ convId, onActivity }) {
  const nav = useNavigate();
  const { user: me } = useAuth();
  const [conv, setConv] = useState(null);
  const [messages, setMessages] = useState([]);
  const [reads, setReads] = useState([]);
  const lastOwnIdx = messages.map((x) => x.sender_id).lastIndexOf(me?.id);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [uploadPct, setUploadPct] = useState(null);
  const fileRef = useRef();
  const scrollRef = useRef();
  const lastTs = useRef(null);
  const activity = useRef(onActivity);
  activity.current = onActivity;

  // Sticky-bottom: remember whether the reader is at the bottom so polling refreshes never yank
  // them away from older messages, and so keyboard open/close (which resizes the pane) keeps the
  // latest message in view instead of leaving the list stranded part-way up.
  const stick = useRef(true);
  const lastH = useRef(0);
  const onListScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    // A scroll event fired by the pane being resized (iOS keyboard) is the browser shifting
    // content, not the reader scrolling up, so don't let it un-pin the list.
    if (el.clientHeight !== lastH.current) { lastH.current = el.clientHeight; return; }
    stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };
  const scrollToBottom = (force = true) => {
    if (force) stick.current = true;
    requestAnimationFrame(() => {
      const el = scrollRef.current;
      if (el && stick.current) el.scrollTop = el.scrollHeight;
    });
  };
  const hasConv = !!conv;  // the list only exists once the conversation has loaded
  useEffect(() => {
    const el = scrollRef.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    lastH.current = el.clientHeight;
    const pin = () => { if (stick.current) el.scrollTop = el.scrollHeight; };
    const ro = new ResizeObserver(() => { pin(); requestAnimationFrame(pin); setTimeout(pin, 120); });
    ro.observe(el);
    return () => ro.disconnect();
  }, [hasConv]);
  // iOS keyboard animation resizes the viewport over several frames; re-pin after it settles.
  const onComposerFocus = () => {
    stick.current = true;
    [0, 120, 300, 600].forEach((ms) => setTimeout(() => {
      const el = scrollRef.current;
      if (el && stick.current) el.scrollTop = el.scrollHeight;
    }, ms));
  };
  const markRead = () => api.post(`/conversations/${convId}/read`).then(() => activity.current?.()).catch(() => {});

  useEffect(() => {
    let active = true;
    setConv(null); setMessages([]); lastTs.current = null;
    api.get(`/conversations/${convId}`).then(({ data }) => { if (active) setConv(data); }).catch(() => nav("/chat"));
    api.get(`/conversations/${convId}/messages`).then(({ data }) => {
      if (!active) return;
      setMessages(data);
      lastTs.current = data.length ? data[data.length - 1].created_at : new Date(0).toISOString();
      scrollToBottom();
      markRead();
    }).catch(() => {});
    api.get(`/conversations/${convId}/reads`).then((r) => { if (active) setReads(r.data); }).catch(() => {});
    return () => { active = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [convId, nav]);

  useEffect(() => {
    const poll = async () => {
      if (!lastTs.current || document.hidden) return;
      try {
        const { data } = await api.get(`/conversations/${convId}/messages`, { params: { after: lastTs.current } });
        api.get(`/conversations/${convId}/reads`).then((r) => setReads(r.data)).catch(() => {});
        if (data.length) {
          setMessages((prev) => {
            const seen = new Set(prev.map((m) => m.id));
            return [...prev, ...data.filter((d) => !seen.has(d.id))];
          });
          lastTs.current = data[data.length - 1].created_at;
          scrollToBottom(false);
          markRead();
        }
      } catch { /* retry next tick */ }
    };
    const t = setInterval(poll, 3000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [convId]);

  const appendOwn = (msg) => {
    setMessages((prev) => (prev.find((m) => m.id === msg.id) ? prev : [...prev, msg]));
    lastTs.current = msg.created_at;
    scrollToBottom();
    activity.current?.();
  };

  const sendText = async (e) => {
    e?.preventDefault();
    const body = text.trim();
    if (!body || sending) return;
    setSending(true);
    try {
      const { data } = await api.post(`/conversations/${convId}/messages`, { text: body });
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
  const other = conv.type === "dm" ? conv.members.find((m) => m.id !== me.id) : null;

  return (
    <>
      <header className="flex items-center gap-3 px-3 sm:px-4 h-14 border-b border-white/10 shrink-0 bg-[#08192D]">
        <button onClick={() => nav("/chat")} className="sm:hidden w-9 h-9 rounded-full flex items-center justify-center text-[#94A3B8] hover:text-white hover:bg-white/10" data-testid="thread-back-btn" aria-label="Back"><ArrowLeft size={18} /></button>
        <ConvAvatar c={conv} size="w-9 h-9" />
        <div className="min-w-0">
          {other ? (
            <Link to={`/u/${other.username}`} data-testid="thread-title" className="text-white text-sm font-semibold truncate flex items-center gap-1 hover:underline">
              <span className="truncate">{conv.title}</span><VerifiedBadge show={other.verified} size={13} />
            </Link>
          ) : <p data-testid="thread-title" className="text-white text-sm font-semibold truncate">{conv.title}</p>}
          <p className="text-[11px] text-[#64748B] truncate">
            {other ? `@${other.username}` : `${conv.member_count} members · ${conv.members.map((m) => "@" + m.username).slice(0, 4).join(", ")}`}
          </p>
        </div>
      </header>

      <div ref={scrollRef} onScroll={onListScroll} className="flex-1 min-h-0 overflow-y-auto custom-scrollbar px-3 sm:px-5 py-4 bg-[#0B101D]" data-testid="messages-container">
        {messages.length === 0 && <p className="text-center text-[#64748B] text-sm py-10" data-testid="thread-empty">No messages yet</p>}
        {messages.map((m, i) => {
          const own = m.sender_id === me.id;
          const prev = messages[i - 1];
          const newDay = !prev || new Date(prev.created_at).toDateString() !== new Date(m.created_at).toDateString();
          const grouped = prev && !newDay && prev.sender_id === m.sender_id;
          return (
            <div key={m.id}>
              {newDay && <div className="flex justify-center my-4"><span className="text-[11px] text-[#64748B] bg-[#08192D] px-3 py-1 rounded-full">{dayLabel(m.created_at)}</span></div>}
              <div data-testid={`message-${m.id}`} className={`flex gap-2 ${own ? "flex-row-reverse" : ""} ${grouped ? "mt-0.5" : "mt-3"}`}>
                {!own && (
                  <div className="w-7 shrink-0 self-end">
                    {!grouped && (m.sender_avatar
                      ? <img src={avatarSrc(m.sender_avatar)} alt="" className="w-7 h-7 rounded-full object-cover" />
                      : <div className="w-7 h-7 rounded-full bg-[#1E293B] flex items-center justify-center text-[#94A3B8] text-[10px] font-semibold">{m.sender_username?.[0]?.toUpperCase()}</div>)}
                  </div>
                )}
                <div className={`max-w-[78%] flex flex-col ${own ? "items-end" : "items-start"}`}>
                  {!own && conv.type === "group" && !grouped && <span className="text-[11px] text-[#64748B] mb-0.5 px-1">@{m.sender_username}</span>}
                  <div title={new Date(m.created_at).toLocaleString()} className={`px-3.5 py-2 text-sm rounded-2xl ${own ? "bg-[#0066FF] text-white rounded-br-md" : "bg-[#08192D] text-[#F1F5F9] border border-white/10 rounded-bl-md"}`}>
                    {m.attachment_url && (
                      <a href={mediaSrc(m.attachment_url)} target="_blank" rel="noreferrer" className="block mb-1 -mx-1.5 -mt-0.5">
                        <img src={mediaSrc(m.attachment_url)} alt={m.attachment_name} className="max-w-full max-h-72 object-contain rounded-xl bg-black" />
                      </a>
                    )}
                    {m.text && <p className="whitespace-pre-wrap break-words">{m.text}</p>}
                  </div>
                  {(!messages[i + 1] || messages[i + 1].sender_id !== m.sender_id) && (
                    <span className="text-[10px] text-[#64748B] mt-1 px-1">{new Date(m.created_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</span>
                  )}
                  {own && i === lastOwnIdx && <ReadReceipt msg={m} reads={reads} group={conv.type === "group"} />}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {uploadPct !== null && (
        <div className="px-4 py-2 border-t border-white/10 bg-[#08192D]" data-testid="chat-upload-progress">
          <div className="flex items-center justify-between mb-1 text-xs"><span className="text-[#94A3B8]">Sending photo…</span><span className="text-[var(--kv-link)] font-semibold">{uploadPct}%</span></div>
          <div className="h-1 rounded-full bg-[#0B101D]"><div className="h-full rounded-full bg-[#0066FF] transition-all duration-200" style={{ width: `${uploadPct}%` }} /></div>
        </div>
      )}

      <form onSubmit={sendText} className="kv-chat-composer flex items-end gap-2 p-3 border-t border-white/10 shrink-0 bg-[#08192D]">
        <input ref={fileRef} type="file" accept="image/*" className="hidden" data-testid="chat-file-input" onChange={(e) => { sendImage(e.target.files[0]); e.target.value = ""; }} />
        <button type="button" data-testid="chat-image-btn" onClick={() => fileRef.current?.click()} className="w-10 h-10 rounded-full flex items-center justify-center text-[#94A3B8] hover:text-[var(--kv-link)] hover:bg-white/10 transition-colors shrink-0" aria-label="Send photo"><ImagePlus size={20} /></button>
        <textarea
          data-testid="chat-message-input"
          value={text}
          rows={1}
          onChange={(e) => setText(e.target.value)}
          onFocus={onComposerFocus}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendText(); } }}
          placeholder="Message…"
          className="flex-1 resize-none max-h-32 bg-[#0B101D] border border-white/10 text-white text-base sm:text-sm px-4 py-2.5 rounded-2xl focus:outline-none focus:border-[#0066FF] placeholder:text-[#64748B]"
        />
        <button type="submit" data-testid="chat-send-btn" disabled={sending || !text.trim()} className="w-10 h-10 rounded-full bg-[#0066FF] hover:bg-[#0052CC] text-white flex items-center justify-center transition-colors disabled:opacity-40 shrink-0" aria-label="Send">
          {sending ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />}
        </button>
      </form>
    </>
  );
}
