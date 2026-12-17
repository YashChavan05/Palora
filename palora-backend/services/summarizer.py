"""Long-term conversation summarisation.

Each chat keeps the most recent messages verbatim; older ones are folded into
`chat.summary`. Each companion keeps a `relationship_summary` spanning all chats,
so personality and shared history stay consistent across sessions.
"""
import logging

from pymongo import ASCENDING

from core.utils import utcnow
from services import llm

log = logging.getLogger("palora.summarizer")

KEEP_RECENT = 12      # messages kept verbatim (matches the context window)
FOLD_THRESHOLD = 10   # summarise once this many messages are waiting beyond the recent window

PROMPT = """You maintain memory summaries for an AI companion named {name}.

EXISTING CONVERSATION SUMMARY:
{chat_summary}

EXISTING LONG-TERM RELATIONSHIP SUMMARY:
{rel_summary}

NEW MESSAGES TO FOLD IN:
{transcript}

Return JSON: {{"chat_summary": "...", "relationship_summary": "..."}}
- chat_summary: a concise running summary of this conversation (max 180 words): what was discussed, how the user felt, anything left open.
- relationship_summary: the long-term story of the relationship across all conversations (max 220 words): major life events, ongoing situations, how the user has been doing, the tone of your bond, recurring jokes. Keep important older details; drop trivia.
Write in third person about "the user" and "{name}". JSON only."""


def needs_summary(chat: dict) -> bool:
    total = int(chat.get("message_count", 0))
    done = int(chat.get("summarized_count", 0))
    return total - done > KEEP_RECENT + FOLD_THRESHOLD


def summarize_chat(db, chat_id: str) -> bool:
    chat = db.chats.find_one({"_id": chat_id})
    if not chat or not needs_summary(chat):
        return False
    companion = db.companions.find_one({"_id": chat["companion_id"]})
    if not companion:
        return False
    done = int(chat.get("summarized_count", 0))
    upto = int(chat.get("message_count", 0)) - KEEP_RECENT
    msgs = list(
        db.messages.find({"chat_id": chat_id, "seq": {"$gt": done, "$lte": upto}}).sort("seq", ASCENDING)
    )
    if not msgs:
        return False
    name = companion.get("name", "the companion")
    transcript = "\n".join(f"{'User' if m['role'] == 'user' else name}: {m['content']}" for m in msgs)
    data = llm.chat_json(
        [{"role": "user", "content": PROMPT.format(
            name=name,
            chat_summary=chat.get("summary") or "(none yet)",
            rel_summary=companion.get("relationship_summary") or "(none yet)",
            transcript=transcript[-12000:],
        )}],
        max_tokens=900,
    )
    chat_summary = str(data.get("chat_summary") or "").strip()
    rel_summary = str(data.get("relationship_summary") or "").strip()
    if not chat_summary:
        return False
    # Only advance if nobody else summarised meanwhile (idempotent under races).
    res = db.chats.update_one(
        {"_id": chat_id, "summarized_count": chat.get("summarized_count", 0)},
        {"$set": {"summary": chat_summary[:2000], "summarized_count": msgs[-1]["seq"], "summary_updated_at": utcnow()}},
    )
    if res.modified_count and rel_summary:
        db.companions.update_one({"_id": companion["_id"]}, {"$set": {"relationship_summary": rel_summary[:2400]}})
    return bool(res.modified_count)
