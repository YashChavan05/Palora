import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Brain, Loader2, Phone, Plus, Send, Trash2, Volume2, Square } from "lucide-react";
import { toast } from "sonner";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { CompanionAvatar, timeAgo } from "@/components/CompanionAvatar";
import { api, errMsg, type Message } from "@/lib/api";
import { useAuth } from "@/lib/auth";

type UIMessage = Message & { pending?: boolean };

export default function Chat() {
  const [params, setParams] = useSearchParams();
  const chatId = params.get("id");
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { user } = useAuth();
  const chats = useQuery({ queryKey: ["chats"], queryFn: () => api.chats() });
  const chat = chats.data?.find((c) => c.id === chatId);
  const companion = useQuery({ queryKey: ["companion", chat?.companion_id], queryFn: () => api.companion(chat!.companion_id), enabled: !!chat });

  const [messages, setMessages] = useState<UIMessage[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [memoriesUsed, setMemoriesUsed] = useState<{ id: string; content: string }[]>([]);
  const [showInfo, setShowInfo] = useState(false);
  const [playing, setPlaying] = useState<string | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);
  const audioCache = useRef(new Map<string, string>());
  const endRef = useRef<HTMLDivElement>(null);

  // Open the most recent chat when none is selected.
  useEffect(() => {
    if (!chatId && chats.data?.length) setParams({ id: chats.data[0].id }, { replace: true });
  }, [chatId, chats.data, setParams]);

  useEffect(() => {
    if (!chatId) return;
    let cancelled = false;
    setLoading(true);
    setMessages([]);
    setMemoriesUsed([]);
    api.messages(chatId).then(async (r) => {
      if (cancelled) return;
      setMessages(r.messages);
      setHasMore(r.has_more);
      const g = await api.greeting(chatId).catch(() => ({ message: null }));
      if (!cancelled && g.message) setMessages((m) => [...m, g.message!]);
    }).catch((e) => toast.error(errMsg(e))).finally(() => !cancelled && setLoading(false));
    return () => { cancelled = true; };
  }, [chatId]);

  const lastContent = messages[messages.length - 1]?.content;
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages.length, lastContent]);
  useEffect(() => () => { audio.current?.pause(); audioCache.current.forEach(URL.revokeObjectURL); }, []);

  const loadOlder = async () => {
    if (!chatId || !messages.length) return;
    const r = await api.messages(chatId, messages[0].seq).catch((e) => { toast.error(errMsg(e)); return null; });
    if (r) { setMessages((m) => [...r.messages, ...m]); setHasMore(r.has_more); }
  };

  const play = useCallback(async (m: Message) => {
    if (playing === m.id) { audio.current?.pause(); setPlaying(null); return; }
    audio.current?.pause();
    setPlaying(m.id);
    try {
      let url = audioCache.current.get(m.id);
      if (!url) {
        url = URL.createObjectURL(await api.messageAudio(m.chat_id, m.id));
        audioCache.current.set(m.id, url);
      }
      const a = new Audio(url);
      audio.current = a;
      a.onended = a.onerror = () => setPlaying((p) => (p === m.id ? null : p));
      await a.play();
    } catch (e) {
      setPlaying(null);
      toast.error(errMsg(e));
    }
  }, [playing]);

  const send = async () => {
    const text = input.trim();
    if (!text || !chatId || sending) return;
    setInput("");
    setSending(true);
    const tempId = `tmp-${Date.now()}`;
    const base = { chat_id: chatId, seq: 0, modality: "text", kind: "message", emotion: null, interrupted: false, created_at: new Date().toISOString() };
    setMessages((m) => [...m, { ...base, id: tempId, role: "user", content: text }, { ...base, id: `${tempId}-a`, role: "assistant", content: "", pending: true }]);
    try {
      for await (const ev of api.sendMessage(chatId, text)) {
        if (ev.type === "start") {
          setMemoriesUsed(ev.memories_used);
          setMessages((m) => m.map((x) => (x.id === tempId ? ev.user_message : x)));
        } else if (ev.type === "delta") {
          setMessages((m) => m.map((x) => (x.id === `${tempId}-a` ? { ...x, content: x.content + ev.text } : x)));
        } else if (ev.type === "done") {
          setMessages((m) => m.map((x) => (x.id === `${tempId}-a` ? ev.message : x)));
          if (user?.settings.voice_autoplay) play(ev.message);
        } else if (ev.type === "error") {
          setMessages((m) => m.filter((x) => x.id !== `${tempId}-a`));
          toast.error(ev.detail);
        }
      }
    } catch (e) {
      setMessages((m) => m.filter((x) => x.id !== `${tempId}-a` && x.id !== tempId));
      setInput(text);
      toast.error(errMsg(e));
    } finally {
      setSending(false);
      qc.invalidateQueries({ queryKey: ["chats"] });
    }
  };

  const newChat = async () => {
    if (!chat) return;
    try {
      const c = await api.newChat(chat.companion_id);
      await qc.invalidateQueries({ queryKey: ["chats"] });
      setParams({ id: c.id });
    } catch (e) { toast.error(errMsg(e)); }
  };
  const deleteChat = async (id: string) => {
    if (!confirm("Delete this conversation? Memories learned from it are kept.")) return;
    try {
      await api.deleteChat(id);
      await qc.invalidateQueries({ queryKey: ["chats"] });
      if (id === chatId) setParams({});
    } catch (e) { toast.error(errMsg(e)); }
  };

  const comp = companion.data;

  return (
    <DashboardLayout>
      <div className="flex h-screen overflow-hidden">
        <aside className="w-72 hidden md:flex flex-col shrink-0 border-r border-border/40 bg-card/30">
          <div className="px-4 py-4 border-b border-border/30 font-display font-bold text-sm">Conversations</div>
          <div className="flex-1 overflow-y-auto scrollbar-thin py-1">
            {chats.data?.map((c) => (
              <div key={c.id} className={`group flex items-center gap-3 px-4 py-3 cursor-pointer ${c.id === chatId ? "bg-palora-purple/10 border-r-2 border-palora-purple" : "hover:bg-muted/30"}`}
                onClick={() => setParams({ id: c.id })}>
                <CompanionAvatar name={c.companion_name} size={36} />
                <div className="min-w-0 flex-1">
                  <div className="flex justify-between gap-2"><p className="text-sm font-medium truncate">{c.title || c.companion_name}</p><span className="text-[10px] text-muted-foreground shrink-0">{timeAgo(c.last_message_at || c.created_at)}</span></div>
                  <p className="text-xs text-muted-foreground truncate">{c.last_message_preview || "No messages yet"}</p>
                </div>
                <button aria-label="Delete chat" className="opacity-0 group-hover:opacity-100" onClick={(e) => { e.stopPropagation(); deleteChat(c.id); }}><Trash2 className="w-3.5 h-3.5 text-muted-foreground" /></button>
              </div>
            ))}
            {chats.isSuccess && !chats.data.length && (
              <div className="p-4 text-sm text-muted-foreground">No conversations yet. <button className="text-palora-purple" onClick={() => navigate("/companions")}>Pick a companion</button></div>
            )}
          </div>
        </aside>

        <div className="flex-1 flex flex-col min-w-0">
          {!chat ? (
            <div className="flex-1 flex items-center justify-center text-muted-foreground">{chats.isLoading ? "Loading…" : "Select a conversation"}</div>
          ) : (
            <>
              <header className="flex items-center justify-between px-5 py-3 pr-20 border-b border-border/30 glass-strong">
                <div className="flex items-center gap-3">
                  <CompanionAvatar name={chat.companion_name} />
                  <div><p className="font-semibold text-sm">{chat.companion_name}</p><p className="text-xs text-muted-foreground capitalize">{comp?.relationship}</p></div>
                </div>
                <div className="flex gap-2">
                  <button title="New conversation" onClick={newChat} className="btn-ghost p-2 rounded-lg"><Plus className="w-4 h-4" /></button>
                  <button title="What they remember" onClick={() => setShowInfo(!showInfo)} className={`btn-ghost p-2 rounded-lg ${showInfo ? "text-palora-purple" : ""}`}><Brain className="w-4 h-4" /></button>
                  <button title="Voice call" onClick={() => navigate(`/voice-call?id=${chat.companion_id}&chat=${chat.id}`)} className="btn-ghost p-2 rounded-lg"><Phone className="w-4 h-4" /></button>
                </div>
              </header>
              <div className="flex flex-1 min-h-0">
                <div className="flex-1 overflow-y-auto scrollbar-thin px-5 py-4 space-y-3">
                  {hasMore && <button onClick={loadOlder} className="block mx-auto text-xs text-palora-purple">Load earlier messages</button>}
                  {loading && <p className="text-center text-muted-foreground text-sm">Loading…</p>}
                  {messages.map((m) => (
                    <div key={m.id} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
                      <div className={`max-w-[75%] px-4 py-2.5 rounded-2xl text-sm whitespace-pre-wrap ${m.role === "user" ? "chat-bubble-user" : "chat-bubble-ai"}`}>
                        {m.kind !== "message" && m.role === "assistant" && <p className="text-[10px] uppercase tracking-wide text-palora-purple mb-1">{m.kind === "checkin" ? "check-in" : m.kind}</p>}
                        {m.content || (m.pending && <Loader2 className="w-4 h-4 animate-spin" />)}
                        <div className="flex items-center gap-2 mt-1 text-[10px] opacity-60">
                          <span>{m.modality === "voice" ? "🎙 " : ""}{new Date(m.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
                          {m.role === "assistant" && !m.pending && (
                            <button aria-label="Play voice" onClick={() => play(m)}>{playing === m.id ? <Square className="w-3 h-3" /> : <Volume2 className="w-3 h-3" />}</button>
                          )}
                        </div>
                      </div>
                    </div>
                  ))}
                  <div ref={endRef} />
                </div>
                {showInfo && (
                  <aside className="w-72 border-l border-border/30 p-4 overflow-y-auto scrollbar-thin space-y-4 text-sm">
                    <div><p className="font-semibold mb-1">Used in the last reply</p>
                      {memoriesUsed.length ? memoriesUsed.map((m) => <p key={m.id} className="text-xs text-muted-foreground glass rounded-lg p-2 mb-1">{m.content}</p>) : <p className="text-xs text-muted-foreground">No memories needed.</p>}
                    </div>
                    {!!comp?.open_threads.length && <div><p className="font-semibold mb-1">Might follow up on</p>{comp.open_threads.map((t) => <p key={t} className="text-xs text-muted-foreground">• {t}</p>)}</div>}
                    {comp?.relationship_summary && <div><p className="font-semibold mb-1">Your story so far</p><p className="text-xs text-muted-foreground">{comp.relationship_summary}</p></div>}
                    <button onClick={() => navigate("/memories")} className="text-xs text-palora-purple">Manage {comp?.memory_count ?? 0} memories →</button>
                  </aside>
                )}
              </div>
              <div className="p-4 border-t border-border/30">
                <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); send(); }}>
                  <textarea rows={1} value={input} maxLength={4000} onChange={(e) => setInput(e.target.value)} placeholder={`Message ${chat.companion_name}…`}
                    onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
                    className="input-3d flex-1 rounded-xl px-4 py-3 text-sm resize-none max-h-40" />
                  <button type="submit" aria-label="Send" disabled={sending || !input.trim()} className="btn-primary px-4 rounded-xl disabled:opacity-50">
                    {sending ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
                  </button>
                </form>
              </div>
            </>
          )}
        </div>
      </div>
    </DashboardLayout>
  );
}
