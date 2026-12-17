"""Application settings, loaded from environment variables (and `.env` locally).

There are deliberately no fallbacks for secrets: the app refuses to start without
SECRET_KEY and MONGO_URI so a misconfigured deployment can never silently run with
a guessable signing key or an unexpected database.
"""
from functools import lru_cache
import logging
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

log = logging.getLogger("palora.config")

_KNOWN_INSECURE_SECRETS = {
    "your-super-secret-key-for-dev",
    "your-super-secret-jwt-key",
    "changeme",
    "secret",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    env: str = "development"  # "development" | "production" | "test"

    # ── Secrets / connections (required) ────────────────────────────────────
    secret_key: str
    mongo_uri: str
    mongo_db: str = "palora"

    groq_api_key: str = ""
    elevenlabs_api_key: str = ""

    # ── HTTP ────────────────────────────────────────────────────────────────
    allowed_origins: str = (
        "http://localhost:8080,http://127.0.0.1:8080,https://paloracom.vercel.app"
    )
    trust_proxy_headers: bool = True  # Render/Vercel sit behind a proxy that sets X-Forwarded-For
    rate_limit_enabled: bool = True

    # ── Auth ────────────────────────────────────────────────────────────────
    access_token_minutes: int = 60 * 24 * 7

    # ── Background work / proactive companion ───────────────────────────────
    vapid_public_key: str = ""   # Web Push (notifications when the app is closed)
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:admin@example.com"
    cron_secret: str = ""  # enables POST /internal/tick when set
    enable_worker: bool = True
    worker_interval_seconds: int = 60

    # ── AI models ───────────────────────────────────────────────────────────
    llm_model: str = "openai/gpt-oss-120b"
    llm_extract_model: str = "openai/gpt-oss-20b"  # separate Groq rate-limit bucket from chat
    llm_reasoning_effort: str = "medium"  # gpt-oss: "medium" follows persona/memory rules faithfully at ~1-2 s
    stt_model: str = "whisper-large-v3-turbo"
    tts_model: str = "eleven_turbo_v2_5"
    voice_server_url: str = ""     # self-hosted Pocket TTS voice server (free voice cloning)
    voice_server_secret: str = ""
    default_voice_id: str = "EXAVITQu4vr4xnSDxMaL"
    embedding_backend: str = "fastembed"  # "fastembed" | "hash"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_cache_dir: str = str(Path(__file__).resolve().parent.parent / ".cache" / "fastembed")

    @field_validator("secret_key")
    @classmethod
    def _secret_strength(cls, v: str) -> str:
        v = (v or "").strip()
        if not v or v.lower() in _KNOWN_INSECURE_SECRETS:
            raise ValueError("SECRET_KEY is missing or uses a known insecure placeholder")
        if len(v) < 16:
            raise ValueError("SECRET_KEY must be at least 16 characters (32+ recommended)")
        return v

    @field_validator("mongo_uri")
    @classmethod
    def _mongo_uri(cls, v: str) -> str:
        v = (v or "").strip()
        if not v.startswith(("mongodb://", "mongodb+srv://")):
            raise ValueError("MONGO_URI must be a mongodb:// or mongodb+srv:// URI")
        return v

    @property
    def is_production(self) -> bool:
        return self.env.lower() == "production"

    @property
    def origins(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.allowed_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if len(s.secret_key) < 32:
        if s.is_production:
            raise ValueError("SECRET_KEY must be at least 32 characters in production")
        log.warning("SECRET_KEY is shorter than 32 characters; use a longer key in production")
    if "*" in s.origins:
        raise ValueError("ALLOWED_ORIGINS must list explicit origins, not '*'")
    return s
