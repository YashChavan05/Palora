"""Proactive companion: reminders, follow-ups, important dates and daily check-ins.

`tick()` is idempotent and safe to run concurrently (in-process worker thread and/or
an external cron hitting POST /internal/tick): every unit of work is claimed with an
atomic find_one_and_update before it is processed.
"""
import logging
import threading
from datetime import timedelta

from pymongo import DESCENDING, ReturnDocument

from core.utils import as_utc, new_id, utcnow
from services import conversation, llm, push
from services.user_settings import effective, in_quiet_hours, local_now, parse_hhmm, quiet_hours_end

log = logging.getLogger("palora.proactive")
MAX_ATTEMPTS = 3
STALE_LOCK = timedelta(minutes=10)


def notify(db, *, user: dict, companion: dict, msg: dict, kind: str, title: str) -> None:
    private = effective(user)["private_previews"]
    body = "New message" if private else msg["content"][:200]
    if effective(user)["push_notifications"]:
        push.send(db, user["_id"], {"title": title, "body": body, "url": f"/chat?id={msg['chat_id']}"})
    db.notifications.insert_one({
        "_id": new_id(), "user_id": user["_id"], "companion_id": companion["_id"], "chat_id": msg["chat_id"],
        "message_id": msg["_id"], "kind": kind, "title": title,
        "body": "New message" if private else msg["content"][:200], "read": False, "created_at": utcnow(),
    })


def _allowed(user: dict, companion: dict, pref: str) -> bool:
    s = effective(user)
    return bool(s["notifications"] and s.get(pref, True) and companion.get("proactive_enabled", True))


def _claim_event(db, now):
    return db.scheduled_events.find_one_and_update(
        {"$or": [{"status": "pending", "fire_at": {"$lte": now}},
                 {"status": "processing", "locked_at": {"$lte": now - STALE_LOCK}}]},
        {"$set": {"status": "processing", "locked_at": now}, "$inc": {"attempts": 1}},
        sort=[("fire_at", 1)], return_document=ReturnDocument.AFTER,
    )


def _event_task(ev, local) -> str:
    when = as_utc(ev["event_at"]).astimezone(local.tzinfo).strftime("%A at %H:%M")
    if ev["kind"] == "reminder":
        return (f"Send a short, warm reminder about something they told you: \"{ev['title']}\" ({when}). "
                "Sound like yourself, maybe wish them luck or check they're ready. 1-2 sentences.")
    q = ev.get("followup_question") or f"how \"{ev['title']}\" went"
    return (f"Earlier they told you about \"{ev['title']}\" ({when}), which has now happened. "
            f"Check in on how it went ({q}). Be genuinely curious and caring. 1-2 sentences.")


def process_events(db, now) -> int:
    done = 0
    while (ev := _claim_event(db, now)) is not None:
        user = db.users.find_one({"_id": ev["user_id"]})
        comp = db.companions.find_one({"_id": ev["companion_id"], "user_id": ev["user_id"]})
        status, update = "done", {}
        late = now - as_utc(ev["fire_at"])
        if not user or not comp:
            status = "cancelled"
        elif not _allowed(user, comp, "reminders" if ev["kind"] == "reminder" else "followups"):
            status = "skipped"
        elif late > (timedelta(hours=6) if ev["kind"] == "reminder" else timedelta(days=3)):
            status = "expired"  # the server slept through it; a very late reminder is worse than none
        elif in_quiet_hours(user, now):
            status, update = "pending", {"fire_at": quiet_hours_end(user, now)}
            db.scheduled_events.update_one({"_id": ev["_id"]}, {"$inc": {"attempts": -1}})
        else:
            try:
                chat = db.chats.find_one({"_id": ev.get("chat_id"), "user_id": user["_id"]}) if ev.get("chat_id") else None
                msg = conversation.generate_proactive(db, user=user, companion=comp, task=_event_task(ev, local_now(user, now)),
                                                      query=ev["title"], kind=ev["kind"], chat=chat)
                notify(db, user=user, companion=comp, msg=msg, kind=ev["kind"],
                       title=f"{comp['name']} " + ("reminded you" if ev["kind"] == "reminder" else "is checking in"))
                done += 1
            except (llm.LLMError, conversation.ChatGone) as e:
                failed = ev["attempts"] >= MAX_ATTEMPTS
                status = "failed" if failed else "pending"
                update = {"last_error": str(e)[:300]} | ({} if failed else {"fire_at": now + timedelta(minutes=5 * ev["attempts"])})
        db.scheduled_events.update_one({"_id": ev["_id"]}, {"$set": {"status": status, "locked_at": None, **update}})
    return done


def process_dates(db, now) -> int:
    done = 0
    days = {(now + timedelta(days=d)).timetuple()[1:3] for d in (-1, 0, 1)}
    for d in list(db.important_dates.find({"$or": [{"month": m, "day": dd} for m, dd in days]})):
        user = db.users.find_one({"_id": d["user_id"]})
        comp = db.companions.find_one({"_id": d["companion_id"], "user_id": d["user_id"]})
        if not user or not comp or not _allowed(user, comp, "important_dates"):
            continue
        local = local_now(user, now)
        if (local.month, local.day) != (d["month"], d["day"]) or local.hour < 9 or in_quiet_hours(user, now):
            continue
        claimed = db.important_dates.find_one_and_update(
            {"_id": d["_id"], "last_fired_year": {"$ne": local.year}}, {"$set": {"last_fired_year": local.year}})
        if not claimed:
            continue
        years = f" ({local.year - d['year']} years)" if d.get("year") and 0 < local.year - d["year"] < 150 else ""
        task = (f"Today is a special date: {d['label']}{years}. Reach out first in a way that fits it "
                "(celebrate a birthday or anniversary; be gentle and present if it's a sad anniversary). 1-3 sentences.")
        try:
            msg = conversation.generate_proactive(db, user=user, companion=comp, task=task, query=d["label"], kind="date")
            notify(db, user=user, companion=comp, msg=msg, kind="date", title=f"{comp['name']}: {d['label']}")
            done += 1
        except (llm.LLMError, conversation.ChatGone) as e:
            log.warning("Date message failed, will retry: %s", e)
            db.important_dates.update_one({"_id": d["_id"]}, {"$set": {"last_fired_year": None}})
    return done


def process_checkins(db, now) -> int:
    done = 0
    for user in list(db.users.find({"settings.daily_checkin": True})):
        s = effective(user)
        local = local_now(user, now)
        today = local.date().isoformat()
        if not s["notifications"] or user.get("last_checkin_date") == today or in_quiet_hours(user, now):
            continue
        if local.time() < parse_hhmm(s["checkin_time"], "20:00"):
            continue
        start_of_day = local.replace(hour=0, minute=0, second=0, microsecond=0)
        if db.messages.find_one({"user_id": user["_id"], "role": "user", "created_at": {"$gte": start_of_day}}):
            continue  # they already talked today
        comp = None
        if s["checkin_companion_id"]:
            comp = db.companions.find_one({"_id": s["checkin_companion_id"], "user_id": user["_id"]})
        comp = comp or db.companions.find_one({"user_id": user["_id"], "proactive_enabled": {"$ne": False}},
                                              sort=[("last_user_message_at", DESCENDING)])
        if not comp or not db.users.find_one_and_update(
                {"_id": user["_id"], "last_checkin_date": {"$ne": today}}, {"$set": {"last_checkin_date": today}}):
            continue
        last = as_utc(comp.get("last_user_message_at"))
        gap = f"You haven't talked in {(now - last).days} days. " if last and (now - last).days >= 2 else ""
        task = (f"{gap}It's your daily check-in. Reach out first like you naturally would at this time of day: "
                "ask about their day, or pick up something from your recent conversations or an open thread. 1-2 sentences.")
        try:
            msg = conversation.generate_proactive(db, user=user, companion=comp, task=task, query="how is the user doing lately", kind="checkin")
            notify(db, user=user, companion=comp, msg=msg, kind="checkin", title=f"{comp['name']} checked in")
            done += 1
        except (llm.LLMError, conversation.ChatGone) as e:
            log.warning("Check-in failed, will retry: %s", e)
            db.users.update_one({"_id": user["_id"]}, {"$set": {"last_checkin_date": None}})
    return done


_tick_lock = threading.Lock()


def tick(db, now=None) -> dict:
    now = now or utcnow()
    with _tick_lock:
        return {"events": process_events(db, now), "dates": process_dates(db, now), "checkins": process_checkins(db, now)}


def run_worker(db_getter, interval: int, stop: threading.Event) -> None:
    while not stop.wait(interval):
        try:
            res = tick(db_getter())
            if any(res.values()):
                log.info("Proactive tick: %s", res)
        except Exception:
            log.exception("Proactive tick failed")
