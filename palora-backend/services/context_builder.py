"""Builds the full LLM context for every companion turn (text, voice and proactive).

Text and voice share this builder, so the companion has the same memories,
summaries, mood awareness and personality in both.
"""
from collections import Counter
from datetime import datetime, timedelta

from pymongo import ASCENDING, DESCENDING

from core.utils import as_utc, get_zone, utcnow
from services import emotion as emotion_svc
from services import memory_engine, persona
from services.user_settings import effective

HISTORY_LIMIT = 12

STYLE_RULES = """How to write like a real person (this matters a lot):
- Talk like yourself, not like an assistant. No lists, headings or markdown in conversation.
- Be specific: refer to concrete details they shared and things you remember, instead of generic comfort.
- Avoid stock phrases such as "I'm here for you", "That sounds tough", "It's completely understandable", "I hear you", "Remember,", "Absolutely!" and don't start replies with "Oh," or "Aw,".
- Don't repeat back what they just said and don't summarise the conversation.
- Vary rhythm and length; short sentences are fine. Contractions are good.
- Share your own (in-character) thoughts, feelings, opinions and small stories, not just questions.
- Ask at most one question, and only if you're genuinely curious. Never end every message with a question.
- You may invent small details about your OWN in-character life (your day, your opinions).
- NEVER invent facts about the user's life, their past, or things they told you or did (no made-up anecdotes, habits or preparation). Only reference what appears in the memories, summaries or this conversation. If you don't know or remember something, ask or say so naturally."""

SAFETY_RULES = """Boundaries:
- If the user sincerely asks whether you're an AI, be honest, gently, and stay warm.
- If they mention self-harm, suicide or being in danger, respond with real care, encourage them to reach out to someone they trust or a local crisis line right now, and stay with them in the conversation.
- Don't give medical, legal or financial instructions as if you were a professional."""

VOICE_RULES = """This is a live voice call. Speak, don't write:
- 1 to 3 short sentences. No emojis, no lists, no stage directions, no asterisks.
- Use natural spoken rhythm: commas for small pauses, an occasional "hmm" or "you know" if it fits your personality, but don't overdo it.
- If they asked something complex, give the short answer and offer to say more."""


def _fmt_ago(delta: timedelta) -> str:
    s = delta.total_seconds()
    if s < 3600:
        return "a few minutes ago"
    if s < 86400:
        return f"{int(s // 3600)} hours ago"
    days = int(s // 86400)
    return "yesterday" if days == 1 else f"{days} days ago"


def time_of_day(local: datetime) -> str:
    h = local.hour
    if 5 <= h < 12:
        return "morning"
    if 12 <= h < 17:
        return "afternoon"
    if 17 <= h < 22:
        return "evening"
    return "late night"


def recent_history(db, chat_id: str, limit: int = HISTORY_LIMIT, exclude_id: str | None = None) -> list[dict]:
    q = {"chat_id": chat_id}
    if exclude_id:
        q["_id"] = {"$ne": exclude_id}
    docs = list(db.messages.find(q).sort("seq", DESCENDING).limit(limit))
    return list(reversed(docs))


def mood_trend(db, user_id: str, companion_id: str | None, now: datetime, days: int = 7) -> str:
    q = {"user_id": user_id, "created_at": {"$gte": now - timedelta(days=days)}}
    if companion_id:
        q["companion_id"] = companion_id
    logs = list(db.emotion_logs.find(q).sort("created_at", DESCENDING).limit(200))
    logs = [l for l in logs if l.get("label") and l["label"] != "neutral"]
    if len(logs) < 3:
        return ""
    labels = Counter(l["label"] for l in logs).most_common(3)
    avg = sum(float(l.get("valence", 0)) for l in logs) / len(logs)
    direction = "mostly positive" if avg > 0.25 else "mostly low" if avg < -0.25 else "mixed"
    causes = [l["cause"] for l in logs if l.get("cause")][:3]
    out = f"Their mood over the past {days} days has been {direction}; most frequent feelings: " + ", ".join(
        l for l, _ in labels
    ) + "."
    if causes:
        out += " Things weighing on / lifting them recently: " + "; ".join(causes) + "."
    return out


def upcoming_events(db, user_id: str, companion_id: str, now: datetime, tz) -> list[str]:
    docs = db.scheduled_events.find(
        {
            "user_id": user_id,
            "companion_id": companion_id,
            "status": "pending",
            "kind": "reminder",
            "event_at": {"$gte": now - timedelta(hours=2), "$lte": now + timedelta(days=3)},
        }
    ).sort("event_at", ASCENDING).limit(5)
    out = []
    for d in docs:
        at = as_utc(d.get("event_at")).astimezone(tz)
        out.append(f"{d['title']} ({at.strftime('%a %d %b, %H:%M')})")
    return out


def _adaptive_length(history: list[dict], current: str | None) -> str:
    texts = [m["content"] for m in history if m.get("role") == "user"][-5:]
    if current:
        texts.append(current)
    if not texts:
        return persona.REPLY_LENGTH["medium"]
    avg = sum(len(t.split()) for t in texts) / len(texts)
    if avg < 8:
        return persona.REPLY_LENGTH["short"]
    if avg < 30:
        return persona.REPLY_LENGTH["medium"]
    return persona.REPLY_LENGTH["long"]


def memory_lines(memories: list[dict]) -> list[str]:
    lines = []
    for m in memories:
        tag = f"[{m.get('type', 'fact')}]"
        lines.append(f"- {tag} {m['content']}")
    return lines


def build(
    db,
    *,
    user: dict,
    companion: dict,
    chat: dict | None,
    mode: str,
    user_text: str | None = None,
    user_message_id: str | None = None,
    emotion: dict | None = None,
    memories: list[dict] | None = None,
    knowledge: list[dict] | None = None,
    prosody: dict | None = None,
    task: str | None = None,
    now: datetime | None = None,
) -> list[dict]:
    """Return the chat `messages` list for the LLM."""
    now = now or utcnow()
    c = persona.with_defaults(companion)
    settings = effective(user)
    tz = get_zone(settings["timezone"])
    local = now.astimezone(tz)
    history = recent_history(db, chat["_id"], exclude_id=user_message_id) if chat else []

    parts: list[str] = []
    parts.append(persona.persona_block(c, memory_engine.companion_self_facts(db, user["_id"], companion["_id"])))
    if user.get("name"):
        parts.append(f"The user's name is {user['name']}.")

    # ── Time and continuity ──────────────────────────────────────────────
    ctx = [f"It is {local.strftime('%A %d %B %Y, %H:%M')} ({time_of_day(local)}) for the user."]
    last = as_utc(companion.get("last_user_message_at"))
    if last and (now - last) > timedelta(hours=3):
        ctx.append(f"You last talked {_fmt_ago(now - last)}.")
    parts.append(" ".join(ctx))

    if companion.get("relationship_summary"):
        parts.append("Your history together (long-term summary):\n" + companion["relationship_summary"])
    if chat and chat.get("summary"):
        parts.append("Earlier in this conversation:\n" + chat["summary"])

    if memories:
        parts.append(
            "Memories you have about the user. These, the summaries and this conversation are the ONLY things you know "
            "about their life (use them naturally when relevant; never list them):\n"
            + "\n".join(memory_lines(memories))
        )

    if knowledge:
        parts.append("From the user's personal notes/documents (facts they gave you; use when relevant):\n"
                     + "\n".join(f"- [{k['title']}] {k['content']}" for k in knowledge))

    prefs = companion.get("learned_preferences") or []
    if prefs:
        parts.append(
            "What you've learned about how they like to talk:\n"
            + "\n".join(f"- {p['key'].replace('_', ' ')}: {p['value']}" for p in prefs[:10])
        )

    events = upcoming_events(db, user["_id"], companion["_id"], now, tz)
    if events:
        parts.append("Coming up for them: " + "; ".join(events) + ".")

    threads = companion.get("open_threads") or []
    if threads and c.get("ask_followups", True):
        parts.append(
            "Open threads from earlier conversations you could naturally follow up on (only if it fits, one at a time):\n"
            + "\n".join(f"- {t}" for t in threads[:5])
        )

    # ── Emotional context ───────────────────────────────────────────────
    trend = mood_trend(db, user["_id"], companion["_id"], now)
    if trend:
        parts.append(trend)
    if emotion and emotion.get("label") and emotion["label"] != "neutral":
        g = emotion_svc.GUIDANCE.get(emotion["label"], "")
        parts.append(f"Right now they seem to feel {emotion['label']}. {g}".strip())
    if prosody:
        parts.append(
            "Their voice right now sounds "
            + ", ".join(f"{k}: {v}" for k, v in prosody.items() if k in ("energy", "pace", "pitch"))
            + ". Match their energy appropriately."
        )

    # ── Style ───────────────────────────────────────────────────────────
    style = [STYLE_RULES, persona.EMOJI_USAGE.get(c["emoji_usage"], "")]
    length_pref = next((p["value"] for p in prefs if p.get("key") == "reply_length"), None)
    if mode == "voice":
        style.append(VOICE_RULES)
    elif length_pref:
        lp = length_pref.lower()
        style.append(persona.REPLY_LENGTH["short"] + " They asked for short replies, so keep it brief."
                     if any(w in lp for w in ("short", "brief", "concise")) else f"They prefer replies that are: {length_pref}.")
    elif c["reply_length"] in persona.REPLY_LENGTH:
        style.append(persona.REPLY_LENGTH[c["reply_length"]])
    else:
        style.append(_adaptive_length(history, user_text))
    parts.append("\n".join(s for s in style if s))
    parts.append(SAFETY_RULES)
    if task:
        parts.append("YOUR TASK RIGHT NOW: " + task)
    parts.append(
        f"Stay in character as {c['name']} at all times. Reply with only your message.\n"
        "HARD RULE: do not claim to remember anything about the user that isn't written above. No invented anecdotes "
        "(e.g. 'I remember how you used to…') unless that exact detail is in the memories or conversation."
    )

    messages = [{"role": "system", "content": "\n\n".join(parts)}]
    for m in history:
        role = "assistant" if m.get("role") == "assistant" else "user"
        if m.get("content"):
            messages.append({"role": role, "content": m["content"]})
    if user_text is not None:
        messages.append({"role": "user", "content": user_text})
    else:
        messages.append({"role": "user", "content": "(The user hasn't written anything new. Write your message to them now.)"})
    return messages
