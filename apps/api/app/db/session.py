"""Reusable async SQLAlchemy engine and session management."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings


def selector_loop_factory(_use_subprocess: bool = False) -> asyncio.AbstractEventLoop:
    """Return a SelectorEventLoop instance required by pure-Python psycopg async on Windows."""
    return asyncio.SelectorEventLoop()


def ensure_pg_libpq_on_windows() -> None:
    """Ensure PostgreSQL libpq.dll directory is visible on Windows PATH for psycopg."""
    if os.name == "nt":
        pg_bin = r"C:\Program Files\PostgreSQL\17\bin"
        current_path = os.environ.get("PATH", "")
        if os.path.isdir(pg_bin) and pg_bin not in current_path:
            os.environ["PATH"] = f"{pg_bin};{current_path}"


ensure_pg_libpq_on_windows()

_settings = get_settings()

_is_vercel_serverless = bool(os.environ.get("VERCEL"))
_engine_kwargs: dict[str, object] = {
    "echo": _settings.db_echo,
    "pool_pre_ping": True,
}
if _is_vercel_serverless:
    _engine_kwargs["poolclass"] = NullPool
else:
    _engine_kwargs["pool_size"] = _settings.db_pool_size
    _engine_kwargs["max_overflow"] = _settings.db_max_overflow
if (_is_vercel_serverless or "-pooler." in _settings.database_url) and "psycopg" in _settings.database_url:
    _engine_kwargs["connect_args"] = {"prepare_threshold": None}

async_engine: AsyncEngine = create_async_engine(_settings.database_url, **_engine_kwargs)

AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding a scoped async database session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def set_rls_org_context(db: AsyncSession, organization_id: object) -> None:
    """Bind PostgreSQL transaction-local RLS context to one authorized organization."""
    await db.execute(
        text("SELECT set_config('app.bypass_rls', 'off', true), set_config('app.current_org_id', :org_id, true)"),
        {"org_id": str(organization_id)},
    )


async def set_rls_bypass(db: AsyncSession, enabled: bool = True) -> None:
    """Enable or disable transaction-local RLS bypass for audited system/directory queries."""
    await db.execute(
        text("SELECT set_config('app.bypass_rls', :mode, true), set_config('app.current_org_id', '', true)"),
        {"mode": "on" if enabled else "off"},
    )


async def check_database_health(engine: AsyncEngine | None = None) -> dict[str, str]:
    """Execute a lightweight connectivity query against PostgreSQL."""
    target_engine = engine or async_engine
    async with target_engine.connect() as conn:
        row = (
            await conn.execute(text("SELECT current_database(), current_user"))
        ).one()
        return {"status": "ok", "database": str(row[0]), "role": str(row[1])}
