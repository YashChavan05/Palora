"""User preferences (notifications, proactive behaviour, privacy) with defaults."""
from datetime import datetime, time, timedelta

from core.utils import get_zone

DEFAULTS: dict = {
    "timezone": "UTC",
    "notifications": True,        # master switch for anything the companion initiates
    "reminders": True,            # reminders for events the user mentioned
    "followups": True,            # "how did it go?" after events
    "important_dates": True,      # birthdays / anniversaries
    "daily_checkin": False,
    "checkin_time": "20:00",
    "checkin_companion_id": None,
    "quiet_hours_enabled": True,
    "quiet_start": "22:30",
    "quiet_end": "08:00",
    "browser_notifications": False,
    "push_notifications": False,  # Web Push to subscribed devices, even when Palora is closed
    "voice_autoplay": False,      # speak companion replies aloud in text chat
    "call_sounds": True,
    "memory_learning": True,      # let companions learn memories/preferences from chats
    "private_previews": False,    # hide message content in notification previews
}


def effective(user: dict) -> dict:
    stored = user.get("settings") or {}
    return {k: stored.get(k, v) for k, v in DEFAULTS.items()}


def parse_hhmm(value: str, fallback: str = "00:00") -> time:
    for v in (value, fallback):
        try:
            h, m = (int(x) for x in str(v).split(":"))
            return time(h, m)
        except (ValueError, TypeError):
            continue
    return time(0, 0)


def local_now(user: dict, now_utc: datetime) -> datetime:
    return now_utc.astimezone(get_zone(effective(user)["timezone"]))


def in_quiet_hours(user: dict, now_utc: datetime) -> bool:
    s = effective(user)
    if not s["quiet_hours_enabled"]:
        return False
    t = local_now(user, now_utc).time()
    start, end = parse_hhmm(s["quiet_start"], "22:30"), parse_hhmm(s["quiet_end"], "08:00")
    if start == end:
        return False
    if start < end:
        return start <= t < end
    return t >= start or t < end  # window wraps past midnight


def quiet_hours_end(user: dict, now_utc: datetime) -> datetime:
    """UTC datetime at which the current quiet window ends."""
    s = effective(user)
    local = local_now(user, now_utc)
    end = parse_hhmm(s["quiet_end"], "08:00")
    candidate = local.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
    if candidate <= local:
        candidate += timedelta(days=1)
    return candidate.astimezone(now_utc.tzinfo)
