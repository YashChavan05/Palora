"""Account data (export/delete), notifications and mood insights."""
from collections import Counter, defaultdict
from datetime import timedelta

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from core import ratelimit
from core.security import get_current_user, verify_password
from core.utils import as_utc, get_zone, new_id, public, utcnow
from database import get_db
from routes.companions import delete_companion_data
from services.user_settings import effective

router = APIRouter()
USER_COLLECTIONS = ("push_subscriptions", "companions", "chats", "messages", "memories", "scheduled_events", "important_dates",
                    "emotion_logs", "notifications")


class DeleteIn(BaseModel):
    password: str


@router.get("/account/export")
def export(user=Depends(get_current_user), db=Depends(get_db)):
    ratelimit.check(f"export:{user['_id']}", 3, 3600)
    data = {"exported_at": utcnow(), "user": public(user, exclude=("token_version",))}
    for coll in USER_COLLECTIONS:
        data[coll] = [public(d) for d in db[coll].find({"user_id": user["_id"]})]
    return JSONResponse(content=jsonable_encoder(data),
                        headers={"Content-Disposition": 'attachment; filename="palora-export.json"'})


@router.delete("/account")
def delete_account(body: DeleteIn, user=Depends(get_current_user), db=Depends(get_db)):
    ratelimit.check(f"delete:{user['_id']}", 5, 900)
    if not verify_password(body.password, user.get("password", "")):
        raise HTTPException(400, "Password is incorrect")
    for c in list(db.companions.find({"user_id": user["_id"]})):
        delete_companion_data(db, c)  # also removes cloned voices
    for coll in USER_COLLECTIONS:
        db[coll].delete_many({"user_id": user["_id"]})
    db.users.delete_one({"_id": user["_id"]})
    return {"message": "Account deleted"}


@router.get("/notifications")
def notifications(unread_only: bool = False, user=Depends(get_current_user), db=Depends(get_db)):
    q = {"user_id": user["_id"], **({"read": False} if unread_only else {})}
    docs = [public(n) for n in db.notifications.find(q).sort("created_at", -1).limit(50)]
    return {"items": docs, "unread": db.notifications.count_documents({"user_id": user["_id"], "read": False})}


@router.post("/notifications/read")
def mark_read(ids: list[str] | None = Body(default=None), user=Depends(get_current_user), db=Depends(get_db)):
    q = {"user_id": user["_id"], **({"_id": {"$in": ids}} if ids else {})}
    db.notifications.update_many(q, {"$set": {"read": True}})
    return {"message": "ok"}


@router.get("/insights/mood")
def mood(days: int = Query(30, ge=1, le=365), companion_id: str | None = None,
         user=Depends(get_current_user), db=Depends(get_db)):
    tz = get_zone(effective(user)["timezone"])
    q = {"user_id": user["_id"], "created_at": {"$gte": utcnow() - timedelta(days=days)}}
    if companion_id:
        q["companion_id"] = companion_id
    logs = list(db.emotion_logs.find(q).sort("created_at", 1))
    by_day: dict[str, list] = defaultdict(list)
    for l in logs:
        by_day[as_utc(l["created_at"]).astimezone(tz).date().isoformat()].append(l)
    daily = []
    for day, items in sorted(by_day.items()):
        emo = [i for i in items if i.get("label") != "neutral"]
        daily.append({"date": day, "count": len(items),
                      "avg_valence": round(sum(float(i.get("valence", 0)) for i in items) / len(items), 3),
                      "dominant": Counter(i["label"] for i in emo).most_common(1)[0][0] if emo else "neutral"})
    labels = Counter(l["label"] for l in logs if l.get("label") != "neutral")
    vals = [float(l.get("valence", 0)) for l in logs]
    highlights = [{"label": l["label"], "cause": l["cause"], "created_at": as_utc(l["created_at"])}
                  for l in reversed(logs) if l.get("cause")][:8]
    half = len(vals) // 2
    trend = (sum(vals[half:]) / max(1, len(vals) - half)) - (sum(vals[:half]) / max(1, half)) if len(vals) >= 6 else 0.0
    return {"daily": daily, "distribution": dict(labels.most_common()), "highlights": highlights,
            "average_valence": round(sum(vals) / len(vals), 3) if vals else None, "trend": round(trend, 3),
            "total": len(logs)}


class PushSub(BaseModel):
    endpoint: str
    keys: dict


@router.get("/push/public-key")
def push_key():
    from core.config import get_settings
    return {"key": get_settings().vapid_public_key or None}


@router.post("/push/subscribe")
def push_subscribe(sub: PushSub, user=Depends(get_current_user), db=Depends(get_db)):
    db.push_subscriptions.update_one({"endpoint": sub.endpoint},
                                     {"$set": {"user_id": user["_id"], "subscription": sub.model_dump(), "updated_at": utcnow()},
                                      "$setOnInsert": {"_id": new_id()}}, upsert=True)
    return {"message": "subscribed"}


@router.post("/push/unsubscribe")
def push_unsubscribe(sub: PushSub, user=Depends(get_current_user), db=Depends(get_db)):
    db.push_subscriptions.delete_one({"endpoint": sub.endpoint, "user_id": user["_id"]})
    return {"message": "unsubscribed"}


@router.post("/push/test")
def push_test(user=Depends(get_current_user), db=Depends(get_db)):
    """Send a test notification to all of this user's subscribed devices."""
    from core import ratelimit
    from services import push

    ratelimit.check(f"pushtest:{user['_id']}", 5, 600)
    return {"sent": push.send(db, user["_id"], {"title": "Palora", "body": "Push notifications are working 🎉", "url": "/settings"})}
