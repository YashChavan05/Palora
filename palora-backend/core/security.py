"""Password hashing, JWT issuing/validation and the `get_current_user` dependency.

Tokens carry a `tv` (token version) claim. Changing the password or calling
"log out everywhere" bumps the user's token_version, revoking every older token.
"""
from datetime import timedelta

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext

from core.config import get_settings
from core.utils import utcnow
from database import get_db

ALGORITHM = "HS256"

_pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/login", auto_error=False)


def hash_password(password: str) -> str:
    return _pwd.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _pwd.verify(password, hashed)
    except (ValueError, TypeError):
        return False


def create_access_token(user: dict) -> str:
    s = get_settings()
    now = utcnow()
    payload = {
        "sub": user["_id"],
        "tv": int(user.get("token_version", 0)),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=s.access_token_minutes)).timestamp()),
    }
    return jwt.encode(payload, s.secret_key, algorithm=ALGORITHM)


def user_from_token(token: str | None, db=None) -> dict | None:
    """Return the user for a valid token, or None. Never raises."""
    if not token:
        return None
    try:
        payload = jwt.decode(token, get_settings().secret_key, algorithms=[ALGORITHM])
    except JWTError:
        return None
    user_id = payload.get("sub")
    if not isinstance(user_id, str):
        return None
    db = db if db is not None else get_db()
    user = db.users.find_one({"_id": user_id})
    if not user or int(user.get("token_version", 0)) != int(payload.get("tv", 0)):
        return None
    return user


def get_current_user(token: str | None = Depends(oauth2_scheme), db=Depends(get_db)) -> dict:
    user = user_from_token(token, db)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your session has expired. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user
