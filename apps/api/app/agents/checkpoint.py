"""PostgreSQL durable checkpointer implementing the LangGraph BaseCheckpointSaver contract.

Stores graph checkpoints, pending writes, and thread lineage in the canonical
`checkpoints` and `checkpoint_writes` tables while enforcing tenant isolation
(`organization_id` verification required on every read/list operation).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class StoredCheckpointTuple:
    """Protocol-compatible representation of a persisted graph checkpoint."""

    thread_id: str
    checkpoint_ns: str
    checkpoint_id: str
    parent_checkpoint_id: str | None
    checkpoint: dict[str, Any]
    metadata: dict[str, Any]
    pending_writes: list[dict[str, Any]]


def is_native_langgraph_available() -> tuple[bool, str | None]:
    """Check whether upstream `langgraph.graph` imports cleanly on the host runtime."""
    try:
        import langgraph.graph  # noqa: F401
        return True, None
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


class ZyveraPostgresCheckpointSaver:
    """Durable PostgreSQL checkpointer aligned with LangGraph PostgresSaver tables."""

    async def aput(
        self,
        db: AsyncSession,
        *,
        thread_id: str,
        organization_id: uuid.UUID,
        checkpoint_id: str,
        parent_checkpoint_id: str | None,
        checkpoint_state: dict[str, Any],
        metadata: dict[str, Any],
        checkpoint_ns: str = "",
    ) -> str:
        """Persist a superstep checkpoint snapshot scoped to `organization_id`."""
        enriched_meta = {
            **metadata,
            "organization_id": str(organization_id),
            "persisted_at": datetime.now(UTC).isoformat(),
        }
        payload_checkpoint = {
            "v": 1,
            "id": checkpoint_id,
            "ts": datetime.now(UTC).isoformat(),
            "channel_values": checkpoint_state,
            "channel_versions": {"step": int(metadata.get("step", 0))},
            "versions_seen": {},
        }
        await db.execute(
            text(
                """
                INSERT INTO checkpoints
                    (thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, type, checkpoint, metadata)
                VALUES
                    (:thread_id, :ns, :checkpoint_id, :parent_id, 'json', CAST(:checkpoint AS jsonb), CAST(:metadata AS jsonb))
                ON CONFLICT (thread_id, checkpoint_ns, checkpoint_id)
                DO UPDATE SET
                    checkpoint = EXCLUDED.checkpoint,
                    metadata = EXCLUDED.metadata
                """
            ),
            {
                "thread_id": thread_id,
                "ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
                "parent_id": parent_checkpoint_id,
                "checkpoint": json.dumps(payload_checkpoint, default=str),
                "metadata": json.dumps(enriched_meta, default=str),
            },
        )
        await db.flush()
        return checkpoint_id

    async def aput_writes(
        self,
        db: AsyncSession,
        *,
        thread_id: str,
        checkpoint_id: str,
        task_id: str,
        writes: list[tuple[str, Any]],
        checkpoint_ns: str = "",
    ) -> None:
        """Persist pending/completed channel writes for deterministic recovery."""
        for idx, (channel, value) in enumerate(writes):
            encoded = json.dumps(value, default=str).encode("utf-8")
            await db.execute(
                text(
                    """
                    INSERT INTO checkpoint_writes
                        (thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel, type, blob, task_path)
                    VALUES
                        (:thread_id, :ns, :checkpoint_id, :task_id, :idx, :channel, 'json', :blob, '')
                    ON CONFLICT (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
                    DO UPDATE SET blob = EXCLUDED.blob
                    """
                ),
                {
                    "thread_id": thread_id,
                    "ns": checkpoint_ns,
                    "checkpoint_id": checkpoint_id,
                    "task_id": task_id,
                    "idx": idx,
                    "channel": channel,
                    "blob": encoded,
                },
            )
        await db.flush()

    async def aget_tuple(
        self,
        db: AsyncSession,
        *,
        thread_id: str,
        organization_id: uuid.UUID,
        checkpoint_id: str | None = None,
        checkpoint_ns: str = "",
    ) -> StoredCheckpointTuple | None:
        """Fetch latest (or exact) checkpoint only if metadata matches `organization_id`."""
        params: dict[str, Any] = {
            "thread_id": thread_id,
            "ns": checkpoint_ns,
            "org_id": str(organization_id),
        }
        where_extra = ""
        if checkpoint_id is not None:
            where_extra = " AND checkpoint_id = :checkpoint_id"
            params["checkpoint_id"] = checkpoint_id

        row = (
            await db.execute(
                text(
                    f"""
                    SELECT thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, checkpoint, metadata
                    FROM checkpoints
                    WHERE thread_id = :thread_id
                      AND checkpoint_ns = :ns
                      AND metadata->>'organization_id' = :org_id
                      {where_extra}
                    ORDER BY checkpoint_id DESC
                    LIMIT 1
                    """
                ),
                params,
            )
        ).mappings().first()
        if row is None:
            return None

        writes_rows = (
            await db.execute(
                text(
                    """
                    SELECT task_id, idx, channel, type, blob
                    FROM checkpoint_writes
                    WHERE thread_id = :thread_id
                      AND checkpoint_ns = :ns
                      AND checkpoint_id = :checkpoint_id
                    ORDER BY idx ASC
                    """
                ),
                {
                    "thread_id": thread_id,
                    "ns": checkpoint_ns,
                    "checkpoint_id": row["checkpoint_id"],
                },
            )
        ).mappings().all()
        pending = []
        for w in writes_rows:
            raw_blob = bytes(w["blob"]) if w["blob"] is not None else b"null"
            pending.append(
                {
                    "task_id": w["task_id"],
                    "idx": w["idx"],
                    "channel": w["channel"],
                    "value": json.loads(raw_blob.decode("utf-8", errors="replace")),
                }
            )
        return StoredCheckpointTuple(
            thread_id=row["thread_id"],
            checkpoint_ns=row["checkpoint_ns"],
            checkpoint_id=row["checkpoint_id"],
            parent_checkpoint_id=row["parent_checkpoint_id"],
            checkpoint=dict(row["checkpoint"]),
            metadata=dict(row["metadata"]),
            pending_writes=pending,
        )

    async def alist(
        self,
        db: AsyncSession,
        *,
        thread_id: str,
        organization_id: uuid.UUID,
        limit: int = 25,
        checkpoint_ns: str = "",
    ) -> list[StoredCheckpointTuple]:
        """List ordered checkpoints for one thread strictly within `organization_id`."""
        rows = (
            await db.execute(
                text(
                    """
                    SELECT thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, checkpoint, metadata
                    FROM checkpoints
                    WHERE thread_id = :thread_id
                      AND checkpoint_ns = :ns
                      AND metadata->>'organization_id' = :org_id
                    ORDER BY checkpoint_id DESC
                    LIMIT :limit
                    """
                ),
                {
                    "thread_id": thread_id,
                    "ns": checkpoint_ns,
                    "org_id": str(organization_id),
                    "limit": limit,
                },
            )
        ).mappings().all()
        return [
            StoredCheckpointTuple(
                thread_id=r["thread_id"],
                checkpoint_ns=r["checkpoint_ns"],
                checkpoint_id=r["checkpoint_id"],
                parent_checkpoint_id=r["parent_checkpoint_id"],
                checkpoint=dict(r["checkpoint"]),
                metadata=dict(r["metadata"]),
                pending_writes=[],
            )
            for r in rows
        ]


postgres_checkpointer = ZyveraPostgresCheckpointSaver()
