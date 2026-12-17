"""Semantic memory engine.

A memory belongs to one (user, companion) pair:

    _id, user_id, companion_id, content, type, importance (1-10), pinned,
    entities [lowercase names], emotion, source (user|extracted|seed),
    embedding, embedding_model, expires_at, created_at, updated_at,
    last_accessed_at, access_count, mention_count

Retrieval ranks by semantic similarity, importance, recency and pins; results are
expanded with closely related memories (shared people/places/events).
"""
import logging
import re
from datetime import datetime, timedelta

from pymongo import DESCENDING

from core.utils import as_utc, clamp, new_id, utcnow
from services import embeddings

log = logging.getLogger("palora.memory")

MEMORY_TYPES = [
    "fact", "preference", "person", "event", "experience", "emotional",
    "goal", "date", "routine", "companion_self", "other",
]
MAX_CONTENT = 500
_CANDIDATE_LIMIT = 1500


def normalise_entities(entities) -> list[str]:
    out: list[str] = []
    for e in entities or []:
        if not isinstance(e, str):
            continue
        e = re.sub(r"\s+", " ", e.strip().lower())[:60]
        if e and e not in out:
            out.append(e)
    return out[:10]


def active_filter(now: datetime | None = None) -> dict:
    now = now or utcnow()
    return {"$or": [{"expires_at": None}, {"expires_at": {"$gt": now}}]}


def _scope(user_id: str, companion_id: str | None) -> dict:
    q = {"user_id": user_id}
    if companion_id:
        q["companion_id"] = companion_id
    return q


def _ensure_embeddings(db, docs: list[dict]) -> None:
    """Embed docs that have no vector or one from a different model (in place)."""
    mid = embeddings.model_id()
    stale = [d for d in docs if d.get("embedding_model") != mid or not d.get("embedding")]
    if not stale:
        return
    vecs = embeddings.embed_passages([d["content"] for d in stale])
    for d, v in zip(stale, vecs):
        d["embedding"], d["embedding_model"] = v, mid
        db.memories.update_one({"_id": d["_id"]}, {"$set": {"embedding": v, "embedding_model": mid}})


def _candidates(db, user_id: str, companion_id: str | None, now=None, extra: dict | None = None) -> list[dict]:
    q = {**_scope(user_id, companion_id), **active_filter(now), **(extra or {})}
    docs = list(db.memories.find(q).sort("created_at", DESCENDING).limit(_CANDIDATE_LIMIT))
    _ensure_embeddings(db, docs)
    return docs


def create_memory(
    db,
    *,
    user_id: str,
    companion_id: str,
    content: str,
    type: str = "fact",
    importance: int = 5,
    entities=None,
    emotion: str | None = None,
    expires_at: datetime | None = None,
    source: str = "user",
    pinned: bool = False,
    now: datetime | None = None,
) -> tuple[dict, str]:
    """Insert a memory, or merge it into a near-duplicate. Returns (doc, "created"|"merged")."""
    now = now or utcnow()
    content = re.sub(r"\s+", " ", (content or "").strip())[:MAX_CONTENT]
    if not content:
        raise ValueError("Memory content is empty")
    importance = int(clamp(int(importance or 5), 1, 10))
    type = type if type in MEMORY_TYPES else "other"
    entities = normalise_entities(entities)
    vec = embeddings.embed_passages([content])[0]
    mid = embeddings.model_id()

    existing = _candidates(db, user_id, companion_id, now)
    if existing:
        sims = embeddings.cosine_many(vec, [d["embedding"] for d in existing])
        best = max(range(len(sims)), key=sims.__getitem__)
        if sims[best] >= embeddings.thresholds()["duplicate"]:
            dup = existing[best]
            update = {
                "importance": max(int(dup.get("importance", 5)), importance),
                "updated_at": now,
                "entities": normalise_entities((dup.get("entities") or []) + entities),
            }
            # A newer, longer statement of the same fact replaces an extracted one.
            if dup.get("source") != "user" and len(content) > len(dup["content"]):
                update.update(content=content, embedding=vec, embedding_model=mid)
            # A permanent fact wins over a temporary one.
            if dup.get("expires_at") and not expires_at:
                update["expires_at"] = None
            db.memories.update_one({"_id": dup["_id"]}, {"$set": update, "$inc": {"mention_count": 1}})
            return db.memories.find_one({"_id": dup["_id"]}), "merged"

    doc = {
        "_id": new_id(),
        "user_id": user_id,
        "companion_id": companion_id,
        "content": content,
        "type": type,
        "importance": importance,
        "pinned": bool(pinned),
        "entities": entities,
        "emotion": emotion,
        "source": source,
        "embedding": vec,
        "embedding_model": mid,
        "expires_at": expires_at,
        "created_at": now,
        "updated_at": now,
        "last_accessed_at": None,
        "access_count": 0,
        "mention_count": 1,
    }
    db.memories.insert_one(doc)
    return doc, "created"


def update_memory(db, memory: dict, fields: dict, now: datetime | None = None) -> dict:
    now = now or utcnow()
    allowed = {"content", "type", "importance", "pinned", "entities", "expires_at", "emotion"}
    update = {k: v for k, v in fields.items() if k in allowed}
    if "content" in update:
        update["content"] = re.sub(r"\s+", " ", (update["content"] or "").strip())[:MAX_CONTENT]
        if not update["content"]:
            raise ValueError("Memory content is empty")
        if update["content"] != memory["content"]:
            update["embedding"] = embeddings.embed_passages([update["content"]])[0]
            update["embedding_model"] = embeddings.model_id()
    if "importance" in update:
        update["importance"] = int(clamp(int(update["importance"]), 1, 10))
    if "type" in update and update["type"] not in MEMORY_TYPES:
        update["type"] = "other"
    if "entities" in update:
        update["entities"] = normalise_entities(update["entities"])
    update["updated_at"] = now
    db.memories.update_one({"_id": memory["_id"]}, {"$set": update})
    return db.memories.find_one({"_id": memory["_id"]})


def _score(doc: dict, sim: float, now: datetime) -> float:
    ref = as_utc(doc.get("updated_at") or doc.get("created_at")) or now
    days = (now - ref).total_seconds() / 86400
    importance = int(doc.get("importance", 5)) / 10
    return (
        0.62 * sim
        + 0.2 * importance
        + 0.1 * embeddings.recency_weight(days)
        + 0.05 * min(int(doc.get("mention_count", 1)), 5) / 5
        + (0.08 if doc.get("pinned") else 0.0)
    )


def retrieve(
    db,
    *,
    user_id: str,
    companion_id: str,
    query: str,
    k: int = 6,
    now: datetime | None = None,
    touch: bool = True,
    min_similarity: float | None = None,
) -> list[dict]:
    """Return the most useful memories for `query` (each with `_score` and `_similarity`)."""
    now = now or utcnow()
    docs = [d for d in _candidates(db, user_id, companion_id, now) if d.get("type") != "companion_self"]
    if not docs:
        return []
    th = embeddings.thresholds()
    qvec = embeddings.embed_query(query) if query.strip() else None
    sims = embeddings.cosine_many(qvec, [d["embedding"] for d in docs]) if qvec else [0.0] * len(docs)
    scored = []
    for d, sim in zip(docs, sims):
        relevant = sim >= (th["relevant"] if min_similarity is None else min_similarity)
        core = d.get("pinned") or int(d.get("importance", 5)) >= 9
        if relevant or core:
            d["_similarity"] = round(sim, 4)
            d["_score"] = round(_score(d, sim if relevant else 0.0, now), 4)
            scored.append(d)
    scored.sort(key=lambda d: d["_score"], reverse=True)

    picked = scored[:k]
    # Pinned/core memories that didn't make the cut still matter (cap 3).
    core_extra = [d for d in scored[k:] if d.get("pinned")][:3]
    picked += core_extra

    # Expand with related memories sharing entities with the top results.
    ids = {d["_id"] for d in picked}
    by_entity: dict[str, list[dict]] = {}
    for d in docs:
        for e in d.get("entities") or []:
            by_entity.setdefault(e, []).append(d)
    expansions = []
    for d in picked[:3]:
        for e in d.get("entities") or []:
            for r in by_entity.get(e, []):
                if r["_id"] not in ids and len(expansions) < 3:
                    r["_similarity"], r["_score"], r["_related_to"] = 0.0, 0.0, d["_id"]
                    expansions.append(r)
                    ids.add(r["_id"])
    picked += expansions

    if touch and picked:
        db.memories.update_many(
            {"_id": {"$in": [d["_id"] for d in picked]}},
            {"$set": {"last_accessed_at": now}, "$inc": {"access_count": 1}},
        )
    return picked


def search(db, *, user_id: str, companion_id: str | None, query: str, limit: int = 30) -> list[dict]:
    docs = _candidates(db, user_id, companion_id)
    if not docs:
        return []
    sims = embeddings.cosine_many(embeddings.embed_query(query), [d["embedding"] for d in docs])
    q = query.lower()
    for d, s in zip(docs, sims):
        keyword = 0.15 if q and q in d["content"].lower() else 0.0
        d["_similarity"] = round(s + keyword, 4)
    docs.sort(key=lambda d: d["_similarity"], reverse=True)
    floor = embeddings.thresholds()["relevant"] * 0.8
    return [d for d in docs if d["_similarity"] >= floor][:limit]


def related(db, memory: dict, limit: int = 5) -> list[dict]:
    docs = [d for d in _candidates(db, memory["user_id"], memory["companion_id"]) if d["_id"] != memory["_id"]]
    if not docs:
        return []
    if memory.get("embedding_model") != embeddings.model_id() or not memory.get("embedding"):
        _ensure_embeddings(db, [memory])
    ents = set(memory.get("entities") or [])
    sims = embeddings.cosine_many(memory["embedding"], [d["embedding"] for d in docs])
    th = embeddings.thresholds()["related"]
    out = []
    for d, s in zip(docs, sims):
        shared = sorted(ents & set(d.get("entities") or []))
        if shared or s >= th:
            d["_similarity"] = round(s, 4)
            d["_shared_entities"] = shared
            out.append(d)
    out.sort(key=lambda d: (len(d["_shared_entities"]), d["_similarity"]), reverse=True)
    return out[:limit]


def companion_self_facts(db, user_id: str, companion_id: str, limit: int = 12) -> list[str]:
    docs = db.memories.find(
        {"user_id": user_id, "companion_id": companion_id, "type": "companion_self", **active_filter()}
    ).sort("created_at", DESCENDING).limit(limit)
    return [d["content"] for d in docs]


def expiry_from_days(days, now: datetime | None = None) -> datetime | None:
    try:
        d = float(days)
    except (TypeError, ValueError):
        return None
    if d <= 0:
        return None
    return (now or utcnow()) + timedelta(days=min(d, 365))
