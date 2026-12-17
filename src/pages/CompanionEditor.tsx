import { useEffect, useState, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { Loader2, Upload, X } from "lucide-react";
import { toast } from "sonner";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { api, DEFAULT_COMPANION, errMsg, TEMPLATES, type Companion, type CompanionInput, type KnowledgeDoc } from "@/lib/api";

const RELATIONSHIPS = ["friend", "best friend", "partner", "spouse", "mother", "father", "grandparent", "sibling", "mentor", "child"];
const TRAITS = ["warm", "funny", "sarcastic", "calm", "energetic", "thoughtful", "adventurous", "caring", "wise", "playful", "honest", "protective"];
const STYLES = { casual: "Casual", funny: "Funny", supportive: "Supportive", calm: "Calm", formal: "Formal", poetic: "Poetic" };
const MAX_VOICE = 15 * 1024 * 1024;

const Section = ({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) => (
  <section className="card-3d rounded-2xl p-5 space-y-4">
    <div><h2 className="font-semibold">{title}</h2>{hint && <p className="text-xs text-muted-foreground">{hint}</p>}</div>
    {children}
  </section>
);
const Field = ({ label, children }: { label: string; children: ReactNode }) => (
  <label className="block space-y-1"><span className="text-sm text-muted-foreground">{label}</span>{children}</label>
);
const input = "input-3d w-full rounded-lg px-3 py-2 text-sm";

function ListInput({ value, onChange, placeholder }: { value: string[]; onChange: (v: string[]) => void; placeholder: string }) {
  const [text, setText] = useState(value.join(", "));
  useEffect(() => { setText(value.join(", ")); }, [value]);
  return <input className={input} value={text} placeholder={placeholder} onChange={(e) => setText(e.target.value)}
    onBlur={() => onChange(text.split(",").map((s) => s.trim()).filter(Boolean).slice(0, 12))} />;
}

function Slider({ label, value, min, max, step, onChange, fmt }: { label: string; value: number; min: number; max: number; step: number; onChange: (v: number) => void; fmt?: (v: number) => string }) {
  return (
    <Field label={`${label}: ${fmt ? fmt(value) : value}`}>
      <input type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} className="w-full accent-[hsl(var(--purple))]" />
    </Field>
  );
}

export default function CompanionEditor() {
  const { id } = useParams();
  const editing = !!id;
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [form, setForm] = useState<CompanionInput>(DEFAULT_COMPANION);
  const [existing, setExisting] = useState<Companion | null>(null);
  const [memories, setMemories] = useState<string[]>([]);
  const [memoryText, setMemoryText] = useState("");
  const [voice, setVoice] = useState<File | null>(null);
  const [consent, setConsent] = useState(false);
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(editing);
  const set = <K extends keyof CompanionInput>(k: K, v: CompanionInput[K]) => setForm((f) => ({ ...f, [k]: v }));

  useEffect(() => {
    if (!id) return;
    api.companion(id).then((c) => {
      setExisting(c);
      setForm(Object.fromEntries(Object.keys(DEFAULT_COMPANION).map((k) => [k, c[k as keyof CompanionInput] ?? DEFAULT_COMPANION[k as keyof CompanionInput]])) as unknown as CompanionInput);
    }).catch((e) => { toast.error(errMsg(e)); navigate("/companions"); }).finally(() => setLoading(false));
  }, [id, navigate]);

  const pickVoice = (f?: File | null) => {
    if (!f) return;
    if (!f.type.startsWith("audio/") && !/\.(mp3|wav|m4a|ogg|webm|aac|flac)$/i.test(f.name)) return toast.error("Please choose an audio file");
    if (f.size > MAX_VOICE) return toast.error("Voice file must be under 15 MB");
    setVoice(f);
  };

  const save = async () => {
    if (!form.name.trim()) return toast.error("Give your companion a name");
    if (voice && !consent) return toast.error("Please confirm you have permission to use this voice");
    setSaving(true);
    try {
      let c: Companion;
      if (editing) {
        c = await api.updateCompanion(id!, form);
        if (voice) c = await api.replaceVoice(id!, voice);
      } else {
        c = await api.createCompanion({ ...form, memories }, voice);
      }
      qc.invalidateQueries({ queryKey: ["companions"] });
      toast.success(editing ? "Saved" : `${c.name} is ready`);
      if (c.voice_warning) toast.warning(c.voice_warning, { duration: 10000 });
      if (editing) navigate("/companions");
      else navigate(`/chat?id=${(await api.openChat(c.id)).id}`);
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setSaving(false);
    }
  };

  const removeVoice = async () => {
    if (!existing || !confirm("Remove the cloned voice? The default voice will be used.")) return;
    try { setExisting(await api.removeVoice(existing.id)); toast.success("Voice removed"); } catch (e) { toast.error(errMsg(e)); }
  };

  if (loading) return <DashboardLayout><p className="p-8 text-muted-foreground">Loading…</p></DashboardLayout>;

  return (
    <DashboardLayout>
      <div className="p-6 md:p-8 max-w-3xl mx-auto space-y-5 pb-24">
        <h1 className="font-display text-3xl font-bold">{editing ? `Edit ${existing?.name}` : "Create a companion"}</h1>
        {!editing && (
          <div className="flex flex-wrap gap-2">
            <span className="text-sm text-muted-foreground self-center">Start from a template:</span>
            {TEMPLATES.map((t) => (
              <button key={t.label} type="button" className="btn-3d-secondary rounded-full px-3 py-1.5 text-sm"
                onClick={() => setForm({ ...DEFAULT_COMPANION, ...t.data, name: form.name })}>{t.emoji} {t.label}</button>
            ))}
          </div>
        )}

        <Section title="Who are they?">
          <div className="grid sm:grid-cols-2 gap-4">
            <Field label="Name"><input aria-label="Companion name" className={input} maxLength={60} value={form.name} onChange={(e) => set("name", e.target.value)} /></Field>
            <Field label="Relationship to you">
              <input className={input} list="relationships" maxLength={40} value={form.relationship} onChange={(e) => set("relationship", e.target.value)} />
              <datalist id="relationships">{RELATIONSHIPS.map((r) => <option key={r} value={r} />)}</datalist>
            </Field>
            <Field label="Age (optional)"><input className={input} type="number" min={0} max={130} value={form.age ?? ""} onChange={(e) => set("age", e.target.value === "" ? null : Math.max(0, Math.min(130, Number(e.target.value))))} /></Field>
            <Field label="Language"><input className={input} maxLength={30} value={form.language} onChange={(e) => set("language", e.target.value)} /></Field>
          </div>
          <Field label="Backstory: who they are, their life, what you shared">
            <textarea className={input} rows={4} maxLength={2000} value={form.description} onChange={(e) => set("description", e.target.value)} />
          </Field>
        </Section>

        <Section title="Personality" hint="Shapes how they think and talk in every conversation, text or voice.">
          <div className="flex flex-wrap gap-2">
            {TRAITS.map((t) => {
              const on = form.traits.includes(t);
              return <button key={t} type="button" onClick={() => set("traits", on ? form.traits.filter((x) => x !== t) : [...form.traits, t].slice(0, 12))}
                className={`px-3 py-1 rounded-full text-sm border ${on ? "bg-palora-purple/20 border-palora-purple" : "border-border"}`}>{t}</button>;
            })}
          </div>
          <div className="grid sm:grid-cols-3 gap-4">
            <Field label="Speech style"><select className={input} value={form.speech_style} onChange={(e) => set("speech_style", e.target.value)}>{Object.entries(STYLES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
            <Field label="Emojis"><select className={input} value={form.emoji_usage} onChange={(e) => set("emoji_usage", e.target.value as CompanionInput["emoji_usage"])}><option value="none">Never</option><option value="light">Occasionally</option><option value="frequent">Often</option></select></Field>
            <Field label="Reply length"><select className={input} value={form.reply_length} onChange={(e) => set("reply_length", e.target.value as CompanionInput["reply_length"])}><option value="adaptive">Adapt to me</option><option value="short">Short</option><option value="medium">Medium</option><option value="long">Long</option></select></Field>
          </div>
          <Slider label="Humor" value={form.humor} min={0} max={100} step={5} onChange={(v) => set("humor", v)} />
          <Field label="Interests (comma separated)"><ListInput value={form.interests} onChange={(v) => set("interests", v)} placeholder="cricket, old Bollywood songs, gardening" /></Field>
          <Field label="Catchphrases (comma separated)"><ListInput value={form.catchphrases} onChange={(v) => set("catchphrases", v)} placeholder="beta, chill maar" /></Field>
        </Section>

        <Section title="Behaviour" hint="Custom rules for how they act with you.">
          <Field label="Topics to avoid (comma separated)"><ListInput value={form.topics_to_avoid} onChange={(v) => set("topics_to_avoid", v)} placeholder="work stress, my ex" /></Field>
          <Field label="Custom instructions"><textarea className={input} rows={3} maxLength={1500} value={form.custom_instructions} onChange={(e) => set("custom_instructions", e.target.value)} placeholder="Always call me 'champ'. Remind me to drink water." /></Field>
          {([["ask_followups", "Follow up on things I mentioned before"], ["proactive_enabled", "Allow them to message me first (reminders, check-ins, special dates)"]] as const).map(([k, l]) => (
            <label key={k} className="flex items-center gap-3 text-sm"><input type="checkbox" checked={form[k]} onChange={(e) => set(k, e.target.checked)} /> {l}</label>
          ))}
        </Section>

        {!editing && (
          <Section title="Shared memories" hint="Things they should already know. They'll keep learning as you talk.">
            <div className="flex gap-2">
              <input className={input} maxLength={500} value={memoryText} onChange={(e) => setMemoryText(e.target.value)} placeholder="We went to Goa together in 2019"
                onKeyDown={(e) => { if (e.key === "Enter" && memoryText.trim()) { e.preventDefault(); setMemories([...memories, memoryText.trim()].slice(0, 30)); setMemoryText(""); } }} />
              <button type="button" className="btn-ghost px-4 rounded-lg" onClick={() => { if (memoryText.trim()) { setMemories([...memories, memoryText.trim()].slice(0, 30)); setMemoryText(""); } }}>Add</button>
            </div>
            {memories.map((m, i) => (
              <div key={i} className="flex items-center justify-between text-sm glass rounded-lg px-3 py-2">
                <span>{m}</span><button aria-label="Remove" onClick={() => setMemories(memories.filter((_, j) => j !== i))}><X className="w-4 h-4" /></button>
              </div>
            ))}
          </Section>
        )}

        {editing && id && (
          <Section title="Knowledge base" hint="Notes or .txt/.md documents they can draw on in conversations (trip plans, recipes, study notes…).">
            <KnowledgeBase companionId={id} />
          </Section>
        )}

        <Section title="Voice" hint="Upload 30 seconds to 2 minutes of clear speech to clone their voice for calls.">
          {existing?.has_voice && !voice && (
            <div className="flex items-center justify-between text-sm"><span>A cloned voice is active.</span><button onClick={removeVoice} className="text-destructive">Remove voice</button></div>
          )}
          <label className="flex items-center gap-3 glass rounded-lg px-4 py-3 cursor-pointer text-sm">
            <Upload className="w-4 h-4" /> {voice ? voice.name : existing?.has_voice ? "Replace voice sample" : "Choose an audio file"}
            <input type="file" accept="audio/*,.mp3,.wav,.m4a,.ogg,.webm,.aac,.flac" className="hidden" onChange={(e) => pickVoice(e.target.files?.[0])} />
          </label>
          {voice && (
            <label className="flex items-start gap-3 text-xs text-muted-foreground">
              <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} className="mt-0.5" />
              I have the right to use this recording, and the person (or their family) would be comfortable with their voice being recreated.
            </label>
          )}
          <div className="grid sm:grid-cols-2 gap-x-6">
            <Slider label="Stability" value={form.voice_settings.stability} min={0} max={1} step={0.05} onChange={(v) => set("voice_settings", { ...form.voice_settings, stability: v })} />
            <Slider label="Expressiveness" value={form.voice_settings.style} min={0} max={1} step={0.05} onChange={(v) => set("voice_settings", { ...form.voice_settings, style: v })} />
            <Slider label="Likeness" value={form.voice_settings.similarity_boost} min={0} max={1} step={0.05} onChange={(v) => set("voice_settings", { ...form.voice_settings, similarity_boost: v })} />
            <Slider label="Speed" value={form.voice_settings.speed} min={0.7} max={1.2} step={0.05} onChange={(v) => set("voice_settings", { ...form.voice_settings, speed: v })} fmt={(v) => `${v.toFixed(2)}x`} />
          </div>
        </Section>

        <div className="flex justify-end gap-3">
          <button className="btn-ghost px-5 py-2 rounded-xl" onClick={() => navigate(-1)}>Cancel</button>
          <button className="btn-primary px-6 py-2 rounded-xl flex items-center gap-2" disabled={saving} onClick={save}>
            {saving && <Loader2 className="w-4 h-4 animate-spin" />}{editing ? "Save changes" : "Create companion"}
          </button>
        </div>
      </div>
    </DashboardLayout>
  );
}

function KnowledgeBase({ companionId }: { companionId: string }) {
  const [docs, setDocs] = useState<KnowledgeDoc[]>([]);
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const load = () => api.knowledge(companionId).then(setDocs).catch((e) => toast.error(errMsg(e)));
  useEffect(() => { load(); }, [companionId]); // eslint-disable-line react-hooks/exhaustive-deps
  const add = async () => {
    setBusy(true);
    try { await api.addKnowledge(companionId, title, text, file); setTitle(""); setText(""); setFile(null); toast.success("Added"); load(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const remove = (doc: string) => api.deleteKnowledge(companionId, doc).then(load).catch((e) => toast.error(errMsg(e)));
  return (
    <div className="space-y-3">
      {docs.map((d) => (
        <div key={d.id} className="flex items-center justify-between rounded-lg bg-muted/40 px-3 py-2 text-sm">
          <span>{d.title} <span className="text-muted-foreground">· {d.chunks} part{d.chunks > 1 ? "s" : ""}</span></span>
          <button type="button" aria-label={`Delete ${d.title}`} onClick={() => remove(d.id)}><X className="w-4 h-4" /></button>
        </div>
      ))}
      <input className="input-3d w-full rounded-lg px-3 py-2 text-sm" placeholder="Title" value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} />
      <textarea className="input-3d w-full rounded-lg px-3 py-2 text-sm min-h-24" placeholder="Paste notes here…" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="flex items-center gap-3">
        <label className="btn-3d-secondary rounded-lg px-3 py-2 text-sm cursor-pointer flex items-center gap-2">
          <Upload className="w-4 h-4" />{file ? file.name : "Upload .txt / .md"}
          <input type="file" accept=".txt,.md,text/plain,text/markdown" className="hidden" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </label>
        <button type="button" className="btn-3d rounded-lg px-4 py-2 text-sm flex items-center gap-2" disabled={busy || (!text.trim() && !file)} onClick={add}>
          {busy && <Loader2 className="w-4 h-4 animate-spin" />}Add to knowledge
        </button>
      </div>
    </div>
  );
}
