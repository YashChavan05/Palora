import os
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, ValidationError, field_validator

from core import ratelimit
from core.security import get_current_user
from core.utils import new_id, public, utcnow
from database import get_db
from services import knowledge, memory_engine, persona, voice

router = APIRouter()
MAX_VOICE_BYTES = 15 * 1024 * 1024
Short = Field(default_factory=list, max_length=12)


class VoiceSettings(BaseModel):
    stability: float = Field(0.5, ge=0, le=1)
    similarity_boost: float = Field(0.75, ge=0, le=1)
    style: float = Field(0.2, ge=0, le=1)
    speed: float = Field(1.0, ge=0.7, le=1.2)


class CompanionBase(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    relationship: str = Field("friend", min_length=1, max_length=40)
    age: int | None = Field(None, ge=0, le=130)
    description: str = Field("", max_length=2000)
    traits: list[str] = Short
    speech_style: str = Field("casual", max_length=40)
    humor: int = Field(50, ge=0, le=100)
    emoji_usage: Literal["none", "light", "frequent"] = "light"
    reply_length: Literal["adaptive", "short", "medium", "long"] = "adaptive"
    interests: list[str] = Short
    catchphrases: list[str] = Short
    topics_to_avoid: list[str] = Short
    custom_instructions: str = Field("", max_length=1500)
    ask_followups: bool = True
    proactive_enabled: bool = True
    language: str = Field("English", max_length=30)
    voice_settings: VoiceSettings = Field(default_factory=VoiceSettings)

    @field_validator("traits", "interests", "catchphrases", "topics_to_avoid")
    @classmethod
    def _clean(cls, v):
        return [s.strip()[:60] for s in v if isinstance(s, str) and s.strip()]

    @field_validator("relationship", "name")
    @classmethod
    def _strip(cls, v):
        return v.strip()


class CompanionCreate(CompanionBase):
    memories: list[str] = Field(default_factory=list, max_length=30)


def companion_out(db, c: dict) -> dict:
    out = public(c, exclude=("voice_id",))
    out.update(persona.with_defaults({k: v for k, v in out.items()}))
    out["has_voice"] = bool(c.get("voice_id"))
    out["memory_count"] = db.memories.count_documents({"companion_id": c["_id"], "user_id": c["user_id"]})
    out["chat_count"] = db.chats.count_documents({"companion_id": c["_id"], "user_id": c["user_id"]})
    return out


def owned(db, user, companion_id) -> dict:
    c = db.companions.find_one({"_id": companion_id, "user_id": user["_id"]})
    if not c:
        raise HTTPException(404, "Companion not found")
    return c


async def _process_voice(file: UploadFile, name: str) -> dict:
    data = await file.read(MAX_VOICE_BYTES + 1)
    if len(data) > MAX_VOICE_BYTES:
        raise HTTPException(413, "Voice file must be under 15 MB")
    if not data:
        raise HTTPException(400, "Voice file is empty")
    suffix = os.path.splitext(file.filename or "")[1][:8] or ".mp3"
    try:
        wav = await run_in_threadpool(voice.to_wav16k, data, suffix)
        profile = await run_in_threadpool(voice.prosody, wav)
        voice_id = await run_in_threadpool(voice.clone_voice, name, data, file.filename or f"voice{suffix}")
    except voice.VoiceError as e:
        raise HTTPException(502, str(e))
    return {"voice_id": voice_id, "voice_profile": profile}


@router.post("", status_code=201)
async def create_companion(data: str = Form(...), voice_file: UploadFile | None = File(None),
                           user=Depends(get_current_user), db=Depends(get_db)):
    ratelimit.check(f"companion-create:{user['_id']}", 10, 3600)
    try:
        body = CompanionCreate.model_validate_json(data)
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False))
    now = utcnow()
    doc = {**body.model_dump(exclude={"memories"}), "_id": new_id(), "user_id": user["_id"], "created_at": now,
           "updated_at": now, "voice_id": None, "voice_profile": None, "relationship_summary": None,
           "open_threads": [], "learned_preferences": [], "last_user_message_at": None}
    warning = None
    if voice_file and voice_file.filename:
        try:
            doc.update(await _process_voice(voice_file, body.name))
        except HTTPException as e:
            if e.status_code != 502:  # bad upload (size/format): let the user fix it
                raise
            warning = e.detail  # voice service problem: still create the companion, with the default voice
    db.companions.insert_one(doc)
    for text in body.memories:
        if text.strip():
            await run_in_threadpool(memory_engine.create_memory, db, user_id=user["_id"], companion_id=doc["_id"],
                                    content=text, importance=6, source="seed")
    return {**companion_out(db, doc), "voice_warning": warning}


@router.get("")
def list_companions(user=Depends(get_current_user), db=Depends(get_db)):
    docs = db.companions.find({"user_id": user["_id"]}).sort("created_at", -1)
    return [companion_out(db, c) for c in docs]


@router.get("/{companion_id}")
def get_companion(companion_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    return companion_out(db, owned(db, user, companion_id))


@router.patch("/{companion_id}")
def update_companion(companion_id: str, body: dict, user=Depends(get_current_user), db=Depends(get_db)):
    c = owned(db, user, companion_id)
    current = {k: c.get(k) for k in CompanionBase.model_fields if c.get(k) is not None}
    try:
        merged = CompanionBase.model_validate({**current, **{k: v for k, v in body.items() if k in CompanionBase.model_fields}})
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False))
    db.companions.update_one({"_id": c["_id"]}, {"$set": {**merged.model_dump(), "updated_at": utcnow()}})
    return companion_out(db, db.companions.find_one({"_id": c["_id"]}))


@router.post("/{companion_id}/voice")
async def replace_voice(companion_id: str, voice_file: UploadFile = File(...), user=Depends(get_current_user),
                        db=Depends(get_db)):
    c = owned(db, user, companion_id)
    ratelimit.check(f"companion-voice:{user['_id']}", 5, 3600)
    new = await _process_voice(voice_file, c["name"])
    db.companions.update_one({"_id": c["_id"]}, {"$set": {**new, "updated_at": utcnow()}})
    await run_in_threadpool(voice.delete_voice, c.get("voice_id"))
    return companion_out(db, db.companions.find_one({"_id": c["_id"]}))


@router.delete("/{companion_id}/voice")
def remove_voice(companion_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    c = owned(db, user, companion_id)
    voice.delete_voice(c.get("voice_id"))
    db.companions.update_one({"_id": c["_id"]}, {"$set": {"voice_id": None, "voice_profile": None}})
    return companion_out(db, db.companions.find_one({"_id": c["_id"]}))


def delete_companion_data(db, c: dict) -> None:
    q = {"companion_id": c["_id"], "user_id": c["user_id"]}
    for coll in ("chats", "messages", "memories", "knowledge", "scheduled_events", "important_dates", "emotion_logs", "notifications"):
        db[coll].delete_many(q)
    db.companions.delete_one({"_id": c["_id"]})
    voice.delete_voice(c.get("voice_id"))


@router.delete("/{companion_id}")
def delete_companion(companion_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    delete_companion_data(db, owned(db, user, companion_id))
    db.users.update_one({"_id": user["_id"], "settings.checkin_companion_id": companion_id},
                        {"$set": {"settings.checkin_companion_id": None}})
    return {"message": "Companion deleted"}


class KnowledgeIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=knowledge.MAX_CHARS)


@router.get("/{companion_id}/knowledge")
def list_knowledge(companion_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    owned(db, user, companion_id)
    return knowledge.list_docs(db, user["_id"], companion_id)


@router.post("/{companion_id}/knowledge", status_code=201)
async def add_knowledge(companion_id: str, title: str = Form(""), text: str = Form(""),
                        file: UploadFile | None = File(None), user=Depends(get_current_user), db=Depends(get_db)):
    owned(db, user, companion_id)
    ratelimit.check(f"kb:{user['_id']}", 30, 3600)
    if file is not None:
        if not (file.filename or "").lower().endswith((".txt", ".md")):
            raise HTTPException(400, "Upload a .txt or .md file")
        raw = await file.read(knowledge.MAX_CHARS * 4 + 1)
        text, title = raw.decode("utf-8", errors="ignore"), title or os.path.splitext(file.filename)[0]
    try:
        body = KnowledgeIn(title=title.strip() or "Note", text=text)
    except ValidationError as e:
        raise HTTPException(400, e.errors()[0]["msg"]) from e
    return await run_in_threadpool(knowledge.add, db, user_id=user["_id"], companion_id=companion_id,
                                   title=body.title, text=body.text)


@router.delete("/{companion_id}/knowledge/{doc_id}")
def delete_knowledge(companion_id: str, doc_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    owned(db, user, companion_id)
    if not db.knowledge.delete_many({"doc_id": doc_id, "user_id": user["_id"], "companion_id": companion_id}).deleted_count:
        raise HTTPException(404, "Document not found")
    return {"message": "deleted"}
