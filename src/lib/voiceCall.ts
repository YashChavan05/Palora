/**
 * Real-time voice call client: microphone capture via AudioWorklet, adaptive
 * energy-based voice activity detection, WAV encoding, ordered playback of the
 * companion's sentence-by-sentence audio, and barge-in (interrupting the companion).
 */
import { tokenStore, voiceSocketUrl } from "./api";

export type CallState = "connecting" | "listening" | "user-speaking" | "thinking" | "speaking" | "ended" | "error";
export interface CallEvents {
  onState: (s: CallState) => void;
  onTranscript: (t: string) => void;
  onReply: (t: string) => void;
  onLevel: (v: number) => void;
  onError: (msg: string) => void;
  onReady: (chatId: string) => void;
}

const WORKLET = `class Tap extends AudioWorkletProcessor{process(i){const c=i[0]&&i[0][0];if(c)this.port.postMessage(c.slice(0));return true}}registerProcessor("tap",Tap)`;
const TARGET_RATE = 16000;
const FRAME_MS = 20;
const PRE_ROLL_MS = 300;
const START_MS = 120;        // sustained speech needed to start an utterance
const BARGE_IN_MS = 280;     // stricter while the companion is talking (avoids echo self-interrupts)
const END_SILENCE_MS = 750;
const MIN_SPEECH_MS = 350;
const MAX_UTTERANCE_MS = 30000;

export function encodeWav(chunks: Float32Array[], inRate: number): Blob {
  const total = chunks.reduce((a, c) => a + c.length, 0);
  const ratio = inRate / TARGET_RATE;
  const outLen = Math.floor(total / ratio);
  const all = new Float32Array(total);
  let o = 0;
  for (const c of chunks) { all.set(c, o); o += c.length; }
  const pcm = new Int16Array(outLen);
  for (let i = 0; i < outLen; i++) {
    const start = Math.floor(i * ratio), end = Math.min(total, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = start; j < end; j++) sum += all[j];
    const v = Math.max(-1, Math.min(1, sum / Math.max(1, end - start)));
    pcm[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
  }
  const buf = new ArrayBuffer(44 + pcm.byteLength);
  const v = new DataView(buf);
  const str = (off: number, s: string) => [...s].forEach((ch, i) => v.setUint8(off + i, ch.charCodeAt(0)));
  str(0, "RIFF"); v.setUint32(4, 36 + pcm.byteLength, true); str(8, "WAVE"); str(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, TARGET_RATE, true);
  v.setUint32(28, TARGET_RATE * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); str(36, "data");
  v.setUint32(40, pcm.byteLength, true);
  new Int16Array(buf, 44).set(pcm);
  return new Blob([buf], { type: "audio/wav" });
}

export class VoiceCall {
  private ws: WebSocket | null = null;
  private ctx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private node: AudioWorkletNode | null = null;
  private frame: Float32Array[] = [];
  private frameLen = 0;
  private preRoll: Float32Array[] = [];
  private utterance: Float32Array[] = [];
  private speechMs = 0;
  private silenceMs = 0;
  private recording = false;
  private noiseFloor = 0.008;
  private queue: { seq: number; text: string; url: string }[] = [];
  private player: HTMLAudioElement | null = null;
  private heard: string[] = [];
  private state: CallState = "connecting";
  muted = false;

  constructor(private companionId: string, private chatId: string | null, private ev: CallEvents) {}

  private set(s: CallState) { this.state = s; this.ev.onState(s); }
  private get companionTalking() { return !!this.player || this.queue.length > 0; }

  async start() {
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    this.ctx = new AudioContext();
    await this.ctx.audioWorklet.addModule(URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" })));
    const src = this.ctx.createMediaStreamSource(this.stream);
    this.node = new AudioWorkletNode(this.ctx, "tap");
    this.node.port.onmessage = (e) => this.onSamples(e.data as Float32Array);
    src.connect(this.node);
    this.connect();
  }

  private connect() {
    const ws = new WebSocket(voiceSocketUrl());
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    ws.onopen = () => ws.send(JSON.stringify({ type: "auth", token: tokenStore.get(), companion_id: this.companionId, chat_id: this.chatId }));
    ws.onmessage = (e) => this.onMessage(JSON.parse(e.data));
    ws.onclose = () => { if (this.state !== "ended") { this.ev.onError("The call was disconnected."); this.stop("error"); } };
  }

  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- server message union, validated per case
  private onMessage(m: any) {
    switch (m.type) {
      case "ready": this.chatId = m.chat_id; this.ev.onReady(m.chat_id); this.set("listening"); break;
      case "status": this.set("thinking"); this.ev.onReply(""); break;
      case "transcript": this.ev.onTranscript(m.text); break;
      case "no_speech": this.set("listening"); break;
      case "audio": {
        const bytes = Uint8Array.from(atob(m.data), (c) => c.charCodeAt(0));
        this.queue.push({ seq: m.seq, text: m.text, url: URL.createObjectURL(new Blob([bytes], { type: "audio/mpeg" })) });
        if (!this.player) this.playNext();
        break;
      }
      case "turn_end": if (!this.companionTalking) this.set("listening"); break;
      case "error": this.ev.onError(m.detail); if (m.fatal) this.stop("error"); else if (!this.companionTalking) this.set("listening"); break;
    }
  }

  private playNext() {
    const next = this.queue.shift();
    if (!next) { this.player = null; if (this.state === "speaking") this.set("listening"); return; }
    if (next.seq === 0) this.heard = [];
    this.heard.push(next.text);
    this.ev.onReply(this.heard.join(" "));
    const a = new Audio(next.url);
    this.player = a;
    this.set("speaking");
    const done = () => { URL.revokeObjectURL(next.url); if (this.player === a) setTimeout(() => this.player === a && this.playNext(), 120); };
    a.onended = done;
    a.onerror = done;
    a.play().catch(done);
  }

  /** Stop the companion mid-sentence and tell the server what the user actually heard. */
  private interrupt() {
    if (!this.companionTalking) return;
    this.player?.pause();
    this.player = null;
    this.queue.forEach((q) => URL.revokeObjectURL(q.url));
    this.queue = [];
    this.ws?.send(JSON.stringify({ type: "interrupt", heard: this.heard.join(" ") }));
    this.heard = [];
  }

  private onSamples(chunk: Float32Array) {
    if (!this.ctx) return;
    const frameSize = Math.round((this.ctx.sampleRate * FRAME_MS) / 1000);
    this.frame.push(chunk);
    this.frameLen += chunk.length;
    if (this.frameLen < frameSize) return;
    const f = new Float32Array(this.frameLen);
    let o = 0;
    for (const c of this.frame) { f.set(c, o); o += c.length; }
    this.frame = []; this.frameLen = 0;
    let sum = 0;
    for (let i = 0; i < f.length; i++) sum += f[i] * f[i];
    const rms = Math.sqrt(sum / f.length);
    this.ev.onLevel(Math.min(1, rms * 12));
    if (this.muted || this.state === "ended" || this.state === "connecting") return;

    const talking = this.companionTalking;
    const threshold = Math.max(0.012, this.noiseFloor * (talking ? 4.5 : 3));
    const isSpeech = rms > threshold;
    if (!this.recording && !isSpeech) this.noiseFloor = this.noiseFloor * 0.98 + rms * 0.02;

    if (!this.recording) {
      this.preRoll.push(f);
      while (this.preRoll.length * FRAME_MS > PRE_ROLL_MS) this.preRoll.shift();
      this.speechMs = isSpeech ? this.speechMs + FRAME_MS : 0;
      if (this.speechMs >= (talking ? BARGE_IN_MS : START_MS)) {
        if (talking) this.interrupt();
        this.recording = true;
        this.utterance = [...this.preRoll];
        this.preRoll = [];
        this.silenceMs = 0;
        this.set("user-speaking");
      }
      return;
    }
    this.utterance.push(f);
    this.silenceMs = isSpeech ? 0 : this.silenceMs + FRAME_MS;
    if (isSpeech) this.speechMs += FRAME_MS;
    if (this.silenceMs >= END_SILENCE_MS || this.utterance.length * FRAME_MS >= MAX_UTTERANCE_MS) this.finishUtterance();
  }

  private finishUtterance() {
    this.recording = false;
    const chunks = this.utterance;
    this.utterance = [];
    const spoke = this.speechMs;
    this.speechMs = 0;
    if (spoke < MIN_SPEECH_MS || !this.ctx || this.ws?.readyState !== WebSocket.OPEN) { this.set("listening"); return; }
    this.ws.send(encodeWav(chunks, this.ctx.sampleRate));
    this.set("thinking");
  }

  setMuted(m: boolean) {
    this.muted = m;
    if (m && this.recording) { this.recording = false; this.utterance = []; this.speechMs = 0; this.set("listening"); }
  }

  stop(final: CallState = "ended") {
    if (this.state === "ended") return;
    this.set(final === "error" ? "error" : "ended");
    this.state = "ended";
    this.player?.pause();
    this.queue.forEach((q) => URL.revokeObjectURL(q.url));
    this.queue = [];
    try { if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ type: "end" })); this.ws?.close(); } catch { /* closed */ }
    this.node?.disconnect();
    this.stream?.getTracks().forEach((t) => t.stop());
    this.ctx?.close().catch(() => {});
    this.ctx = null;
  }
}
