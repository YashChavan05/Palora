export const API_BASE = (import.meta.env.VITE_API_URL || "http://localhost:8000").replace(/\/$/, "");
const TOKEN_KEY = "token";

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

let onUnauthorized: () => void = () => {};
export const setUnauthorizedHandler = (fn: () => void) => (onUnauthorized = fn);

async function request<T>(path: string, init: RequestInit = {}, raw = false): Promise<T> {
  const headers = new Headers(init.headers);
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData) && !(init.body instanceof URLSearchParams))
    headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "Can't reach Palora right now. Check your connection (the server may be waking up).");
  }
  if (res.status === 401 && token) {
    tokenStore.clear();
    onUnauthorized();
  }
  if (!res.ok) {
    let msg = res.statusText || "Request failed";
    try {
      const body = await res.json();
      msg = typeof body.detail === "string" ? body.detail : msg;
    } catch { /* not JSON */ }
    if (res.status === 429) msg = msg || "Too many requests, please slow down.";
    throw new ApiError(res.status, msg);
  }
  if (raw) return res as unknown as T;
  return res.status === 204 ? (undefined as T) : res.json();
}

const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) });

// ── Types ───────────────────────────────────────────────────────────────────
export interface Settings {
  timezone: string; notifications: boolean; reminders: boolean; followups: boolean; important_dates: boolean;
  daily_checkin: boolean; push_notifications: boolean; checkin_time: string; checkin_companion_id: string | null; quiet_hours_enabled: boolean;
  quiet_start: string; quiet_end: string; browser_notifications: boolean; voice_autoplay: boolean;
  call_sounds: boolean; memory_learning: boolean; private_previews: boolean;
}
export interface User { id: string; email: string; name: string | null; created_at: string; settings: Settings }
export interface VoiceSettings { stability: number; similarity_boost: number; style: number; speed: number }
export interface CompanionInput {
  name: string; relationship: string; age: number | null; description: string; traits: string[];
  speech_style: string; humor: number; emoji_usage: "none" | "light" | "frequent";
  reply_length: "adaptive" | "short" | "medium" | "long"; interests: string[]; catchphrases: string[];
  topics_to_avoid: string[]; custom_instructions: string; ask_followups: boolean; proactive_enabled: boolean;
  language: string; voice_settings: VoiceSettings;
}
export interface Companion extends CompanionInput {
  id: string; has_voice: boolean; voice_warning?: string | null; memory_count: number; chat_count: number; created_at: string;
  relationship_summary: string | null; open_threads: string[]; learned_preferences: { key: string; value: string }[];
  last_user_message_at: string | null;
}
export interface Chat {
  id: string; companion_id: string; companion_name: string | null; title: string | null; created_at: string;
  updated_at: string; message_count: number; last_message_preview: string | null; last_message_at: string | null;
}
export interface Message {
  id: string; chat_id: string; seq: number; role: "user" | "assistant"; content: string; modality: string;
  kind: string; emotion: string | null; interrupted: boolean; created_at: string;
}
export interface Memory {
  id: string; companion_id: string; content: string; type: string; importance: number; pinned: boolean;
  entities: string[]; emotion: string | null; source: string; expires_at: string | null; created_at: string;
  updated_at: string; similarity?: number; shared_entities?: string[]; result?: string;
}
export interface Notification {
  id: string; companion_id: string; chat_id: string; kind: string; title: string; body: string; read: boolean; created_at: string;
}
export interface Mood {
  daily: { date: string; count: number; avg_valence: number; dominant: string }[];
  distribution: Record<string, number>; highlights: { label: string; cause: string; created_at: string }[];
  average_valence: number | null; trend: number; total: number;
}
export type StreamEvent =
  | { type: "start"; user_message: Message; emotion: { label: string }; memories_used: { id: string; content: string }[] }
  | { type: "delta"; text: string }
  | { type: "done"; message: Message }
  | { type: "error"; detail: string };

interface AuthResponse { access_token: string; user: User }

// ── Endpoints ───────────────────────────────────────────────────────────────
export const api = {
  signup: (b: { email: string; password: string; name?: string }) =>
    request<AuthResponse>("/auth/signup", json("POST", { ...b, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone })),
  login: (email: string, password: string) =>
    request<AuthResponse>("/auth/login", { method: "POST", body: new URLSearchParams({ username: email, password }) }),
  me: () => request<User>("/auth/me"),
  updateProfile: (name: string) => request<User>("/auth/me", json("PUT", { name })),
  updateSettings: (s: Partial<Settings>) => request<Settings>("/auth/settings", json("PUT", s)),
  changePassword: (current_password: string, new_password: string) =>
    request<{ access_token: string }>("/auth/change-password", json("POST", { current_password, new_password })),
  logoutAll: () => request("/auth/logout-all", json("POST")),
  exportData: () => request<Response>("/account/export", {}, true).then((r) => r.blob()),
  deleteAccount: (password: string) => request("/account", json("DELETE", { password })),

  companions: () => request<Companion[]>("/companions"),
  companion: (id: string) => request<Companion>(`/companions/${id}`),
  createCompanion: (data: CompanionInput & { memories: string[] }, voice?: File | null) => {
    const fd = new FormData();
    fd.append("data", JSON.stringify(data));
    if (voice) fd.append("voice_file", voice, voice.name);
    return request<Companion>("/companions", { method: "POST", body: fd });
  },
  updateCompanion: (id: string, data: Partial<CompanionInput>) => request<Companion>(`/companions/${id}`, json("PATCH", data)),
  replaceVoice: (id: string, voice: File) => {
    const fd = new FormData();
    fd.append("voice_file", voice, voice.name);
    return request<Companion>(`/companions/${id}/voice`, { method: "POST", body: fd });
  },
  removeVoice: (id: string) => request<Companion>(`/companions/${id}/voice`, json("DELETE")),
  deleteCompanion: (id: string) => request(`/companions/${id}`, json("DELETE")),
  knowledge: (id: string) => request<KnowledgeDoc[]>(`/companions/${id}/knowledge`),
  addKnowledge: (id: string, title: string, text: string, file?: File | null) => {
    const f = new FormData(); f.append("title", title); f.append("text", text); if (file) f.append("file", file);
    return request<KnowledgeDoc>(`/companions/${id}/knowledge`, { method: "POST", body: f });
  },
  deleteKnowledge: (id: string, doc: string) => request(`/companions/${id}/knowledge/${doc}`, json("DELETE")),

  chats: (companionId?: string) => request<Chat[]>(`/chats${companionId ? `?companion_id=${companionId}` : ""}`),
  chat: (id: string) => request<Chat>(`/chats/${id}`),
  newChat: (companion_id: string) => request<Chat>("/chats", json("POST", { companion_id })),
  openChat: (companion_id: string) => request<Chat>("/chats/open", json("POST", { companion_id })),
  renameChat: (id: string, title: string) => request<Chat>(`/chats/${id}`, json("PATCH", { title })),
  deleteChat: (id: string) => request(`/chats/${id}`, json("DELETE")),
  messages: (id: string, beforeSeq?: number) =>
    request<{ messages: Message[]; has_more: boolean }>(`/chats/${id}/messages${beforeSeq ? `?before_seq=${beforeSeq}` : ""}`),
  greeting: (id: string) => request<{ message: Message | null }>(`/chats/${id}/greeting`, json("POST")),
  messageAudio: (chatId: string, messageId: string) =>
    request<Response>(`/chats/${chatId}/messages/${messageId}/audio`, {}, true).then((r) => r.blob()),
  async *sendMessage(chatId: string, content: string): AsyncGenerator<StreamEvent> {
    const res = await request<Response>(`/chats/${chatId}/messages`, json("POST", { content }), true);
    const reader = res.body!.getReader();
    const decoder = new TextDecoder();
    let buf = "";
    for (;;) {
      const { done, value } = await reader.read();
      buf += decoder.decode(value, { stream: !done });
      let nl: number;
      while ((nl = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, nl).trim();
        buf = buf.slice(nl + 1);
        if (line) yield JSON.parse(line) as StreamEvent;
      }
      if (done) break;
    }
  },

  memories: (companionId?: string) => request<Memory[]>(`/memories${companionId ? `?companion_id=${companionId}` : ""}`),
  searchMemories: (q: string, companionId?: string) =>
    request<Memory[]>(`/memories/search?q=${encodeURIComponent(q)}${companionId ? `&companion_id=${companionId}` : ""}`),
  createMemory: (m: Partial<Memory> & { companion_id: string; content: string }) => request<Memory>("/memories", json("POST", m)),
  updateMemory: (id: string, m: Partial<Memory>) => request<Memory>(`/memories/${id}`, json("PATCH", m)),
  deleteMemory: (id: string) => request(`/memories/${id}`, json("DELETE")),
  relatedMemories: (id: string) => request<Memory[]>(`/memories/${id}/related`),

  notifications: () => request<{ items: Notification[]; unread: number }>("/notifications"),
  markRead: (ids?: string[]) => request("/notifications/read", json("POST", ids ?? null)),
  pushKey: () => request<{ key: string | null }>("/push/public-key"),
  pushSubscribe: (sub: PushSubscriptionJSON) => request("/push/subscribe", json("POST", sub)),
  pushUnsubscribe: (sub: PushSubscriptionJSON) => request("/push/unsubscribe", json("POST", sub)),
  mood: (days: number, companionId?: string) =>
    request<Mood>(`/insights/mood?days=${days}${companionId ? `&companion_id=${companionId}` : ""}`),
  anonymous: (message: string, session_id: string | null) =>
    request<{ session_id: string; emotion: string; response: string }>("/anonymous-chat", json("POST", { message, session_id })),
};

export const voiceSocketUrl = () => `${API_BASE.replace(/^http/, "ws")}/voice/ws`;

export const MEMORY_TYPES = ["fact", "preference", "person", "event", "experience", "emotional", "goal", "date", "routine", "other"];
export type KnowledgeDoc = { id: string; title: string; chunks: number; created_at: string };

export const DEFAULT_COMPANION: CompanionInput = {
  name: "", relationship: "friend", age: null, description: "", traits: [], speech_style: "casual", humor: 50,
  emoji_usage: "light", reply_length: "adaptive", interests: [], catchphrases: [], topics_to_avoid: [],
  custom_instructions: "", ask_followups: true, proactive_enabled: true, language: "English",
  voice_settings: { stability: 0.5, similarity_boost: 0.75, style: 0.2, speed: 1 },
};
export const errMsg = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");

/** Starting points for new companions (8.5). */
export const TEMPLATES: { label: string; emoji: string; data: Partial<CompanionInput> }[] = [
  { label: "Best friend", emoji: "🤝", data: { relationship: "best friend", traits: ["loyal", "funny", "honest"], speech_style: "casual", humor: 70, emoji_usage: "light", description: "Your ride-or-die who remembers everything and always has your back." } },
  { label: "Mentor", emoji: "🧭", data: { relationship: "mentor", traits: ["wise", "patient", "direct"], speech_style: "thoughtful", humor: 30, emoji_usage: "none", reply_length: "long", description: "Experienced and calm; helps you think through decisions and grow." } },
  { label: "Supportive listener", emoji: "🫶", data: { relationship: "friend", traits: ["gentle", "empathetic", "calm"], speech_style: "warm", humor: 20, emoji_usage: "light", description: "Listens without judging and helps you feel heard on hard days." } },
  { label: "Study buddy", emoji: "📚", data: { relationship: "study partner", traits: ["curious", "encouraging", "organised"], speech_style: "casual", humor: 50, interests: ["learning"], description: "Keeps you accountable, quizzes you, and celebrates your progress." } },
  { label: "Fitness coach", emoji: "💪", data: { relationship: "coach", traits: ["energetic", "motivating", "direct"], speech_style: "energetic", humor: 40, interests: ["fitness", "nutrition"], description: "Pushes you to show up, tracks your goals, and keeps it fun." } },
];
