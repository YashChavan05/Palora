import uuid
from datetime import datetime, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid.uuid4())


def as_utc(dt: datetime | None) -> datetime | None:
    """Normalise datetimes read from Mongo (naive values are stored as UTC)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def is_valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


def public(doc: dict | None, exclude: Iterable[str] = ()) -> dict | None:
    """Convert a Mongo document to an API dict: `_id` -> `id`, drop internal fields."""
    if doc is None:
        return None
    hidden = {"_id", "password", "embedding", "embedding_model", *exclude}
    out: dict[str, Any] = {"id": str(doc["_id"])} if "_id" in doc else {}
    for k, v in doc.items():
        if k in hidden:
            continue
        out[k] = as_utc(v) if isinstance(v, datetime) else v
    return out


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def truncate(text: str, n: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"
