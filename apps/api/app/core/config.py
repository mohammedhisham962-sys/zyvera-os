"""Application settings loaded from apps/api/.env."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _normalize_sync_postgres_url(url: str) -> str:
    """Normalize Postgres URLs (e.g. Render `postgres://`) to `postgresql+psycopg://`."""
    stripped = url.strip()
    if stripped.startswith("postgres://"):
        return "postgresql+psycopg://" + stripped[len("postgres://") :]
    if stripped.startswith("postgresql://"):
        return "postgresql+psycopg://" + stripped[len("postgresql://") :]
    if stripped.startswith("postgresql+asyncpg://"):
        return "postgresql+psycopg://" + stripped[len("postgresql+asyncpg://") :]
    return stripped


def _normalize_async_postgres_url(url: str) -> str:
    """Normalize Postgres URLs for async SQLAlchemy engines without breaking explicit drivers."""
    stripped = url.strip()
    if stripped.startswith("postgres://"):
        return "postgresql+psycopg://" + stripped[len("postgres://") :]
    if stripped.startswith("postgresql://"):
        return "postgresql+psycopg://" + stripped[len("postgresql://") :]
    return stripped


API_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = API_DIR / ".env"


class Settings(BaseSettings):
    """Zyvera OS backend configuration."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "zyvera-os-api"
    app_env: str = "development"
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    database_url: str = Field(..., description="Async SQLAlchemy PostgreSQL URL")
    database_sync_url: str = Field(default="", description="Sync SQLAlchemy/Alembic PostgreSQL URL")
    db_echo: bool = False
    db_pool_size: int = 5
    db_max_overflow: int = 10

    jwt_secret_key: str = Field(..., min_length=32, description="HMAC/JWT signing secret")
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = Field(default=30, ge=1, le=1440)
    master_encryption_key: str | None = None
    zyvera_vault_key: str | None = None
    allowed_local_repo_roots: str | None = None

    cors_origins: str = "http://localhost:3000"

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        """Accept managed host `postgres://` or `postgresql://` connection strings."""
        stripped = _normalize_async_postgres_url(value)
        if not stripped:
            raise ValueError("DATABASE_URL cannot be empty.")
        return stripped

    @model_validator(mode="after")
    def ensure_sync_database_url(self) -> "Settings":
        """Derive DATABASE_SYNC_URL from DATABASE_URL when omitted and use /tmp on Vercel."""
        raw_sync = (self.database_sync_url or "").strip()
        if not raw_sync:
            self.database_sync_url = _normalize_sync_postgres_url(self.database_url)
        else:
            self.database_sync_url = _normalize_sync_postgres_url(raw_sync)
        if os.environ.get("VERCEL") and self.sandbox_root_dir == ".sandboxes":
            self.sandbox_root_dir = "/tmp/zyvera-sandboxes"
        return self

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_secret(cls, value: str) -> str:
        """Reject empty or placeholder JWT secrets."""
        stripped = value.strip()
        if not stripped or stripped.startswith("CHANGE_ME"):
            raise ValueError("JWT_SECRET_KEY must be set to a strong environment secret.")
        return stripped

    @field_validator("cors_origins")
    @classmethod
    def validate_cors_origins(cls, value: str) -> str:
        """Disallow wildcard CORS configuration."""
        origins = [item.strip() for item in value.split(",") if item.strip()]
        if not origins or "*" in origins:
            raise ValueError("Wildcard '*' CORS origins are prohibited.")
        return ",".join(origins)

    @property
    def cors_origin_list(self) -> list[str]:
        """Return parsed list of allowed CORS origins."""
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


    default_ai_provider: str = "mock"
    default_ai_model: str | None = None
    gemini_api_key: str | None = None
    groq_api_key: str | None = None
    openai_api_key: str | None = None
    openrouter_api_key: str | None = None
    anthropic_api_key: str | None = None
    nvidia_api_key: str | None = None
    ollama_base_url: str = "http://localhost:11434"
    openai_compatible_base_url: str | None = None
    openai_compatible_api_key: str | None = None

    sandbox_root_dir: str = ".sandboxes"
    sandbox_timeout_seconds: int = Field(default=120, ge=10, le=600)
    max_debug_retries: int = Field(default=3, ge=1, le=10)

def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
