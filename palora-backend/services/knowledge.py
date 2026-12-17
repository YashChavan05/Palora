"""Personal knowledge base (8.2): user-provided notes/documents, chunked and embedded, retrieved per turn (RAG)."""
import re

from core.utils import new_id, utcnow
from services import embeddings

CHUNK, OVERLAP, MAX_CHARS = 900, 150, 200_000


def chunks(text: str) -> list[str]:
    text = re.sub(r"\n{3,}", "\n\n", text.strip())
    out, i = [], 0
    while i < len(text):
        end = min(len(text), i + CHUNK)
        if end < len(text):  # prefer to break at a paragraph/sentence boundary
            cut = max(text.rfind("\n\n", i, end), text.rfind(". ", i, end))
            end = cut + 1 if cut > i + CHUNK // 2 else end
        out.append(text[i:end].strip())
        i = end if end >= len(text) else max(end - OVERLAP, i + 1)
    return [c for c in out if c]


def add(db, *, user_id: str, companion_id: str, title: str, text: str) -> dict:
    parts = chunks(text[:MAX_CHARS])
    if not parts:
        raise ValueError("The document is empty")
    doc_id, now, model = new_id(), utcnow(), embeddings.model_id()
    vecs = embeddings.embed_passages([f"{title}\n{p}" for p in parts])
    db.knowledge.insert_many([{"_id": new_id(), "doc_id": doc_id, "user_id": user_id, "companion_id": companion_id,
                               "title": title, "content": p, "idx": n, "embedding": v, "embedding_model": model,
                               "created_at": now} for n, (p, v) in enumerate(zip(parts, vecs))])
    return {"id": doc_id, "title": title, "chunks": len(parts), "created_at": now}


def list_docs(db, user_id: str, companion_id: str) -> list[dict]:
    rows = db.knowledge.aggregate([
        {"$match": {"user_id": user_id, "companion_id": companion_id}},
        {"$group": {"_id": "$doc_id", "title": {"$first": "$title"}, "chunks": {"$sum": 1}, "created_at": {"$first": "$created_at"}}},
        {"$sort": {"created_at": -1}}])
    return [{"id": r["_id"], "title": r["title"], "chunks": r["chunks"], "created_at": r["created_at"]} for r in rows]


def search(db, *, user_id: str, companion_id: str, query: str, k: int = 3) -> list[dict]:
    if not query or not db.knowledge.find_one({"user_id": user_id, "companion_id": companion_id}, {"_id": 1}):
        return []
    model = embeddings.model_id()
    docs = list(db.knowledge.find({"user_id": user_id, "companion_id": companion_id}).limit(2000))
    stale = [d for d in docs if d.get("embedding_model") != model]
    if stale:  # embedding model changed: re-embed once
        for d, v in zip(stale, embeddings.embed_passages([f"{d['title']}\n{d['content']}" for d in stale])):
            d["embedding"] = v
            db.knowledge.update_one({"_id": d["_id"]}, {"$set": {"embedding": v, "embedding_model": model}})
    sims = embeddings.cosine_many(embeddings.embed_query(query), [d["embedding"] for d in docs])
    th = embeddings.thresholds()["relevant"]
    ranked = sorted(
        ((s, d) for s, d in zip(sims, docs) if s >= th), key=lambda x: -x[0])
    return [{"title": d["title"], "content": d["content"], "score": round(s, 3)} for s, d in ranked[:k]]
