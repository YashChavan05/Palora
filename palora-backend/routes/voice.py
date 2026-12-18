"""Real-time voice calls over WebSocket.

Client -> server
  {"type": "auth", "token", "companion_id", "chat_id"?}     first message
  <binary>  one utterance as 16 kHz mono WAV (client-side VAD decides boundaries)
  {"type": "interrupt", "heard": "text the user actually heard"}   barge-in
  {"type": "end"}
Server -> client
  ready | status | transcript | no_speech | ai_text | audio (base64 mp3, per sentence) | turn_end | error
"""
import asyncio
import base64
import json
import logging
import re
import threading

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from core import ratelimit
from core.config import get_settings
from core.security import user_from_token
from database import get_db
from services import conversation, llm, voice

router = APIRouter()
log = logging.getLogger("palora.voice_ws")
MAX_UTTERANCE = 3 * 1024 * 1024  # ~90 s of 16 kHz WAV
_SENTENCE = re.compile(r"(.+?[.!?…]+[\"')\]]?)(\s+|$)", re.S)


def split_sentences(buf: str, final: bool = False) -> tuple[list[str], str]:
    out = []
    while (m := _SENTENCE.match(buf)) and (m.group(2) or final):
        out.append(m.group(1).strip())
        buf = buf[m.end():]
    if len(buf) > 220 and "," in buf[:200]:  # very long clause: break at a comma for faster first audio
        cut = buf.rfind(",", 0, 200) + 1
        out.append(buf[:cut].strip())
        buf = buf[cut:].lstrip()
    if final and buf.strip():
        out.append(buf.strip())
        buf = ""
    return [s for s in out if s], buf


class Call:
    def __init__(self, ws: WebSocket, db, user, companion, chat):
        self.ws, self.db, self.user, self.companion, self.chat = ws, db, user, companion, chat
        self.lock = asyncio.Lock()
        self.task: asyncio.Task | None = None
        self.heard: str | None = None

    async def send(self, **msg):
        async with self.lock:
            await self.ws.send_json(msg)

    async def turn(self, audio: bytes):
        stop = threading.Event()
        turn, spoken = None, []
        try:
            await self.send(type="status", state="thinking")
            stt = await asyncio.to_thread(voice.transcribe, audio, "utterance.wav", self.companion.get("language") or "English")
            text = stt["text"]
            if not text:
                await self.send(type="no_speech")
                return
            await self.send(type="transcript", text=text)
            try:
                pros = await asyncio.to_thread(voice.prosody, audio, len(text.split()))
            except voice.VoiceError:
                pros = None
            turn = await asyncio.to_thread(conversation.prepare_turn, self.db, user=self.user, companion=self.companion,
                                           chat=self.chat, text=text, modality="voice", prosody=pros)
            vs = voice.voice_settings_for(self.companion, turn.emotion["label"])
            loop, q = asyncio.get_running_loop(), asyncio.Queue()

            def produce():
                try:
                    for d in llm.stream(turn.messages, max_tokens=220):
                        if stop.is_set():
                            break
                        loop.call_soon_threadsafe(q.put_nowait, d)
                except llm.LLMError as e:
                    loop.call_soon_threadsafe(q.put_nowait, e)
                loop.call_soon_threadsafe(q.put_nowait, None)

            threading.Thread(target=produce, daemon=True).start()
            buf, seq, pending = "", 0, []
            while True:
                item = await q.get()
                if isinstance(item, Exception):
                    raise item
                final = item is None
                buf += item or ""
                sentences, buf = split_sentences(buf, final)
                for s in sentences:
                    pending.append((seq, s, asyncio.create_task(asyncio.to_thread(voice.tts, s, self.companion.get("voice_id"), vs))))
                    seq += 1
                while pending and (pending[0][2].done() or final):  # send audio strictly in order
                    i, s, t = pending.pop(0)
                    data = await t
                    await self.send(type="audio", seq=i, text=s, data=base64.b64encode(data).decode())
                    spoken.append(s)
                if final:
                    break
            await asyncio.to_thread(conversation.finalize_turn, self.db, turn, " ".join(spoken))
            turn = None
            await self.send(type="turn_end")
        except asyncio.CancelledError:
            stop.set()
            if turn is not None:
                heard = (self.heard or "").strip()
                await asyncio.to_thread(conversation.finalize_turn, self.db, turn, heard, interrupted=True)
            raise
        except Exception as e:  # never leave the call hanging, whatever failed
            stop.set()
            log.warning("Voice turn failed: %s", e, exc_info=not isinstance(e, (voice.VoiceError, llm.LLMError)))
            if turn is not None and spoken:
                await asyncio.to_thread(conversation.finalize_turn, self.db, turn, " ".join(spoken), interrupted=True)
            await self.send(type="error", detail="I had trouble hearing or answering that. Try again?")

    async def cancel(self, heard: str | None = None):
        if self.task and not self.task.done():
            self.heard = heard
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass
        self.heard = None


@router.websocket("/voice/ws")
async def voice_ws(ws: WebSocket):
    origin = (ws.headers.get("origin") or "").rstrip("/")
    if origin and origin not in get_settings().origins:
        await ws.close(code=4403)
        return
    await ws.accept()
    db = get_db()
    call = None
    try:
        first = await asyncio.wait_for(ws.receive_json(), timeout=15)
        user = await asyncio.to_thread(user_from_token, first.get("token"), db)
        companion = user and db.companions.find_one({"_id": first.get("companion_id"), "user_id": user["_id"]})
        if not user or not companion:
            await ws.send_json({"type": "error", "detail": "Not authorised", "fatal": True})
            await ws.close(code=4401)
            return
        chat = None
        if first.get("chat_id"):
            chat = db.chats.find_one({"_id": first["chat_id"], "user_id": user["_id"], "companion_id": companion["_id"]})
        chat = chat or await asyncio.to_thread(conversation.get_or_create_chat, db, user["_id"], companion["_id"])
        call = Call(ws, db, user, companion, chat)
        await call.send(type="ready", chat_id=chat["_id"], companion={"id": companion["_id"], "name": companion["name"]})
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                data = msg["bytes"]
                if len(data) > MAX_UTTERANCE:
                    await call.send(type="error", detail="That was too long to process. Try shorter turns.")
                    continue
                if get_settings().rate_limit_enabled and ratelimit.limiter.hit(f"voice:{user['_id']}", 30, 60):
                    await call.send(type="error", detail="Slow down a little, I'm still catching up.")
                    continue
                await call.cancel(call.heard)
                call.task = asyncio.create_task(call.turn(data))
            elif msg.get("text"):
                try:
                    data = json.loads(msg["text"])
                except ValueError:
                    continue
                if data.get("type") == "interrupt":
                    await call.cancel(str(data.get("heard") or "")[:4000])
                elif data.get("type") == "end":
                    break
    except (WebSocketDisconnect, asyncio.TimeoutError):
        pass
    except Exception:
        log.exception("Voice socket error")
    finally:
        if call:
            await call.cancel(call.heard)
        try:
            await ws.close()
        except Exception:
            pass
