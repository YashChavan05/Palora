import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { api, setUnauthorizedHandler, tokenStore, ApiError } from "@/lib/api";
import { encodeWav } from "@/lib/voiceCall";
import { CompanionAvatar, timeAgo } from "@/components/CompanionAvatar";

const streamOf = (parts: string[]) =>
  new ReadableStream({ start(c) { parts.forEach((p) => c.enqueue(new TextEncoder().encode(p))); c.close(); } });

beforeEach(() => { localStorage.clear(); vi.restoreAllMocks(); });

describe("api client", () => {
  it("parses NDJSON events split across network chunks", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(streamOf([
      '{"type":"start","user_message":{},"emotion":{"label":"joy"},"memories_used":[]}\n{"type":"del',
      'ta","text":"Hi "}\n{"type":"delta","text":"there"}\n', '{"type":"done","message":{"id":"m1"}}\n',
    ])));
    const events = [];
    for await (const e of api.sendMessage("c1", "hello")) events.push(e);
    expect(events.map((e) => e.type)).toEqual(["start", "delta", "delta", "done"]);
  });

  it("clears the token and notifies on 401", async () => {
    tokenStore.set("expired");
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ detail: "Your session has expired." }), { status: 401 }));
    await expect(api.me()).rejects.toThrow("Your session has expired.");
    expect(tokenStore.get()).toBeNull();
    expect(handler).toHaveBeenCalled();
  });

  it("reports network failures clearly", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    const err = await api.companions().catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(0);
  });
});

describe("voice", () => {
  it("encodes 16 kHz mono WAV with a valid header", async () => {
    const blob = encodeWav([new Float32Array(48000).fill(0.5)], 48000);
    const v = new DataView(await new Promise<ArrayBuffer>((res) => { const r = new FileReader(); r.onload = () => res(r.result as ArrayBuffer); r.readAsArrayBuffer(blob); }));
    expect(String.fromCharCode(v.getUint8(0), v.getUint8(1), v.getUint8(2), v.getUint8(3))).toBe("RIFF");
    expect(v.getUint32(24, true)).toBe(16000);
    expect(v.getUint32(40, true)).toBe(16000 * 2);
  });
});

describe("components", () => {
  it("renders companion initials and relative times", () => {
    render(<CompanionAvatar name="Asha Rao" />);
    expect(screen.getByText("AR")).toBeTruthy();
    expect(timeAgo(new Date(Date.now() - 2 * 3600e3).toISOString())).toBe("2h ago");
  });
});
