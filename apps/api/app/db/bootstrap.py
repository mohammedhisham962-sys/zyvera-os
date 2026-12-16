"""Idempotent PostgreSQL runtime bootstrap for LangGraph checkpoints and sandbox storage.

Intended for fresh database deployments (e.g. Render startup right after `alembic upgrade head`)
because `_CHECKPOINT_TABLES` are managed outside Alembic migrations.
"""

from __future__ import annotations

from pathlib import Path

from app.core.config import get_settings
from app.db.session import ensure_pg_libpq_on_windows


def _libpq_conn_string(sync_url: str) -> str:
    """Convert SQLAlchemy `postgresql+psycopg://` URI into standard libpq `postgresql://`."""
    cleaned = sync_url.strip()
    if cleaned.startswith("postgresql+psycopg://"):
        return "postgresql://" + cleaned[len("postgresql+psycopg://") :]
    if cleaned.startswith("postgres://"):
        return "postgresql://" + cleaned[len("postgres://") :]
    return cleaned


def run_bootstrap() -> None:
    """Initialize LangGraph checkpoint tables and ensure the sandbox directory exists."""
    ensure_pg_libpq_on_windows()
    from langgraph.checkpoint.postgres import PostgresSaver

    settings = get_settings()
    conn_str = _libpq_conn_string(settings.database_sync_url)
    with PostgresSaver.from_conn_string(conn_str) as saver:
        saver.setup()

    sandbox_path = Path(settings.sandbox_root_dir)
    if not sandbox_path.is_absolute():
        api_dir = Path(__file__).resolve().parents[2]
        sandbox_path = (api_dir / sandbox_path).resolve()
    sandbox_path.mkdir(parents=True, exist_ok=True)


if __name__ == "__main__":
    run_bootstrap()
