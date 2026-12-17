from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr, Field, field_validator

from core import ratelimit
from core.security import create_access_token, get_current_user, hash_password, verify_password
from core.utils import is_valid_timezone, new_id, utcnow
from database import get_db
from services import user_settings

router = APIRouter()


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    name: str | None = Field(default=None, max_length=60)
    timezone: str | None = None


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class PasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class SettingsIn(BaseModel):
    timezone: str | None = None
    notifications: bool | None = None
    reminders: bool | None = None
    followups: bool | None = None
    important_dates: bool | None = None
    daily_checkin: bool | None = None
    checkin_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    checkin_companion_id: str | None = None
    quiet_hours_enabled: bool | None = None
    quiet_start: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    quiet_end: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    browser_notifications: bool | None = None
    push_notifications: bool | None = None
    voice_autoplay: bool | None = None
    call_sounds: bool | None = None
    memory_learning: bool | None = None
    private_previews: bool | None = None

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v):
        if v is not None and not is_valid_timezone(v):
            raise ValueError("Unknown timezone")
        return v


def user_out(u: dict) -> dict:
    return {"id": u["_id"], "email": u["email"], "name": u.get("name"), "created_at": u.get("created_at"),
            "settings": user_settings.effective(u)}


@router.post("/signup", status_code=201, dependencies=[Depends(ratelimit.rate_limit("signup", 5, 3600))])
def signup(body: SignupIn, db=Depends(get_db)):
    email = body.email.lower()
    if db.users.find_one({"email": email}):
        raise HTTPException(400, "An account with this email already exists")
    settings = {"timezone": body.timezone} if body.timezone and is_valid_timezone(body.timezone) else {}
    user = {"_id": new_id(), "email": email, "name": (body.name or "").strip() or None,
            "password": hash_password(body.password), "token_version": 0, "settings": settings, "created_at": utcnow()}
    db.users.insert_one(user)
    return {"access_token": create_access_token(user), "token_type": "bearer", "user": user_out(user)}


@router.post("/login")
def login(request: Request, form: OAuth2PasswordRequestForm = Depends(), db=Depends(get_db)):
    email = form.username.strip().lower()
    ratelimit.check(f"login:{ratelimit.client_ip(request)}", 20, 300)
    ratelimit.check(f"login-email:{email}", 8, 300)
    user = db.users.find_one({"email": email})
    if not user or not verify_password(form.password, user.get("password", "")):
        raise HTTPException(401, "Incorrect email or password", headers={"WWW-Authenticate": "Bearer"})
    return {"access_token": create_access_token(user), "token_type": "bearer", "user": user_out(user)}


@router.get("/me")
def me(user=Depends(get_current_user)):
    return user_out(user)


@router.put("/me")
def update_me(body: ProfileIn, user=Depends(get_current_user), db=Depends(get_db)):
    db.users.update_one({"_id": user["_id"]}, {"$set": {"name": body.name.strip()}})
    return user_out(db.users.find_one({"_id": user["_id"]}))


@router.get("/settings")
def get_settings_(user=Depends(get_current_user)):
    return user_settings.effective(user)


@router.put("/settings")
def put_settings(body: SettingsIn, user=Depends(get_current_user), db=Depends(get_db)):
    fields = body.model_dump(exclude_unset=True)
    if fields.get("checkin_companion_id") and not db.companions.find_one(
            {"_id": fields["checkin_companion_id"], "user_id": user["_id"]}):
        raise HTTPException(404, "Companion not found")
    if fields:
        db.users.update_one({"_id": user["_id"]}, {"$set": {f"settings.{k}": v for k, v in fields.items()}})
    return user_settings.effective(db.users.find_one({"_id": user["_id"]}))


@router.post("/change-password")
def change_password(body: PasswordIn, user=Depends(get_current_user), db=Depends(get_db)):
    ratelimit.check(f"pw:{user['_id']}", 5, 900)
    if not verify_password(body.current_password, user.get("password", "")):
        raise HTTPException(400, "Current password is incorrect")
    db.users.update_one({"_id": user["_id"]},
                        {"$set": {"password": hash_password(body.new_password)}, "$inc": {"token_version": 1}})
    return {"access_token": create_access_token(db.users.find_one({"_id": user["_id"]})), "token_type": "bearer"}


@router.post("/logout-all")
def logout_all(user=Depends(get_current_user), db=Depends(get_db)):
    db.users.update_one({"_id": user["_id"]}, {"$inc": {"token_version": 1}})
    return {"message": "Logged out on all devices"}
