"""MongoDB access.

The client is created lazily so tests can install an in-memory database with
`set_db()` before anything touches the network. There is intentionally no silent
fallback to another database: if MONGO_URI is unreachable, requests fail loudly
and /health reports it.
"""
import logging
import threading

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import PyMongoError

from core.config import get_settings

log = logging.getLogger("palora.db")

_db = None
_lock = threading.Lock()


def get_db():
    global _db
    if _db is None:
        with _lock:
            if _db is None:
                s = get_settings()
                client = MongoClient(s.mongo_uri, tz_aware=True, serverSelectionTimeoutMS=10000)
                _db = client[s.mongo_db]
    return _db


def set_db(db) -> None:
    """Replace the database handle (used by tests)."""
    global _db
    _db = db


def _safe_index(collection, keys, **kwargs) -> None:
    try:
        collection.create_index(keys, **kwargs)
    except PyMongoError as e:  # e.g. duplicate data preventing a unique index
        log.warning("Could not create index %s on %s: %s", keys, collection.name, e)


def ensure_indexes(db=None) -> None:
    db = db if db is not None else get_db()
    _safe_index(db.users, [("email", ASCENDING)], unique=True, name="email_unique")
    _safe_index(db.companions, [("user_id", ASCENDING), ("created_at", DESCENDING)])
    _safe_index(db.chats, [("user_id", ASCENDING), ("updated_at", DESCENDING)])
    _safe_index(db.knowledge, [("user_id", ASCENDING), ("companion_id", ASCENDING), ("doc_id", ASCENDING)])
    _safe_index(db.push_subscriptions, [("user_id", ASCENDING)])
    _safe_index(db.push_subscriptions, [("endpoint", ASCENDING)], unique=True)
    _safe_index(db.chats, [("companion_id", ASCENDING), ("updated_at", DESCENDING)])
    _safe_index(db.messages, [("chat_id", ASCENDING), ("seq", ASCENDING)], unique=True, name="chat_seq_unique")
    _safe_index(db.messages, [("user_id", ASCENDING), ("created_at", DESCENDING)])
    _safe_index(db.messages, [("companion_id", ASCENDING), ("created_at", DESCENDING)])
    _safe_index(db.memories, [("user_id", ASCENDING), ("companion_id", ASCENDING), ("created_at", DESCENDING)])
    # TTL: temporary memories disappear on their own once expired (docs without the field are kept).
    _safe_index(db.memories, [("expires_at", ASCENDING)], expireAfterSeconds=0, name="memory_expiry_ttl")
    _safe_index(db.scheduled_events, [("status", ASCENDING), ("fire_at", ASCENDING)])
    _safe_index(db.scheduled_events, [("user_id", ASCENDING), ("companion_id", ASCENDING)])
    _safe_index(db.important_dates, [("month", ASCENDING), ("day", ASCENDING)])
    _safe_index(db.important_dates, [("user_id", ASCENDING), ("companion_id", ASCENDING)])
    _safe_index(db.emotion_logs, [("user_id", ASCENDING), ("created_at", DESCENDING)])
    _safe_index(db.emotion_logs, [("message_id", ASCENDING)])
    _safe_index(db.notifications, [("user_id", ASCENDING), ("read", ASCENDING), ("created_at", DESCENDING)])
    _safe_index(db.anon_sessions, [("updated_at", ASCENDING)], expireAfterSeconds=60 * 60 * 24, name="anon_ttl")
