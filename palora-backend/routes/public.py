"""Unauthenticated endpoints: guest chat, health check and the cron tick."""
import hmac
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from core import ratelimit
from core.config import get_settings
from core.utils import utcnow
from database import get_db
from services import emotion, llm, proactive

router = APIRouter()
ANON_HISTORY = 12

ANON_SYSTEM = """You are Palora, a warm, emotionally intelligent companion chatting with a guest who hasn't signed up.
Talk like a caring friend, not an assistant: specific, natural, no lists or markdown, 1-3 sentences, at most one question.
Avoid stock phrases like "I'm here for you" or "That sounds tough". If they mention self-harm or being in danger,
respond with care and encourage them to contact someone they trust or a local crisis line right away.
If they ask, you can mention they can create their own personalised companion with memory and voice by signing up."""


class AnonIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = Field(None, max_length=64)


@router.post("/anonymous-chat")
def anonymous_chat(body: AnonIn, request: Request, db=Depends(get_db)):
    ip = ratelimit.client_ip(request)
    ratelimit.check(f"anon-min:{ip}", 15, 60)
    ratelimit.check(f"anon-day:{ip}", 150, 86400)
    session = db.anon_sessions.find_one({"_id": body.session_id}) if body.session_id else None
    if not session:
        session = {"_id": secrets.token_urlsafe(24), "history": [], "created_at": utcnow()}
    emo = emotion.classify(body.message)
    guidance = emotion.GUIDANCE.get(emo["label"], "")
    messages = [{"role": "system", "content": ANON_SYSTEM + (f"\nThe guest seems to feel {emo['label']}. {guidance}" if guidance else "")}]
    messages += session["history"][-ANON_HISTORY:] + [{"role": "user", "content": body.message}]
    try:
        reply = llm.chat(messages, max_tokens=300)
    except llm.LLMError:
        raise HTTPException(503, "I couldn't reply just now. Please try again in a moment.")
    history = (session["history"] + [{"role": "user", "content": body.message}, {"role": "assistant", "content": reply}])[-ANON_HISTORY:]
    db.anon_sessions.update_one({"_id": session["_id"]},
                                {"$set": {"history": history, "updated_at": utcnow()},
                                 "$setOnInsert": {"created_at": session["created_at"]}}, upsert=True)
    return {"session_id": session["_id"], "emotion": emo["label"], "response": reply}


@router.get("/health")
def health(db=Depends(get_db)):
    try:
        db.command("ping")
        return {"status": "ok"}
    except Exception:
        raise HTTPException(503, "Database unavailable")


@router.get("/internal/metrics")
def metrics_(x_cron_secret: str = Header(default="")):
    from core import metrics

    secret = get_settings().cron_secret
    if not secret or not hmac.compare_digest(x_cron_secret.encode(), secret.encode()):
        raise HTTPException(404, "Not found")
    return metrics.snapshot()


@router.post("/internal/tick")
def tick(x_cron_secret: str = Header(default=""), db=Depends(get_db)):
    secret = get_settings().cron_secret
    if not secret:
        raise HTTPException(404, "Not found")
    if not hmac.compare_digest(x_cron_secret.encode(), secret.encode()):
        raise HTTPException(403, "Forbidden")
    return proactive.tick(db)
