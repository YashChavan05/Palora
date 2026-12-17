from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core.security import get_current_user
from core.utils import as_utc, public, utcnow
from database import get_db
from routes.companions import owned as owned_companion
from services import memory_engine

router = APIRouter()


class MemoryIn(BaseModel):
    companion_id: str
    content: str = Field(min_length=1, max_length=memory_engine.MAX_CONTENT)
    type: str = "fact"
    importance: int = Field(5, ge=1, le=10)
    pinned: bool = False
    entities: list[str] = Field(default_factory=list, max_length=10)
    expires_at: datetime | None = None


class MemoryPatch(BaseModel):
    content: str | None = Field(None, min_length=1, max_length=memory_engine.MAX_CONTENT)
    type: str | None = None
    importance: int | None = Field(None, ge=1, le=10)
    pinned: bool | None = None
    entities: list[str] | None = Field(None, max_length=10)
    expires_at: datetime | None = None


def out(m: dict, **extra) -> dict:
    d = public(m)
    for k in ("_score", "_similarity", "_shared_entities", "_related_to"):
        d.pop(k, None)
        if k in m:
            d[k.lstrip("_")] = m[k]
    return d | extra


def owned(db, user, memory_id) -> dict:
    m = db.memories.find_one({"_id": memory_id, "user_id": user["_id"]})
    if not m:
        raise HTTPException(404, "Memory not found")
    return m


def _future(dt: datetime | None) -> datetime | None:
    if dt is not None and as_utc(dt) <= utcnow():
        raise HTTPException(422, "Expiry must be in the future")
    return as_utc(dt)


@router.get("")
def list_memories(companion_id: str | None = None, type: str | None = None, include_self: bool = False,
                  user=Depends(get_current_user), db=Depends(get_db)):
    q = {"user_id": user["_id"], **memory_engine.active_filter()}
    if companion_id:
        q["companion_id"] = companion_id
    if type:
        q["type"] = type
    elif not include_self:
        q["type"] = {"$ne": "companion_self"}
    return [out(m) for m in db.memories.find(q).sort([("pinned", -1), ("created_at", -1)]).limit(1000)]


@router.get("/search")
def search(q: str = Query(min_length=1, max_length=200), companion_id: str | None = None,
           user=Depends(get_current_user), db=Depends(get_db)):
    res = memory_engine.search(db, user_id=user["_id"], companion_id=companion_id, query=q)
    return [out(m) for m in res if m.get("type") != "companion_self"]


@router.post("", status_code=201)
def create(body: MemoryIn, user=Depends(get_current_user), db=Depends(get_db)):
    owned_companion(db, user, body.companion_id)
    doc, result = memory_engine.create_memory(
        db, user_id=user["_id"], companion_id=body.companion_id, content=body.content, type=body.type,
        importance=body.importance, entities=body.entities, expires_at=_future(body.expires_at),
        pinned=body.pinned, source="user")
    if result == "merged" and body.pinned:
        doc = memory_engine.update_memory(db, doc, {"pinned": True})
    return out(doc, result=result)


@router.patch("/{memory_id}")
def update(memory_id: str, body: MemoryPatch, user=Depends(get_current_user), db=Depends(get_db)):
    m = owned(db, user, memory_id)
    fields = body.model_dump(exclude_unset=True)
    if "expires_at" in fields:
        fields["expires_at"] = _future(fields["expires_at"])
    fields = {k: v for k, v in fields.items() if v is not None or k == "expires_at"}
    if "content" in fields:
        fields["source"] = "user"  # a user-corrected memory is never auto-deleted
    doc = memory_engine.update_memory(db, m, fields)
    if "source" in fields:
        db.memories.update_one({"_id": m["_id"]}, {"$set": {"source": "user"}})
        doc["source"] = "user"
    return out(doc)


@router.delete("/{memory_id}")
def delete(memory_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    db.memories.delete_one({"_id": owned(db, user, memory_id)["_id"]})
    return {"message": "Memory deleted"}


@router.get("/{memory_id}/related")
def related(memory_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    return [out(m) for m in memory_engine.related(db, owned(db, user, memory_id)) if m.get("type") != "companion_self"]


@router.get("/meta/types")
def types():
    return memory_engine.MEMORY_TYPES
