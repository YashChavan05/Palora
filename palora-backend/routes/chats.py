import json
import logging
import queue
import threading
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core import ratelimit
from core.security import get_current_user
from core.utils import as_utc, public, utcnow
from database import get_db
from routes.companions import owned as owned_companion
from services import background, conversation, llm, voice

router = APIRouter()
log = logging.getLogger("palora.chats")
GREETING_GAP = timedelta(hours=6)


class ChatCreate(BaseModel):
    companion_id: str
    title: str | None = Field(None, max_length=80)


class ChatRename(BaseModel):
    title: str = Field(min_length=1, max_length=80)


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=conversation.MAX_MESSAGE_CHARS)


def owned_chat(db, user, chat_id) -> dict:
    chat = db.chats.find_one({"_id": chat_id, "user_id": user["_id"]})
    if not chat:
        raise HTTPException(404, "Chat not found")
    return chat


def chat_out(db, chat: dict, companions: dict | None = None) -> dict:
    out = public(chat, exclude=("summarized_count",))
    c = (companions or {}).get(chat["companion_id"]) or db.companions.find_one({"_id": chat["companion_id"]}, {"name": 1})
    out["companion_name"] = c["name"] if c else None
    return out


@router.get("")
def list_chats(companion_id: str | None = None, user=Depends(get_current_user), db=Depends(get_db)):
    q = {"user_id": user["_id"], **({"companion_id": companion_id} if companion_id else {})}
    comps = {c["_id"]: c for c in db.companions.find({"user_id": user["_id"]}, {"name": 1})}
    return [chat_out(db, c, comps) for c in db.chats.find(q).sort("updated_at", -1).limit(200)]


@router.post("", status_code=201)
def create_chat(body: ChatCreate, user=Depends(get_current_user), db=Depends(get_db)):
    c = owned_companion(db, user, body.companion_id)
    return chat_out(db, conversation.create_chat(db, user["_id"], c["_id"], body.title))


@router.post("/open")
def open_chat(body: ChatCreate, user=Depends(get_current_user), db=Depends(get_db)):
    """Most recent chat with a companion, created if there is none."""
    c = owned_companion(db, user, body.companion_id)
    return chat_out(db, conversation.get_or_create_chat(db, user["_id"], c["_id"]))


@router.get("/{chat_id}")
def get_chat(chat_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    return chat_out(db, owned_chat(db, user, chat_id))


@router.patch("/{chat_id}")
def rename_chat(chat_id: str, body: ChatRename, user=Depends(get_current_user), db=Depends(get_db)):
    chat = owned_chat(db, user, chat_id)
    db.chats.update_one({"_id": chat["_id"]}, {"$set": {"title": body.title.strip()}})
    return chat_out(db, db.chats.find_one({"_id": chat["_id"]}))


@router.delete("/{chat_id}")
def delete_chat(chat_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    chat = owned_chat(db, user, chat_id)
    for coll in ("messages", "notifications", "emotion_logs"):
        db[coll].delete_many({"chat_id": chat["_id"], "user_id": user["_id"]})
    db.scheduled_events.update_many({"chat_id": chat["_id"]}, {"$set": {"chat_id": None}})
    db.chats.delete_one({"_id": chat["_id"]})
    return {"message": "Chat deleted"}


@router.get("/{chat_id}/messages")
def get_messages(chat_id: str, before_seq: int | None = None, limit: int = Query(50, ge=1, le=200),
                 user=Depends(get_current_user), db=Depends(get_db)):
    chat = owned_chat(db, user, chat_id)
    q = {"chat_id": chat["_id"], **({"seq": {"$lt": before_seq}} if before_seq else {})}
    docs = list(db.messages.find(q).sort("seq", -1).limit(limit))
    return {"messages": [public(m) for m in reversed(docs)], "has_more": len(docs) == limit}


def _event(obj: dict) -> str:
    return json.dumps(obj, default=str) + "\n"


@router.post("/{chat_id}/messages")
def send_message(chat_id: str, body: MessageIn, user=Depends(get_current_user), db=Depends(get_db)):
    """Streams NDJSON events: start -> delta* -> done | error."""
    ratelimit.check(f"msg:{user['_id']}", 30, 60)
    chat = owned_chat(db, user, chat_id)
    companion = owned_companion(db, user, chat["companion_id"])
    turn = conversation.prepare_turn(db, user=user, companion=companion, chat=chat, text=body.content)

    q: queue.Queue = queue.Queue()

    def produce():
        """Runs independently of the HTTP connection: the reply is finished, saved and learned from even if the
        user leaves the page mid-stream."""
        parts: list[str] = []
        finished = False
        try:
            for delta in llm.stream(turn.messages):
                parts.append(delta)
                q.put(("delta", delta))
            finished = True
        except Exception:
            log.warning("Reply generation failed for chat %s", chat_id, exc_info=True)
        msg = None
        try:
            msg = conversation.finalize_turn(db, turn, "".join(parts), interrupted=not finished)
        except Exception:
            log.exception("Saving reply failed for chat %s", chat_id)
        finally:
            q.put(("end", msg))

    def gen():
        yield _event({"type": "start", "user_message": public(turn.user_message), "emotion": turn.emotion,
                      "memories_used": [{"id": m["_id"], "content": m["content"]} for m in turn.memories]})
        while True:
            kind, value = q.get()
            if kind == "delta":
                yield _event({"type": "delta", "text": value})
                continue
            yield (_event({"type": "done", "message": public(value)}) if value else
                   _event({"type": "error", "detail": "I couldn't reply just now. Please try again in a moment."}))
            return

    if background.INLINE:
        produce()
    else:
        threading.Thread(target=produce, daemon=True, name=f"reply-{chat_id[:8]}").start()
    return StreamingResponse(gen(), media_type="application/x-ndjson", headers={"X-Accel-Buffering": "no"})


@router.post("/{chat_id}/greeting")
def greeting(chat_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    """Context-aware greeting when the user opens a chat after a while (at most once per 6h)."""
    chat = owned_chat(db, user, chat_id)
    companion = owned_companion(db, user, chat["companion_id"])
    now = utcnow()
    last = as_utc(chat.get("last_message_at"))
    if last and now - last < GREETING_GAP:
        return {"message": None}
    claimed = db.chats.find_one_and_update(
        {"_id": chat["_id"], "$or": [{"greeting_at": None}, {"greeting_at": {"$lt": now - GREETING_GAP}}]},
        {"$set": {"greeting_at": now}})
    if not claimed:
        return {"message": None}
    task = ("The user just opened your chat" + (" for the first time. Introduce yourself warmly in character and invite them to talk."
            if not last else ". Greet them naturally for the time of day; if it fits, mention something from your history "
            "together, an open thread or something coming up for them. 1-2 sentences."))
    try:
        msg = conversation.generate_proactive(db, user=user, companion=companion, task=task,
                                              query="recent life updates", kind="greeting", chat=chat,
                                              only_if_count=claimed.get("message_count", 0))
    except (llm.LLMError, conversation.ChatGone):
        db.chats.update_one({"_id": chat["_id"]}, {"$set": {"greeting_at": None}})
        return {"message": None}
    if msg is None:  # the user started talking while the greeting was being written
        return {"message": None}
    return {"message": public({k: v for k, v in msg.items() if k != "_chat"})}


@router.get("/{chat_id}/messages/{message_id}/audio")
def message_audio(chat_id: str, message_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    ratelimit.check(f"tts:{user['_id']}", 20, 60)
    chat = owned_chat(db, user, chat_id)
    msg = db.messages.find_one({"_id": message_id, "chat_id": chat["_id"], "role": "assistant"})
    if not msg:
        raise HTTPException(404, "Message not found")
    companion = owned_companion(db, user, chat["companion_id"])
    prev = db.messages.find_one({"chat_id": chat["_id"], "seq": msg["seq"] - 1, "role": "user"})
    try:
        audio = voice.tts(msg["content"], companion.get("voice_id"),
                          voice.voice_settings_for(companion, (prev or {}).get("emotion")))
    except voice.VoiceError as e:
        raise HTTPException(502, str(e))
    return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})
