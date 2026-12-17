import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { api, errMsg, tokenStore, type Settings as S } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { disablePush, enablePush } from "@/lib/push";

const input = "input-3d rounded-lg px-3 py-2 text-sm";
const Section = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="card-3d rounded-2xl p-5 space-y-4"><h2 className="font-semibold">{title}</h2>{children}</section>
);
const Row = ({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) => (
  <div role="group" aria-label={label} className="flex items-center justify-between gap-4">
    <div><p className="text-sm">{label}</p>{hint && <p className="text-xs text-muted-foreground">{hint}</p>}</div>{children}
  </div>
);
const Switch = ({ on, onChange, disabled }: { on: boolean; onChange: (v: boolean) => void; disabled?: boolean }) => (
  <button role="switch" aria-checked={on} disabled={disabled} onClick={() => onChange(!on)}
    className={`w-11 h-6 rounded-full relative transition-colors disabled:opacity-40 ${on ? "bg-palora-purple" : "bg-muted"}`}>
    <span className={`absolute top-0.5 w-5 h-5 rounded-full bg-white transition-all ${on ? "left-5" : "left-0.5"}`} />
  </button>
);
const ZONES: string[] = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf?.("timeZone") ?? ["UTC"];

export default function Settings() {
  const { user, refresh, logout } = useAuth();
  const companions = useQuery({ queryKey: ["companions"], queryFn: api.companions });
  const [s, setS] = useState<S>(user!.settings);
  const [name, setName] = useState(user?.name ?? "");
  const [pw, setPw] = useState({ current: "", next: "" });
  const [isDark, setIsDark] = useState(() => !document.documentElement.classList.contains("light"));

  const update = async (patch: Partial<S>) => {
    const prev = s;
    setS({ ...s, ...patch });
    try { setS(await api.updateSettings(patch)); refresh(); } catch (e) { setS(prev); toast.error(errMsg(e)); }
  };
  const browserNotifs = async (on: boolean) => {
    if (on && "Notification" in window && (await Notification.requestPermission()) !== "granted")
      return toast.error("Notifications are blocked in your browser settings");
    update({ browser_notifications: on });
  };
  const pushToggle = async (on: boolean) => {
    try { if (on) await enablePush(); else await disablePush(); update({ push_notifications: on }); }
    catch (e) { toast.error(errMsg(e)); }
  };
  const theme = (dark: boolean) => {
    document.documentElement.classList.toggle("light", !dark);
    localStorage.setItem("palora-theme", dark ? "dark" : "light");
    setIsDark(dark);
  };
  const saveName = async () => {
    if (!name.trim()) return;
    try { await api.updateProfile(name.trim()); await refresh(); toast.success("Name updated"); } catch (e) { toast.error(errMsg(e)); }
  };
  const changePw = async () => {
    if (pw.next.length < 8) return toast.error("New password must be at least 8 characters");
    try {
      const r = await api.changePassword(pw.current, pw.next);
      tokenStore.set(r.access_token);
      setPw({ current: "", next: "" });
      toast.success("Password changed. Other devices were signed out.");
    } catch (e) { toast.error(errMsg(e)); }
  };
  const exportData = async () => {
    try {
      const url = URL.createObjectURL(await api.exportData());
      Object.assign(document.createElement("a"), { href: url, download: "palora-export.json" }).click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { toast.error(errMsg(e)); }
  };
  const logoutAll = async () => {
    try { await api.logoutAll(); logout(); } catch (e) { toast.error(errMsg(e)); }
  };
  const deleteAccount = async () => {
    const password = prompt("This permanently deletes your account, companions, chats, memories and cloned voices. Enter your password to confirm:");
    if (!password) return;
    try { await api.deleteAccount(password); toast.success("Your account was deleted"); logout(); } catch (e) { toast.error(errMsg(e)); }
  };

  const off = !s.notifications;
  return (
    <DashboardLayout>
      <div className="p-6 md:p-8 max-w-3xl mx-auto space-y-5 pb-20">
        <h1 className="font-display text-3xl font-bold">Settings</h1>

        <Section title="Profile">
          <Row label="Email"><span className="text-sm text-muted-foreground">{user?.email}</span></Row>
          <Row label="Name"><div className="flex gap-2"><input className={input} maxLength={60} value={name} onChange={(e) => setName(e.target.value)} /><button className="btn-ghost px-3 rounded-lg text-sm" onClick={saveName}>Save</button></div></Row>
          <Row label="Time zone" hint="Used for reminders, check-ins and quiet hours.">
            <select className={input} value={s.timezone} onChange={(e) => update({ timezone: e.target.value })}>{[...new Set([s.timezone, ...ZONES])].map((z) => <option key={z}>{z}</option>)}</select>
          </Row>
          <Row label="Dark mode"><Switch on={isDark} onChange={theme} /></Row>
        </Section>

        <Section title="Your companions reaching out">
          <Row label="Allow companions to message first" hint="Master switch for everything below."><Switch on={s.notifications} onChange={(v) => update({ notifications: v })} /></Row>
          <Row label="Reminders" hint="Before plans you mention (exams, appointments…)"><Switch disabled={off} on={s.reminders} onChange={(v) => update({ reminders: v })} /></Row>
          <Row label="Follow-ups" hint="Asking how things went afterwards"><Switch disabled={off} on={s.followups} onChange={(v) => update({ followups: v })} /></Row>
          <Row label="Birthdays & anniversaries"><Switch disabled={off} on={s.important_dates} onChange={(v) => update({ important_dates: v })} /></Row>
          <Row label="Daily check-in" hint="Only if you haven't talked that day">
            <div className="flex items-center gap-2">
              <input type="time" className={input} disabled={off || !s.daily_checkin} value={s.checkin_time} onChange={(e) => e.target.value && update({ checkin_time: e.target.value })} />
              <Switch disabled={off} on={s.daily_checkin} onChange={(v) => update({ daily_checkin: v })} />
            </div>
          </Row>
          {s.daily_checkin && (
            <Row label="Who checks in">
              <select className={input} value={s.checkin_companion_id ?? ""} onChange={(e) => update({ checkin_companion_id: e.target.value || null })}>
                <option value="">Whoever I talk to most</option>{companions.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            </Row>
          )}
          <Row label="Quiet hours" hint="Messages wait until quiet hours end">
            <div className="flex items-center gap-2">
              <input type="time" className={input} disabled={!s.quiet_hours_enabled} value={s.quiet_start} onChange={(e) => e.target.value && update({ quiet_start: e.target.value })} />
              <span className="text-xs">to</span>
              <input type="time" className={input} disabled={!s.quiet_hours_enabled} value={s.quiet_end} onChange={(e) => e.target.value && update({ quiet_end: e.target.value })} />
              <Switch on={s.quiet_hours_enabled} onChange={(v) => update({ quiet_hours_enabled: v })} />
            </div>
          </Row>
          <Row label="Push notifications" hint="On this device, even when Palora is closed"><Switch on={s.push_notifications} onChange={pushToggle} /></Row>
          <Row label="Browser notifications" hint="While Palora is open in a tab"><Switch on={s.browser_notifications} onChange={browserNotifs} /></Row>
          <Row label="Hide message previews" hint="Notifications show 'New message' only"><Switch on={s.private_previews} onChange={(v) => update({ private_previews: v })} /></Row>
        </Section>

        <Section title="Conversation">
          <Row label="Read replies aloud" hint="Play the companion's voice automatically in text chat"><Switch on={s.voice_autoplay} onChange={(v) => update({ voice_autoplay: v })} /></Row>
          <Row label="Call sounds"><Switch on={s.call_sounds} onChange={(v) => update({ call_sounds: v })} /></Row>
          <Row label="Learn from conversations" hint="Let companions remember new facts, dates and preferences. Existing memories are kept either way."><Switch on={s.memory_learning} onChange={(v) => update({ memory_learning: v })} /></Row>
        </Section>

        <Section title="Security & data">
          <div className="flex flex-wrap gap-2">
            <input type="password" autoComplete="current-password" className={input} placeholder="Current password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} />
            <input type="password" autoComplete="new-password" className={input} placeholder="New password (8+ chars)" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} />
            <button className="btn-ghost px-3 rounded-lg text-sm" onClick={changePw}>Change password</button>
          </div>
          <div className="flex flex-wrap gap-2">
            <button className="btn-ghost px-3 py-2 rounded-lg text-sm" onClick={exportData}>Download my data</button>
            <button className="btn-ghost px-3 py-2 rounded-lg text-sm" onClick={logoutAll}>Sign out on all devices</button>
            <button className="px-3 py-2 rounded-lg text-sm text-destructive border border-destructive/40" onClick={deleteAccount}>Delete account</button>
          </div>
        </Section>
      </div>
    </DashboardLayout>
  );
}
