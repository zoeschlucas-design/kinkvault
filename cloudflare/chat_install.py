"""Extend the pinned chat client and conversation handlers together."""
def install(frontend, replace, splice):
    splice('    ct = file.content_type or "application/octet-stream"\n    if not ct.startswith("image"):', '    path = f"{APP_NAME}/chat/', '    ct, ext = mobile.mobile_chat.validate(file, text)\n')
    replace('    if size > 500 * 1024 * 1024:\n        raise HTTPException(status_code=413, detail="Image exceeds the 500 MB limit")','''    if size > (500 if ct.startswith("image/") else 25) * 1024 * 1024:
        raise HTTPException(413, "File exceeds the chat attachment limit")''')
    replace('await db.chat_files.insert_one({"storage_path": result["path"],','await db.chat_files.insert_one({"size": size, "validated": True, "storage_path": result["path"],')
    replace('preview = ("Photo" if attachment else (text[:60] if text else ""))','''preview = ({"image":"Photo","video":"Video"}.get(attachment["attachment_type"].split("/")[0], "File") if attachment else text[:60])''')
    replace('{"$set": {"last_read_at": now}}, upsert=True)', '{"$set": {"last_read_at": now, "typing_until": ""}}, upsert=True)')
    replace('async def conversation_reads(conv_id: str, user: dict = Depends(get_current_user)):\n    await get_member_conv(conv_id, user)', 'async def conversation_reads(conv_id: str, user: dict = Depends(get_current_user)):\n    conv = await get_member_conv(conv_id, user)')
    splice('    rows = await db.conv_reads.find({"conversation_id": conv_id, "user_id": {"$ne":', '    return rows\n\n@api_router.post("/conversations/{conv_id}/read")',
           '    rows = await mobile.mobile_chat.receipts(sys.modules[__name__], conv_id, user, conv)\n')
    replace('    conv = await db.conversations.find_one({"_id": ObjectId(rec["conversation_id"])})','''    conv = await get_member_conv(rec["conversation_id"], user)
    if rec.get("content_type") in mobile.mobile_chat.DOCUMENTS:
        served = await serve_cached_file(path, rec["content_type"], request)
        served.headers.update({"Content-Disposition":"attachment", "X-Content-Type-Options":"nosniff",
                               "Content-Security-Policy":"sandbox", "Cache-Control":"private, no-store"})
        return served''')
    page = frontend / "src/pages/Chat.jsx"
    src = page.read_text()
    def edit(old,new):
        nonlocal src
        if src.count(old) != 1:
            raise ValueError(f"Unexpected chat source near {old[:48]}")
        src = src.replace(old,new)
    edit('export default function Chat() {','''export default function Chat() {
  return window.webkit?.messageHandlers?.kinkvault && navigator.userAgent.includes("KinkVaultNative/1")
    ? <NativeChat /> : <WebChat />;
}
function NativeChat() {
  const { id } = useParams();
  const nav = useNavigate();
  const sent = useRef(false);
  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    window.webkit.messageHandlers.kinkvault.postMessage("chat:" + (id || ""));
    if (window.history.state?.idx > 0) nav(-1);
    else nav("/", {replace:true});
  }, [id,nav]);
  return null;
}
function WebChat() {''')
    edit('  const [reads, setReads] = useState([]);','''  const [reads, setReads] = useState([]);
  const typing = reads.filter(r => r.typing).map(r => r.title);
  const signal = useRef(0);
  function sendTyping(value) {
    const active = !!value.trim();
    if (active ? Date.now() - signal.current < 2200 : !signal.current) return;
    signal.current = active ? Date.now() : 0;
    api.post("/conversations/"+convId+"/typing", {active}).catch(() => {});
  }''')
    edit('onChange={(e) => setText(e.target.value)}','onBlur={() => sendTyping("")} onChange={(e) => { setText(e.target.value); sendTyping(e.target.value); }}')
    edit('{other ? \x60@', '{typing.length ? typing.join(", ") + " typing…" : other ? \x60@')
    edit('then((r) => setReads(r.data)).catch(() => {});','then((r) => setReads(r.data)).catch(() => setReads([]));')
    edit('} catch { /* retry next tick */ }','} catch { setReads([]); }')
    edit('    if (!file.type.startsWith("image")) return toast.error("Only images can be sent");','''    if (!file.type.startsWith("image") && file.size > 25 * 1024 * 1024) return toast.error("Choose a file up to 25 MB");''')
    edit('accept="image/*" className="hidden" data-testid="chat-file-input"', 'accept=".jpg,.jpeg,.png,.webp,.gif,.mp4,.mov,.m4v,.pdf,.txt,.zip" className="hidden" data-testid="chat-file-input"')
    edit('aria-label="Send photo"', 'aria-label="Attach photo, video or file"')
    edit('Sending photo…','Sending attachment…')
    edit('                    {m.attachment_url && (','''                    {m.attachment_url && (m.attachment_type?.startsWith("video/") ?
                      <video controls playsInline preload="metadata" className="max-w-full max-h-72" src={mediaSrc(m.attachment_url)} /> :
                      !m.attachment_type?.startsWith("image/") ?
                      <a className="block underline break-all" download={m.attachment_name} href={mediaSrc(m.attachment_url)}>{m.attachment_name || "Download file"}</a> :''')
    page.write_text(src)
