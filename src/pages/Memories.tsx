import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Pin, PinOff, Pencil, Trash2, Link2, Plus, Search, X, Clock } from "lucide-react";
import { toast } from "sonner";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { api, errMsg, MEMORY_TYPES, type Memory } from "@/lib/api";

const input = "input-3d rounded-lg px-3 py-2 text-sm";
type Draft = { id?: string; companion_id: string; content: string; type: string; importance: number; pinned: boolean; expires: string };
const toLocal = (iso: string | null) => (iso ? new Date(iso).toISOString().slice(0, 10) : "");

export default function Memories() {
  const qc = useQueryClient();
  const companions = useQuery({ queryKey: ["companions"], queryFn: api.companions });
  const [companionId, setCompanionId] = useState("");
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [related, setRelated] = useState<{ of: Memory; items: Memory[] } | null>(null);
  useEffect(() => { const t = setTimeout(() => setDebounced(query.trim()), 350); return () => clearTimeout(t); }, [query]);

  const memories = useQuery({
    queryKey: ["memories", companionId, debounced],
    queryFn: () => (debounced ? api.searchMemories(debounced, companionId || undefined) : api.memories(companionId || undefined)),
  });
  const names = Object.fromEntries((companions.data ?? []).map((c) => [c.id, c.name]));
  const refresh = () => { qc.invalidateQueries({ queryKey: ["memories"] }); qc.invalidateQueries({ queryKey: ["companions"] }); };

  const save = async () => {
    if (!draft || !draft.content.trim() || !draft.companion_id) return toast.error("Choose a companion and write the memory");
    const expires_at = draft.expires ? new Date(`${draft.expires}T23:59:00`).toISOString() : null;
    const body = { content: draft.content.trim(), type: draft.type, importance: draft.importance, pinned: draft.pinned, expires_at };
    try {
      if (draft.id) await api.updateMemory(draft.id, body);
      else {
        const m = await api.createMemory({ ...body, companion_id: draft.companion_id });
        if (m.result === "merged") toast.info("They already knew something similar, so the memories were merged.");
      }
      setDraft(null);
      refresh();
    } catch (e) { toast.error(errMsg(e)); }
  };
  const act = async (fn: () => Promise<unknown>) => { try { await fn(); refresh(); } catch (e) { toast.error(errMsg(e)); } };
  const showRelated = async (m: Memory) => {
    try { setRelated({ of: m, items: await api.relatedMemories(m.id) }); } catch (e) { toast.error(errMsg(e)); }
  };

  return (
    <DashboardLayout>
      <div className="p-6 md:p-8 max-w-5xl mx-auto space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div><h1 className="font-display text-3xl font-bold">Memories</h1><p className="text-muted-foreground text-sm">What your companions remember. They learn from conversations; you can correct anything.</p></div>
          <button className="btn-primary px-4 py-2 rounded-xl text-sm flex items-center gap-2" disabled={!companions.data?.length}
            onClick={() => setDraft({ companion_id: companionId || companions.data?.[0]?.id || "", content: "", type: "fact", importance: 6, pinned: false, expires: "" })}>
            <Plus className="w-4 h-4" /> Add memory
          </button>
        </div>
        <div className="flex flex-wrap gap-3">
          <div className="relative flex-1 min-w-60">
            <Search className="w-4 h-4 absolute left-3 top-2.5 text-muted-foreground" />
            <input className={`${input} w-full pl-9`} placeholder="Search by meaning, e.g. “my family” or “travel”" value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
          <select className={input} value={companionId} onChange={(e) => setCompanionId(e.target.value)}>
            <option value="">All companions</option>
            {companions.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </div>

        {draft && (
          <div className="card-3d rounded-2xl p-5 space-y-3">
            <textarea className={`${input} w-full`} rows={2} maxLength={500} autoFocus value={draft.content} onChange={(e) => setDraft({ ...draft, content: e.target.value })} placeholder="User's sister Priya is getting married in June" />
            <div className="flex flex-wrap gap-3 items-center text-sm">
              {!draft.id && <select className={input} value={draft.companion_id} onChange={(e) => setDraft({ ...draft, companion_id: e.target.value })}>{companions.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>}
              <select className={input} value={draft.type} onChange={(e) => setDraft({ ...draft, type: e.target.value })}>{MEMORY_TYPES.map((t) => <option key={t}>{t}</option>)}</select>
              <label className="flex items-center gap-2">Importance <input type="range" min={1} max={10} value={draft.importance} onChange={(e) => setDraft({ ...draft, importance: Number(e.target.value) })} /> {draft.importance}</label>
              <label className="flex items-center gap-2">Forget after <input type="date" className={input} min={new Date(Date.now() + 864e5).toISOString().slice(0, 10)} value={draft.expires} onChange={(e) => setDraft({ ...draft, expires: e.target.value })} /></label>
              <label className="flex items-center gap-2"><input type="checkbox" checked={draft.pinned} onChange={(e) => setDraft({ ...draft, pinned: e.target.checked })} /> Always remember</label>
            </div>
            <div className="flex justify-end gap-2"><button className="btn-ghost px-4 py-2 rounded-lg text-sm" onClick={() => setDraft(null)}>Cancel</button><button className="btn-primary px-4 py-2 rounded-lg text-sm" onClick={save}>Save</button></div>
          </div>
        )}

        {related && (
          <div className="glass rounded-2xl p-4 space-y-2">
            <div className="flex justify-between"><p className="text-sm font-semibold">Connected to “{related.of.content}”</p><button aria-label="Close" onClick={() => setRelated(null)}><X className="w-4 h-4" /></button></div>
            {related.items.length ? related.items.map((m) => <p key={m.id} className="text-sm text-muted-foreground">• {m.content}{m.shared_entities?.length ? <span className="text-xs text-palora-purple"> ({m.shared_entities.join(", ")})</span> : null}</p>) : <p className="text-sm text-muted-foreground">No connected memories yet.</p>}
          </div>
        )}

        {memories.isLoading && <p className="text-muted-foreground">Loading…</p>}
        {memories.isError && <p className="text-destructive">{errMsg(memories.error)}</p>}
        {memories.isSuccess && !memories.data.length && <p className="text-muted-foreground">{debounced ? "Nothing matches that." : "No memories yet. Chat with a companion and they'll start remembering."}</p>}
        <div className="grid md:grid-cols-2 gap-3">
          {memories.data?.map((m) => (
            <div key={m.id} className="card-3d rounded-xl p-4 space-y-2">
              <p className="text-sm">{m.content}</p>
              <div className="flex flex-wrap gap-2 text-[11px] text-muted-foreground">
                <span className="px-2 py-0.5 rounded-full border border-border">{m.type}</span>
                <span>{names[m.companion_id] ?? "Companion"}</span>
                <span>importance {m.importance}/10</span>
                {m.source !== "user" && <span>{m.source === "extracted" ? "learned in chat" : "added at creation"}</span>}
                {m.expires_at && <span className="flex items-center gap-1"><Clock className="w-3 h-3" />until {new Date(m.expires_at).toLocaleDateString()}</span>}
                {m.entities.map((e) => <span key={e} className="text-palora-purple">#{e}</span>)}
              </div>
              <div className="flex gap-3 text-muted-foreground">
                <button title={m.pinned ? "Unpin" : "Always remember"} onClick={() => act(() => api.updateMemory(m.id, { pinned: !m.pinned }))}>{m.pinned ? <Pin className="w-4 h-4 text-palora-purple" /> : <PinOff className="w-4 h-4" />}</button>
                <button title="Edit" onClick={() => setDraft({ id: m.id, companion_id: m.companion_id, content: m.content, type: m.type, importance: m.importance, pinned: m.pinned, expires: toLocal(m.expires_at) })}><Pencil className="w-4 h-4" /></button>
                <button title="Connected memories" onClick={() => showRelated(m)}><Link2 className="w-4 h-4" /></button>
                <button title="Forget" onClick={() => confirm("Forget this memory?") && act(() => api.deleteMemory(m.id))}><Trash2 className="w-4 h-4 text-destructive" /></button>
              </div>
            </div>
          ))}
        </div>
      </div>
    </DashboardLayout>
  );
}
