import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Mic, MicOff, Phone, PhoneOff, MessageCircle } from "lucide-react";
import { toast } from "sonner";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { AnimatedAvatar } from "@/components/CompanionAvatar";
import { api } from "@/lib/api";
import { VoiceCall as Call, type CallState } from "@/lib/voiceCall";

const LABEL: Record<CallState, string> = {
  connecting: "Connecting…", listening: "Listening", "user-speaking": "You're speaking", thinking: "Thinking…",
  speaking: "Speaking (just talk to interrupt)", ended: "Call ended", error: "Call ended",
};

export default function VoiceCall() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const companions = useQuery({ queryKey: ["companions"], queryFn: api.companions });
  const companionId = params.get("id") || companions.data?.[0]?.id || null;
  const companion = companions.data?.find((c) => c.id === companionId);
  const [state, setState] = useState<CallState | "idle">("idle");
  const [transcript, setTranscript] = useState("");
  const [reply, setReply] = useState("");
  const [level, setLevel] = useState(0);
  const [muted, setMuted] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [chatId, setChatId] = useState<string | null>(params.get("chat"));
  const call = useRef<Call | null>(null);
  const active = state !== "idle" && state !== "ended" && state !== "error";

  useEffect(() => () => call.current?.stop(), []);
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [active]);

  const start = async () => {
    if (!companionId) return;
    if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode) return toast.error("Your browser doesn't support voice calls. Try Chrome, Edge or Safari.");
    setTranscript(""); setReply(""); setSeconds(0); setMuted(false);
    const c = new Call(companionId, chatId, {
      onState: setState, onTranscript: setTranscript, onReply: setReply, onLevel: setLevel,
      onError: (m) => toast.error(m), onReady: setChatId,
    });
    call.current = c;
    setState("connecting");
    try {
      await c.start();
    } catch {
      c.stop("error");
      toast.error("Microphone access is needed for calls. Allow it in your browser and try again.");
    }
  };
  const end = () => { call.current?.stop(); call.current = null; };
  const toggleMute = () => { const m = !muted; setMuted(m); call.current?.setMuted(m); };

  const ring = state === "speaking" ? 1.15 : state === "user-speaking" ? 1 + level * 0.4 : 1;
  return (
    <DashboardLayout>
      <div className="min-h-full flex flex-col items-center justify-center gap-8 p-8">
        {!active && (
          <select className="input-3d rounded-lg px-3 py-2 text-sm" value={companionId ?? ""} onChange={(e) => setParams({ id: e.target.value })}>
            {companions.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        )}
        {companions.isSuccess && !companions.data.length && <p className="text-muted-foreground">Create a companion first to start a call.</p>}
        {companion && (
          <>
            <div className="relative flex items-center justify-center w-56 h-56">
              <div className="absolute inset-0 rounded-full bg-palora-purple/20 transition-transform duration-150" style={{ transform: `scale(${active ? ring : 1})` }} />
              <div className={`absolute inset-4 rounded-full bg-palora-blue/10 ${state === "thinking" ? "animate-pulse" : ""}`} />
              <AnimatedAvatar name={companion.name} size={140} speaking={state === "speaking"} level={level} />
            </div>
            <div className="text-center space-y-1">
              <h1 className="font-display text-2xl font-bold">{companion.name}</h1>
              <p className="text-sm text-muted-foreground">
                {state === "idle" ? (companion.has_voice ? "Their own voice" : "Default voice") : LABEL[state]}
                {active && ` · ${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`}
                {muted && " · muted"}
              </p>
            </div>
            <div className="max-w-xl w-full space-y-3 min-h-24 text-center">
              {transcript && <p className="text-sm text-muted-foreground">You: “{transcript}”</p>}
              {reply && <p className="text-base">{reply}</p>}
            </div>
            <div className="flex gap-4">
              {active ? (
                <>
                  <button aria-label={muted ? "Unmute" : "Mute"} onClick={toggleMute} className={`w-14 h-14 rounded-full flex items-center justify-center ${muted ? "bg-destructive/80 text-white" : "glass"}`}>
                    {muted ? <MicOff className="w-5 h-5" /> : <Mic className="w-5 h-5" />}
                  </button>
                  <button aria-label="End call" onClick={end} className="w-14 h-14 rounded-full bg-destructive text-white flex items-center justify-center"><PhoneOff className="w-5 h-5" /></button>
                </>
              ) : (
                <>
                  <button onClick={start} className="btn-primary px-6 h-14 rounded-full flex items-center gap-2"><Phone className="w-5 h-5" /> {state === "idle" ? "Start call" : "Call again"}</button>
                  {chatId && (state === "ended" || state === "error") && (
                    <button onClick={() => navigate(`/chat?id=${chatId}`)} className="btn-ghost px-5 h-14 rounded-full flex items-center gap-2"><MessageCircle className="w-5 h-5" /> View transcript</button>
                  )}
                </>
              )}
            </div>
            <p className="text-xs text-muted-foreground max-w-md text-center">Use headphones for the best experience. The call shares memories with your text chats, and everything said is saved to your conversation.</p>
          </>
        )}
      </div>
    </DashboardLayout>
  );
}
