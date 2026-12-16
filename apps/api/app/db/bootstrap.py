"""Idempotent PostgreSQL runtime bootstrap for LangGraph checkpoints and sandbox storage.

Executes the canonical LangGraph checkpoint DDL directly via SQLAlchemy so
environments where optional binary extensions (such as `ormsgpack`) are blocked
can still initialize `checkpoints` and `checkpoint_writes` cleanly after
`alembic upgrade head`.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.db.session import ensure_pg_libpq_on_windows

_CHECKPOINT_DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS checkpoint_migrations (
        v INTEGER PRIMARY KEY
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS checkpoints (
        thread_id TEXT NOT NULL,
        checkpoint_ns TEXT NOT NULL DEFAULT '',
        checkpoint_id TEXT NOT NULL,
        parent_checkpoint_id TEXT,
        type TEXT,
        checkpoint JSONB NOT NULL,
        metadata JSONB NOT NULL DEFAULT '{}',
        PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS checkpoint_blobs (
        thread_id TEXT NOT NULL,
        checkpoint_ns TEXT NOT NULL DEFAULT '',
        channel TEXT NOT NULL,
        version TEXT NOT NULL,
        type TEXT NOT NULL,
        blob BYTEA,
        PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS checkpoint_writes (
        thread_id TEXT NOT NULL,
        checkpoint_ns TEXT NOT NULL DEFAULT '',
        checkpoint_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        idx INTEGER NOT NULL,
        channel TEXT NOT NULL,
        type TEXT,
        blob BYTEA NOT NULL,
        task_path TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
    );
    """,
    "CREATE INDEX IF NOT EXISTS checkpoints_thread_id_idx ON checkpoints(thread_id);",
    "CREATE INDEX IF NOT EXISTS checkpoint_blobs_thread_id_idx ON checkpoint_blobs(thread_id);",
    "CREATE INDEX IF NOT EXISTS checkpoint_writes_thread_id_idx ON checkpoint_writes(thread_id);",
)


def run_bootstrap() -> None:
    """Initialize LangGraph checkpoint tables and ensure the sandbox directory exists."""
    ensure_pg_libpq_on_windows()
    settings = get_settings()
    engine = create_engine(settings.database_sync_url)
    try:
        with engine.begin() as conn:
            for stmt in _CHECKPOINT_DDL:
                conn.execute(text(stmt))
    finally:
        engine.dispose()

    sandbox_path = Path(settings.sandbox_root_dir)
    if not sandbox_path.is_absolute():
        api_dir = Path(__file__).resolve().parents[2]
        sandbox_path = (api_dir / sandbox_path).resolve()
    sandbox_path.mkdir(parents=True, exist_ok=True)


if __name__ == "__main__":
    run_bootstrap()
