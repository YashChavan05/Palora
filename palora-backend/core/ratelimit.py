"""Small in-process sliding-window rate limiter.

Good for a single instance (the Render deployment). If the API is ever scaled
horizontally, move the counters to a shared store such as Redis.
"""
import threading
import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request, status

from core.config import get_settings
from core.security import oauth2_scheme, user_from_token


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float) -> float:
        """Record a hit. Returns 0 when allowed, else seconds until a slot frees up."""
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return max(0.0, q[0] + window - now)
            q.append(now)
            if len(self._hits) > 50_000:  # bound memory: drop idle keys
                for k in [k for k, v in self._hits.items() if not v][:10_000]:
                    del self._hits[k]
            return 0.0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


def client_ip(request: Request) -> str:
    if get_settings().trust_proxy_headers:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def check(key: str, limit: int, window: float) -> None:
    if not get_settings().rate_limit_enabled:
        return
    retry = limiter.hit(key, limit, window)
    if retry:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You're going a little fast. Please wait a moment and try again.",
            headers={"Retry-After": str(int(retry) + 1)},
        )


def rate_limit(name: str, limit: int, window: float, per: str = "ip"):
    """FastAPI dependency. per="ip" or per="user" (falls back to IP when anonymous)."""

    def dep(request: Request, token: str | None = Depends(oauth2_scheme)) -> None:
        ident = None
        if per == "user":
            user = user_from_token(token)
            ident = f"u:{user['_id']}" if user else None
        check(f"{name}:{ident or 'ip:' + client_ip(request)}", limit, window)

    return dep
