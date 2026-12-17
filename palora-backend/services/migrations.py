"""Idempotent data migrations from the v1 schema. Each runs once (tracked in `migrations`)."""
import json
import logging
import re

from bson import ObjectId

from core.utils import as_utc, new_id, utcnow

log = logging.getLogger("palora.migrations")


def m001_lowercase_emails(db):
    for u in db.users.find({}, {"email": 1}):
        low = (u.get("email") or "").strip().lower()
        if low != u.get("email") and not db.users.find_one({"email": low}):
            db.users.update_one({"_id": u["_id"]}, {"$set": {"email": low}})


def m002_messages_collection(db):
    for chat in db.chats.find({"messages": {"$exists": True}}):
        msgs = chat.get("messages") or []
        for i, m in enumerate(msgs, 1):
            db.messages.update_one({"chat_id": chat["_id"], "seq": i}, {"$setOnInsert": {
                "_id": new_id(), "user_id": chat["user_id"], "companion_id": chat["companion_id"],
                "role": "assistant" if m.get("role") == "assistant" else "user", "content": m.get("content", ""),
                "modality": "text", "kind": "message", "emotion": None, "interrupted": False,
                "created_at": m.get("timestamp") or chat.get("updated_at") or utcnow()}}, upsert=True)
        last = msgs[-1] if msgs else {}
        db.chats.update_one({"_id": chat["_id"]}, {"$unset": {"messages": ""}, "$set": {
            "message_count": len(msgs), "summarized_count": 0, "summary": None, "title": None,
            "last_message_preview": (last.get("content") or "")[:140] or None, "last_message_role": last.get("role"),
            "last_message_at": last.get("timestamp")}})


def _memory_defaults(content: str, source: str) -> dict:
    return {"content": content[:500], "type": "fact", "importance": 6 if source == "seed" else 5, "pinned": False,
            "entities": [], "emotion": None, "source": source, "expires_at": None, "updated_at": utcnow(),
            "last_accessed_at": None, "access_count": 0, "mention_count": 1}


def m003_memories(db):
    for m in list(db.memories.find({})):
        content = m.get("content") or ""
        try:  # v1 Memories page stored JSON {title, desc, event, tag}
            d = json.loads(content)
            if isinstance(d, dict) and d.get("title"):
                content = " — ".join(x for x in [d.get("title"), d.get("desc")] if x) + (f" ({d['event']})" if d.get("event") else "")
        except (ValueError, TypeError):
            pass
        if "type" in m and isinstance(m["_id"], str):
            continue
        doc = {**m, **_memory_defaults(content, "user"), "created_at": m.get("created_at") or utcnow()}
        if isinstance(m["_id"], ObjectId):
            doc["_id"] = new_id()
            db.memories.insert_one(doc)
            db.memories.delete_one({"_id": m["_id"]})
        else:
            db.memories.replace_one({"_id": m["_id"]}, doc)
    for c in db.companions.find({"memories": {"$exists": True}}):
        for text in c.get("memories") or []:
            if isinstance(text, str) and text.strip():
                db.memories.insert_one({"_id": new_id(), "user_id": c["user_id"], "companion_id": c["_id"],
                                        "created_at": c.get("created_at") or utcnow(), **_memory_defaults(text.strip(), "seed")})
        db.companions.update_one({"_id": c["_id"]}, {"$unset": {"memories": ""}})


def m004_companion_fields(db):
    for c in db.companions.find({"relationship": {"$exists": False}}):
        desc = c.get("description") or ""
        grab = lambda k: (re.search(rf"{k}:\s*([^.]*)\.?", desc) or [None, ""])[1].strip()
        age = grab("Age")
        db.companions.update_one({"_id": c["_id"]}, {"$set": {
            "relationship": (grab("Relationship") or "friend").lower(),
            "age": int(age) if age.isdigit() else None,
            "speech_style": grab("Style") or "casual",
            "description": "" if desc.startswith("Relationship:") else desc,
            "traits": [t.strip() for t in (c.get("personality") or "").split(",") if t.strip()],
            "voice_cloned": bool(c.get("voice_id")), "updated_at": utcnow()}})


def m005_settings(db):
    # Only v1 settings that mean the same thing in v2 carry over. (v1 "privateMode" = analytics opt-out,
    # "dataCollection" = "help improve Palora", "voiceMessages" was never shown; none map to a v2 feature.)
    mapping = {"callSounds": "call_sounds", "notifications": "notifications"}
    legacy = {"callSounds", "notifications", "emailNotifs", "voiceMessages", "privateMode", "dataCollection"}
    for u in db.users.find({"settings": {"$exists": True}}):
        s = u.get("settings") or {}
        new = {mapping[k] if k in mapping else k: v for k, v in s.items() if k in mapping or k not in legacy}
        db.users.update_one({"_id": u["_id"]}, {"$set": {"settings": new}})


def m006_v1_events(db):
    """v1 `events` (untriggered, still in the future) -> v2 scheduled reminders."""
    now = utcnow()
    for e in db.events.find({"triggered": False}):
        at = as_utc(e.get("event_time"))
        if not at or at <= now or not db.companions.find_one({"_id": e.get("companion_id")}):
            continue
        db.scheduled_events.update_one({"legacy_id": str(e["_id"])}, {"$setOnInsert": {
            "_id": new_id(), "legacy_id": str(e["_id"]), "user_id": e["user_id"], "companion_id": e["companion_id"],
            "chat_id": None, "title": (e.get("message") or e.get("event_type") or "Reminder")[:120], "event_at": at,
            "fire_at": at, "kind": "reminder", "status": "pending", "attempts": 0, "created_at": now,
            "source_message_id": None}}, upsert=True)
        db.events.update_one({"_id": e["_id"]}, {"$set": {"triggered": True, "migrated": True}})


MIGRATIONS = [m001_lowercase_emails, m002_messages_collection, m003_memories, m004_companion_fields, m005_settings,
              m006_v1_events]


def run_all(db) -> None:
    for m in MIGRATIONS:
        if db.migrations.find_one({"_id": m.__name__}):
            continue
        log.info("Running migration %s", m.__name__)
        m(db)
        db.migrations.insert_one({"_id": m.__name__, "applied_at": utcnow()})
