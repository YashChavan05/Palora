import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { MessageCircle, Phone, Pencil, Plus, Trash2, Brain } from "lucide-react";
import { toast } from "sonner";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { CompanionAvatar, timeAgo } from "@/components/CompanionAvatar";
import { api, errMsg, type Companion } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function Dashboard() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const companions = useQuery({ queryKey: ["companions"], queryFn: api.companions });
  const chats = useQuery({ queryKey: ["chats"], queryFn: () => api.chats() });

  const openChat = async (c: Companion) => {
    try {
      const chat = await api.openChat(c.id);
      navigate(`/chat?id=${chat.id}`);
    } catch (e) {
      toast.error(errMsg(e));
    }
  };
  const remove = async (c: Companion) => {
    if (!confirm(`Delete ${c.name}? All chats, memories and reminders with ${c.name} will be permanently deleted.`)) return;
    try {
      await api.deleteCompanion(c.id);
      qc.invalidateQueries();
      toast.success(`${c.name} was deleted`);
    } catch (e) {
      toast.error(errMsg(e));
    }
  };

  const list = companions.data ?? [];
  const totalMemories = list.reduce((a, c) => a + c.memory_count, 0);

  return (
    <DashboardLayout>
      <div className="p-6 md:p-8 max-w-6xl mx-auto space-y-8">
        <div>
          <h1 className="font-display text-3xl font-bold">Welcome back{user?.name ? `, ${user.name}` : ""}</h1>
          <p className="text-muted-foreground mt-1">Your companions remember, care and check in on you.</p>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
          {[["Companions", list.length], ["Conversations", chats.data?.length ?? 0], ["Memories", totalMemories]].map(([l, v]) => (
            <div key={l} className="stat-card p-5 rounded-2xl">
              <p className="text-2xl font-bold">{v}</p>
              <p className="text-sm text-muted-foreground">{l}</p>
            </div>
          ))}
        </div>

        <section>
          <div className="flex items-center justify-between mb-4">
            <h2 className="font-display text-xl font-semibold">Your companions</h2>
            <Link to="/create-companion" className="btn-primary px-4 py-2 rounded-xl text-sm flex items-center gap-2">
              <Plus className="w-4 h-4" /> New companion
            </Link>
          </div>
          {companions.isLoading && <p className="text-muted-foreground">Loading…</p>}
          {companions.isError && <p className="text-destructive">{errMsg(companions.error)}</p>}
          {companions.isSuccess && !list.length && (
            <div className="card-3d rounded-2xl p-10 text-center">
              <p className="text-lg font-medium">No companions yet</p>
              <p className="text-muted-foreground text-sm mt-1">Create someone to talk to. Give them a personality, memories and even a voice.</p>
            </div>
          )}
          <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
            {list.map((c) => (
              <div key={c.id} className="card-3d rounded-2xl p-5 flex flex-col gap-4">
                <div className="flex items-center gap-3">
                  <CompanionAvatar name={c.name} size={48} />
                  <div className="min-w-0">
                    <p className="font-semibold truncate">{c.name}</p>
                    <p className="text-xs text-muted-foreground capitalize truncate">{c.relationship}{c.has_voice ? " · voice" : ""}</p>
                  </div>
                </div>
                <div className="text-xs text-muted-foreground flex gap-4">
                  <span className="flex items-center gap-1"><Brain className="w-3 h-3" /> {c.memory_count} memories</span>
                  <span>{c.last_user_message_at ? `Talked ${timeAgo(c.last_user_message_at)}` : "New"}</span>
                </div>
                <div className="flex gap-2 mt-auto">
                  <button onClick={() => openChat(c)} className="btn-primary flex-1 py-2 rounded-lg text-sm flex items-center justify-center gap-1"><MessageCircle className="w-4 h-4" /> Chat</button>
                  <button aria-label="Call" onClick={() => navigate(`/voice-call?id=${c.id}`)} className="btn-ghost px-3 rounded-lg"><Phone className="w-4 h-4" /></button>
                  <button aria-label="Edit" onClick={() => navigate(`/companions/${c.id}/edit`)} className="btn-ghost px-3 rounded-lg"><Pencil className="w-4 h-4" /></button>
                  <button aria-label="Delete" onClick={() => remove(c)} className="btn-ghost px-3 rounded-lg text-destructive"><Trash2 className="w-4 h-4" /></button>
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </DashboardLayout>
  );
}
