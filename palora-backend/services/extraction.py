"""Post-turn understanding: one structured LLM call per user turn that returns
memory operations, events to remind/follow up on, important dates, a refined
emotion, learned communication preferences, open threads and companion self-facts.
Runs in the background after the reply has been delivered.
"""
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field, ValidationError, field_validator

from core.utils import as_utc, get_zone, new_id, utcnow
from services import emotion as emotion_svc
from services import llm, memory_engine
from services.user_settings import effective

log = logging.getLogger("palora.extraction")


# ── Output schema (tolerant: bad items are dropped, not fatal) ───────────────
class MemoryOp(BaseModel):
    op: str = "add"
    id: str | None = None
    content: str | None = None
    type: str = "fact"
    importance: int = 5
    entities: list[str] = Field(default_factory=list)
    expires_in_days: float | None = None
    emotion: str | None = None


class EventItem(BaseModel):
    title: str
    datetime: str
    remind: bool = True
    follow_up: bool = True
    follow_up_question: str | None = None


class DateItem(BaseModel):
    label: str
    kind: str = "other"
    month: int
    day: int
    year: int | None = None

    @field_validator("month")
    @classmethod
    def _m(cls, v):
        if not 1 <= v <= 12:
            raise ValueError("bad month")
        return v

    @field_validator("day")
    @classmethod
    def _d(cls, v):
        if not 1 <= v <= 31:
            raise ValueError("bad day")
        return v


class EmotionItem(BaseModel):
    label: str = "neutral"
    intensity: float = 0.0
    cause: str | None = None


class Preference(BaseModel):
    key: str
    value: str


class Extraction(BaseModel):
    memories: list[MemoryOp] = Field(default_factory=list)
    events: list[EventItem] = Field(default_factory=list)
    important_dates: list[DateItem] = Field(default_factory=list)
    emotion: EmotionItem | None = None
    preferences: list[Preference] = Field(default_factory=list)
    open_threads: list[str] | None = None
    companion_self_facts: list[str] = Field(default_factory=list)


def _items(raw: Any, model) -> list:
    out = []
    for item in raw if isinstance(raw, list) else []:
        try:
            out.append(model.model_validate(item))
        except ValidationError:
            continue
    return out


def parse(data: dict) -> Extraction:
    emo = None
    if isinstance(data.get("emotion"), dict):
        try:
            emo = EmotionItem.model_validate(data["emotion"])
        except ValidationError:
            emo = None
    threads = data.get("open_threads")
    return Extraction(
        memories=_items(data.get("memories"), MemoryOp),
        events=_items(data.get("events"), EventItem),
        important_dates=_items(data.get("important_dates"), DateItem),
        emotion=emo,
        preferences=_items(data.get("preferences"), Preference),
        open_threads=[str(t)[:200] for t in threads if isinstance(t, str) and t.strip()][:5]
        if isinstance(threads, list)
        else None,
        companion_self_facts=[
            str(f)[:300] for f in data.get("companion_self_facts") or [] if isinstance(f, str) and f.strip()
        ][:3],
    )


SYSTEM_PROMPT = """You analyse one exchange between a user and their AI companion and return JSON that helps the companion remember and care for the user.

Return a JSON object with exactly these keys:
{
 "memories": [ {"op": "add", "content": "...", "type": "<type>", "importance": 1-10, "entities": ["..."], "expires_in_days": null or number, "emotion": null or "<emotion>"},
               {"op": "update", "id": "<existing id>", "content": "corrected full memory"},
               {"op": "delete", "id": "<existing id>"} ],
 "events": [ {"title": "short description", "datetime": "YYYY-MM-DDTHH:MM in the user's local time", "remind": true/false, "follow_up": true/false, "follow_up_question": "..."} ],
 "important_dates": [ {"label": "e.g. User's birthday / Mom's birthday / Wedding anniversary", "kind": "birthday|anniversary|other", "month": 1-12, "day": 1-31, "year": null or number} ],
 "emotion": {"label": "<emotion>", "intensity": 0-1, "cause": null or "short cause"},
 "preferences": [ {"key": "reply_length|emoji|tone|humor|topics_like|topics_avoid|name_to_call_them|other", "value": "..."} ],
 "open_threads": ["full updated list of unresolved situations worth following up on later, max 5"],
 "companion_self_facts": ["new facts the COMPANION stated about itself, to stay consistent"]
}

Rules:
- Memories are durable facts about the USER (and the people/pets/places in their life), written in third person starting with "User" or the person's name, e.g. "User's sister Priya lives in Pune". One fact per memory. Never store greetings, small talk, or things the companion said. Don't assume the user's gender: write "User" or "they", never "he/she/his/her" for the user.
- type is one of: fact, preference, person, event, experience, emotional, goal, date, routine, other.
- importance: 9-10 life-defining (loss, illness, family, core identity), 6-8 meaningful (job, relationships, goals), 3-5 everyday preferences, 1-2 trivia.
- Temporary states ("I'm sick today", "I'm at the airport") get expires_in_days (1-14). Permanent facts use null.
- If the user corrects or updates something in EXISTING MEMORIES, use "update" with that id (or "delete" if it is no longer true). Don't add a duplicate of an existing memory.
- entities: lowercase names of people, pets, places, organisations, events involved.
- events: only concrete future plans with a time you can resolve (use the current date/time given; "this Friday" means the coming Friday). Never repeat an event listed in ALREADY SCHEDULED.
- If the user asks to be reminded to prepare for an important date (e.g. plan a birthday), also add an event a few days before that date at 10:00 with remind true. "remind": true when the user would benefit from a reminder before it (exams, appointments, interviews, flights) or asked for one. "follow_up": true when it's worth asking how it went afterwards. If no time of day is given, use 09:00 for reminders.
- important_dates: recurring yearly dates (birthdays, anniversaries, death anniversaries).
- emotion: the user's emotion in this message, one of: EMOTIONS. Use "neutral" when there's no clear emotion.
- preferences: only explicit or clearly implied preferences about how the companion should talk to them.
- open_threads: keep threads from CURRENT OPEN THREADS that are still unresolved, drop resolved ones, add new ones. Return null if nothing changed.
- Return empty lists when there is nothing. Output JSON only."""


def _existing_block(memories: list[dict]) -> str:
    if not memories:
        return "(none)"
    return "\n".join(f'- id={m["_id"]}: {m["content"]}' for m in memories[:15])


def run(
    *,
    user_text: str,
    assistant_text: str,
    history: list[dict],
    existing_memories: list[dict],
    open_threads: list[str],
    local_now: datetime,
    companion_name: str,
    scheduled: list[str] | None = None,
) -> Extraction:
    scheduled = scheduled or []
    convo = "\n".join(f"{'User' if m.get('role') == 'user' else companion_name}: {m['content']}" for m in history[-6:])
    user_prompt = (
        f"Current date/time for the user: {local_now.strftime('%A %Y-%m-%d %H:%M')} ({local_now.tzname()})\n\n"
        f"EXISTING MEMORIES:\n{_existing_block(existing_memories)}\n\n"
        f"CURRENT OPEN THREADS:\n" + ("\n".join(f"- {t}" for t in open_threads) or "(none)") + "\n\n"
        f"ALREADY SCHEDULED:\n" + ("\n".join(f"- {e}" for e in scheduled) or "(none)") + "\n\n"
        f"RECENT CONVERSATION:\n{convo or '(start of conversation)'}\n\n"
        f"LATEST EXCHANGE:\nUser: {user_text}\n{companion_name}: {assistant_text}"
    )
    data = llm.chat_json(
        [
            {"role": "system", "content": SYSTEM_PROMPT.replace("EMOTIONS", ", ".join(emotion_svc.EMOTIONS))},
            {"role": "user", "content": user_prompt},
        ]
    )
    return parse(data)


def worth_extracting(text: str) -> bool:
    words = re.findall(r"\w+", text or "")
    return len(words) >= 3 or bool(re.search(r"\d", text or ""))


# ── Applying results ─────────────────────────────────────────────────────────
def _parse_local(dt_str: str, tz) -> datetime | None:
    try:
        dt = datetime.fromisoformat(dt_str.strip().replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return as_utc(dt)


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", t.lower()).strip()


def apply(
    db,
    ex: Extraction,
    *,
    user: dict,
    companion: dict,
    chat_id: str | None,
    user_message_id: str | None,
    existing_memories: list[dict],
    now: datetime | None = None,
) -> dict:
    """Persist an Extraction. Returns counts for logging/tests."""
    now = now or utcnow()
    uid, cid = user["_id"], companion["_id"]
    tz = get_zone(effective(user)["timezone"])
    stats = {"memories_added": 0, "memories_merged": 0, "memories_updated": 0, "memories_deleted": 0,
             "events": 0, "dates": 0, "preferences": 0}
    known = {m["_id"]: m for m in existing_memories}

    for op in ex.memories:
        try:
            if op.op == "add" and op.content:
                _, result = memory_engine.create_memory(
                    db, user_id=uid, companion_id=cid, content=op.content, type=op.type,
                    importance=op.importance, entities=op.entities,
                    emotion=emotion_svc.normalise_label(op.emotion) if op.emotion else None,
                    expires_at=memory_engine.expiry_from_days(op.expires_in_days, now),
                    source="extracted", now=now,
                )
                stats["memories_added" if result == "created" else "memories_merged"] += 1
            elif op.op == "update" and op.id in known and op.content:
                mem = known[op.id]
                if not mem.get("pinned"):
                    memory_engine.update_memory(
                        db, mem, {"content": op.content, "entities": op.entities or mem.get("entities") or []}, now)
                    stats["memories_updated"] += 1
            elif op.op == "delete" and op.id in known:
                mem = known[op.id]
                if not mem.get("pinned") and mem.get("source") != "user":
                    db.memories.delete_one({"_id": mem["_id"], "user_id": uid})
                    stats["memories_deleted"] += 1
        except ValueError:
            continue

    for f in ex.companion_self_facts:
        try:
            memory_engine.create_memory(db, user_id=uid, companion_id=cid, content=f, type="companion_self",
                                        importance=4, source="extracted", now=now)
        except ValueError:
            pass

    for ev in ex.events:
        event_at = _parse_local(ev.datetime, tz)
        if not event_at or event_at < now - timedelta(minutes=5) or event_at > now + timedelta(days=366):
            continue
        title = ev.title.strip()[:160]
        if not title:
            continue
        window = {"$gte": event_at - timedelta(days=7), "$lte": event_at + timedelta(days=7)}
        siblings = list(db.scheduled_events.find({"user_id": uid, "companion_id": cid, "event_at": window,
                                                  "status": {"$in": ["pending", "processing"]}}))
        nt = _norm_title(title)
        if any(_norm_title(s["title"]) == nt or nt in _norm_title(s["title"]) or _norm_title(s["title"]) in nt
               for s in siblings):
            continue
        base = {"user_id": uid, "companion_id": cid, "chat_id": chat_id, "title": title, "event_at": event_at,
                "status": "pending", "attempts": 0, "created_at": now, "source_message_id": user_message_id}
        if ev.remind:
            # Remind an hour ahead for things far enough away, otherwise at the time itself.
            fire = event_at - timedelta(hours=1) if event_at - now > timedelta(hours=2) else event_at
            db.scheduled_events.insert_one({**base, "_id": new_id(), "kind": "reminder", "fire_at": max(fire, now)})
            stats["events"] += 1
        if ev.follow_up:
            db.scheduled_events.insert_one({**base, "_id": new_id(), "kind": "followup",
                                            "fire_at": event_at + timedelta(hours=3),
                                            "followup_question": (ev.follow_up_question or "")[:300]})
            stats["events"] += 1

    for d in ex.important_dates:
        label = d.label.strip()[:120]
        if not label:
            continue
        key = _norm_title(label)
        db.important_dates.update_one(
            {"user_id": uid, "companion_id": cid, "key": key},
            {"$set": {"label": label, "kind": d.kind if d.kind in ("birthday", "anniversary") else "other",
                      "month": d.month, "day": d.day, "year": d.year, "updated_at": now},
             "$setOnInsert": {"_id": new_id(), "created_at": now, "last_fired_year": None}},
            upsert=True,
        )
        stats["dates"] += 1

    if ex.emotion and user_message_id:
        label = emotion_svc.normalise_label(ex.emotion.label)
        db.emotion_logs.update_one(
            {"message_id": user_message_id},
            {"$set": {"label": label, "valence": emotion_svc.VALENCE[label],
                      "intensity": max(0.0, min(1.0, float(ex.emotion.intensity))),
                      "cause": (ex.emotion.cause or None) and ex.emotion.cause[:160], "source": "llm"}},
        )
        db.messages.update_one({"_id": user_message_id}, {"$set": {"emotion": label}})

    set_fields: dict = {}
    if ex.preferences:
        prefs = {p["key"]: p for p in companion.get("learned_preferences") or []}
        for p in ex.preferences:
            k = re.sub(r"[^a-z_]", "", p.key.lower())[:30] or "other"
            v = p.value.strip()[:160]
            if not v:
                continue
            if k in ("topics_like", "topics_avoid") and k in prefs:
                vals = [x.strip() for x in prefs[k]["value"].split(";") if x.strip()]
                if v.lower() not in (x.lower() for x in vals):
                    vals = (vals + [v])[-8:]
                v = "; ".join(vals)
            prefs[k] = {"key": k, "value": v, "updated_at": now}
            stats["preferences"] += 1
        set_fields["learned_preferences"] = list(prefs.values())[-12:]
    if ex.open_threads is not None:
        set_fields["open_threads"] = ex.open_threads
    if set_fields:
        db.companions.update_one({"_id": cid, "user_id": uid}, {"$set": set_fields})
    return stats
