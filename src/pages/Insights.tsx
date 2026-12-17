import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Area, AreaChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { api, errMsg } from "@/lib/api";

const moodWord = (v: number | null) => (v === null ? "—" : v > 0.35 ? "Bright" : v > 0.1 ? "Good" : v > -0.1 ? "Mixed" : v > -0.35 ? "Low" : "Heavy");

export default function Insights() {
  const [days, setDays] = useState(30);
  const [companionId, setCompanionId] = useState("");
  const companions = useQuery({ queryKey: ["companions"], queryFn: api.companions });
  const mood = useQuery({ queryKey: ["mood", days, companionId], queryFn: () => api.mood(days, companionId || undefined) });
  const d = mood.data;
  const dist = Object.entries(d?.distribution ?? {});
  const total = dist.reduce((a, [, n]) => a + n, 0);

  return (
    <DashboardLayout>
      <div className="p-6 md:p-8 max-w-5xl mx-auto space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div><h1 className="font-display text-3xl font-bold">Mood insights</h1><p className="text-sm text-muted-foreground">How you've been feeling, based on your conversations. Only you can see this.</p></div>
          <div className="flex gap-2">
            <select className="input-3d rounded-lg px-3 py-2 text-sm" value={companionId} onChange={(e) => setCompanionId(e.target.value)}>
              <option value="">All companions</option>{companions.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
            <select className="input-3d rounded-lg px-3 py-2 text-sm" value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {[7, 30, 90, 365].map((n) => <option key={n} value={n}>Last {n} days</option>)}
            </select>
          </div>
        </div>
        {mood.isLoading && <p className="text-muted-foreground">Loading…</p>}
        {mood.isError && <p className="text-destructive">{errMsg(mood.error)}</p>}
        {d && d.total === 0 && <p className="text-muted-foreground">No mood data yet. It builds up as you talk with your companions.</p>}
        {d && d.total > 0 && (
          <>
            <div className="grid grid-cols-3 gap-4">
              <div className="stat-card rounded-2xl p-5"><p className="text-2xl font-bold">{moodWord(d.average_valence)}</p><p className="text-sm text-muted-foreground">Overall mood</p></div>
              <div className="stat-card rounded-2xl p-5"><p className="text-2xl font-bold">{d.trend > 0.1 ? "Improving" : d.trend < -0.1 ? "Dipping" : "Steady"}</p><p className="text-sm text-muted-foreground">Trend</p></div>
              <div className="stat-card rounded-2xl p-5"><p className="text-2xl font-bold capitalize">{dist[0]?.[0] ?? "neutral"}</p><p className="text-sm text-muted-foreground">Most frequent feeling</p></div>
            </div>
            <div className="card-3d rounded-2xl p-5">
              <p className="font-semibold mb-3">Daily mood</p>
              <div className="h-64">
                <ResponsiveContainer>
                  <AreaChart data={d.daily}>
                    <defs><linearGradient id="mood" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="hsl(263 70% 57%)" stopOpacity={0.5} /><stop offset="100%" stopColor="hsl(263 70% 57%)" stopOpacity={0} /></linearGradient></defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" />
                    <XAxis dataKey="date" tick={{ fontSize: 11 }} stroke="hsl(var(--muted-foreground))" />
                    <YAxis domain={[-1, 1]} ticks={[-1, 0, 1]} tickFormatter={(v) => (v > 0 ? "😊" : v < 0 ? "😔" : "😐")} stroke="hsl(var(--muted-foreground))" />
                    <ReferenceLine y={0} stroke="hsl(var(--muted-foreground))" />
                    <Tooltip contentStyle={{ background: "hsl(var(--card))", border: "1px solid hsl(var(--border))", borderRadius: 8 }}
                      formatter={(v: number, _n, p) => [`${moodWord(v)} (${p.payload.dominant}, ${p.payload.count} msgs)`, "Mood"]} />
                    <Area type="monotone" dataKey="avg_valence" stroke="hsl(263 70% 57%)" fill="url(#mood)" strokeWidth={2} />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </div>
            <div className="grid md:grid-cols-2 gap-4">
              <div className="card-3d rounded-2xl p-5 space-y-2">
                <p className="font-semibold">Feelings</p>
                {dist.map(([label, n]) => (
                  <div key={label} className="text-sm"><div className="flex justify-between capitalize"><span>{label}</span><span className="text-muted-foreground">{Math.round((n / total) * 100)}%</span></div>
                    <div className="h-1.5 rounded-full bg-muted"><div className="h-full rounded-full bg-gradient-to-r from-palora-purple to-palora-blue" style={{ width: `${(n / total) * 100}%` }} /></div></div>
                ))}
                {!dist.length && <p className="text-sm text-muted-foreground">Mostly neutral so far.</p>}
              </div>
              <div className="card-3d rounded-2xl p-5 space-y-2">
                <p className="font-semibold">What's been on your mind</p>
                {d.highlights.map((h, i) => <p key={i} className="text-sm"><span className="capitalize text-palora-purple">{h.label}</span> · {h.cause} <span className="text-xs text-muted-foreground">{new Date(h.created_at).toLocaleDateString()}</span></p>)}
                {!d.highlights.length && <p className="text-sm text-muted-foreground">Nothing notable yet.</p>}
              </div>
            </div>
          </>
        )}
      </div>
    </DashboardLayout>
  );
}
