"""One conversation pipeline shared by text chat, voice calls and proactive messages.

    prepare_turn()  -> save user message, classify emotion, retrieve memories, build prompt
    (stream/generate the reply)
    finalize_turn() -> save assistant message, schedule background understanding
"""
import logging
from dataclasses import dataclass, field
from datetime import datetime

from pymongo import DESCENDING, ReturnDocument

from core.utils import as_utc, new_id, truncate, utcnow
from services import knowledge, background, context_builder, extraction, llm, memory_engine, summarizer
from services import emotion as emotion_svc
from services.user_settings import effective, local_now

log = logging.getLogger("palora.conversation")

MAX_MESSAGE_CHARS = 4000


class ChatGone(RuntimeError):
    pass


def create_chat(db, user_id: str, companion_id: str, title: str | None = None) -> dict:
    now = utcnow()
    chat = {
        "_id": new_id(),
        "user_id": user_id,
        "companion_id": companion_id,
        "title": title,
        "created_at": now,
        "updated_at": now,
        "message_count": 0,
        "summarized_count": 0,
        "summary": None,
        "last_message_preview": None,
        "last_message_role": None,
        "last_message_at": None,
    }
    db.chats.insert_one(chat)
    return chat


def latest_chat(db, user_id: str, companion_id: str) -> dict | None:
    return db.chats.find_one({"user_id": user_id, "companion_id": companion_id}, sort=[("updated_at", DESCENDING)])


def get_or_create_chat(db, user_id: str, companion_id: str) -> dict:
    return latest_chat(db, user_id, companion_id) or create_chat(db, user_id, companion_id)


def add_message(
    db,
    chat: dict,
    role: str,
    content: str,
    *,
    modality: str = "text",
    kind: str = "message",
    emotion: str | None = None,
    interrupted: bool = False,
    now: datetime | None = None,
) -> dict:
    now = now or utcnow()
    updated = db.chats.find_one_and_update(
        {"_id": chat["_id"]},
        {"$inc": {"message_count": 1}},
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        raise ChatGone("Chat no longer exists")
    doc = {
        "_id": new_id(),
        "chat_id": chat["_id"],
        "user_id": chat["user_id"],
        "companion_id": chat["companion_id"],
        "seq": int(updated["message_count"]),
        "role": role,
        "content": content,
        "modality": modality,
        "kind": kind,
        "emotion": emotion,
        "interrupted": interrupted,
        "created_at": now,
    }
    db.messages.insert_one(doc)
    db.chats.update_one(
        {"_id": chat["_id"]},
        {"$set": {"updated_at": now, "last_message_at": now, "last_message_role": role,
                  "last_message_preview": truncate(content, 140)}},
    )
    return doc


@dataclass
class Turn:
    user: dict
    companion: dict
    chat: dict
    user_message: dict
    emotion: dict
    memories: list[dict]
    messages: list[dict]
    modality: str
    prosody: dict | None = None
    extra: dict = field(default_factory=dict)


def prepare_turn(db, *, user: dict, companion: dict, chat: dict, text: str, modality: str = "text",
                 prosody: dict | None = None) -> Turn:
    now = utcnow()
    text = text.strip()[:MAX_MESSAGE_CHARS]
    emo = emotion_svc.classify(text)
    user_msg = add_message(db, chat, "user", text, modality=modality, emotion=emo["label"], now=now)
    db.emotion_logs.insert_one({
        "_id": new_id(), "user_id": user["_id"], "companion_id": companion["_id"], "chat_id": chat["_id"],
        "message_id": user_msg["_id"], "label": emo["label"], "valence": emo["valence"],
        "intensity": emo["intensity"], "cause": None, "source": emo["source"], "modality": modality,
        "created_at": now,
    })
    memories = memory_engine.retrieve(db, user_id=user["_id"], companion_id=companion["_id"], query=text, now=now)
    fresh_chat = db.chats.find_one({"_id": chat["_id"]}) or chat
    messages = context_builder.build(
        db, user=user, companion=companion, chat=fresh_chat, mode="voice" if modality == "voice" else "text",
        user_text=text, user_message_id=user_msg["_id"], emotion=emo, memories=memories, prosody=prosody, now=now,
        knowledge=knowledge.search(db, user_id=user["_id"], companion_id=companion["_id"], query=text),
    )
    db.companions.update_one({"_id": companion["_id"]}, {"$set": {"last_user_message_at": now}})
    return Turn(user=user, companion=companion, chat=fresh_chat, user_message=user_msg, emotion=emo,
                memories=memories, messages=messages, modality=modality, prosody=prosody)


def finalize_turn(db, turn: Turn, reply: str, *, interrupted: bool = False) -> dict | None:
    reply = (reply or "").strip()
    if not reply:
        return None
    try:
        msg = add_message(db, turn.chat, "assistant", reply, modality=turn.modality, interrupted=interrupted)
    except ChatGone:
        return None
    background.submit(
        post_process, db,
        user_id=turn.user["_id"], companion_id=turn.companion["_id"], chat_id=turn.chat["_id"],
        user_message_id=turn.user_message["_id"], user_text=turn.user_message["content"], reply=reply,
        memory_ids=[m["_id"] for m in turn.memories],
    )
    return msg


def post_process(db, *, user_id: str, companion_id: str, chat_id: str, user_message_id: str,
                 user_text: str, reply: str, memory_ids: list[str]) -> None:
    user = db.users.find_one({"_id": user_id})
    companion = db.companions.find_one({"_id": companion_id, "user_id": user_id})
    if not user or not companion:
        return
    if effective(user)["memory_learning"] and extraction.worth_extracting(user_text):
        existing = list(db.memories.find({"_id": {"$in": memory_ids}, "user_id": user_id}))
        # Also show the extractor the closest memories to what was said, so corrections can target them.
        seen = {m["_id"] for m in existing}
        for m in memory_engine.retrieve(db, user_id=user_id, companion_id=companion_id, query=user_text,
                                        k=8, touch=False, min_similarity=0.0):
            if m["_id"] not in seen:
                existing.append(m)
                seen.add(m["_id"])
        history = context_builder.recent_history(db, chat_id, limit=8)
        history = [m for m in history if m["_id"] != user_message_id and m.get("content") != reply][-6:]
        try:
            ex = extraction.run(
                user_text=user_text, assistant_text=reply, history=history, existing_memories=existing,
                open_threads=companion.get("open_threads") or [], local_now=local_now(user, utcnow()),
                companion_name=companion.get("name", "Companion"),
                scheduled=[f"{e['title']} ({e['kind']}, {as_utc(e['event_at']).astimezone(local_now(user, utcnow()).tzinfo):%a %d %b %H:%M})"
                           for e in db.scheduled_events.find({"user_id": user_id, "companion_id": companion_id,
                                                              "status": {"$in": ["pending", "processing"]}}).limit(20)],
            )
            stats = extraction.apply(db, ex, user=user, companion=companion, chat_id=chat_id,
                                     user_message_id=user_message_id, existing_memories=existing)
            log.info("Extraction for chat %s: %s", chat_id, stats)
        except llm.LLMError as e:
            log.warning("Extraction skipped: %s", e)
    try:
        summarizer.summarize_chat(db, chat_id)
    except llm.LLMError as e:
        log.warning("Summarisation skipped: %s", e)


def generate_proactive(db, *, user: dict, companion: dict, task: str, query: str, kind: str,
                       chat: dict | None = None, only_if_count: int | None = None) -> dict | None:
    """Write and store a companion-initiated message. Raises llm.LLMError on failure.
    With only_if_count, returns None (stores nothing) if new messages arrived while writing."""
    chat = chat or get_or_create_chat(db, user["_id"], companion["_id"])
    now = utcnow()
    memories = memory_engine.retrieve(db, user_id=user["_id"], companion_id=companion["_id"], query=query,
                                      k=5, now=now)
    messages = context_builder.build(db, user=user, companion=companion, chat=chat, mode="proactive",
                                     memories=memories, task=task, now=now)
    text = llm.chat(messages, temperature=0.85, max_tokens=250)
    if only_if_count is not None and (db.chats.find_one({"_id": chat["_id"]}) or {}).get("message_count", 0) != only_if_count:
        return None
    return add_message(db, chat, "assistant", text, kind=kind, now=now) | {"_chat": chat}
