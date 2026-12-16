"""Security and operational audit logging service."""

from __future__ import annotations

import uuid
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog


security_logger = structlog.get_logger("zyvera.security")

_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "plain_password",
        "token",
        "access_token",
        "refresh_token",
        "invite_token",
        "token_hash",
        "dev_setup_path",
        "setup_url",
        "jwt",
        "secret",
        "api_key",
        "authorization",
    }
)


def sanitize_metadata(data: dict[str, Any] | None) -> dict[str, Any]:
    """Recursively strip any sensitive keys from audit log metadata."""
    if not data:
        return {}

    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        if key.strip().lower() in _SENSITIVE_KEYS:
            continue
        if isinstance(value, dict):
            cleaned[key] = sanitize_metadata(value)
        elif isinstance(value, uuid.UUID):
            cleaned[key] = str(value)
        else:
            cleaned[key] = value
    return cleaned


async def record_audit_log(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditLog:
    """Persist an organization-scoped audit event without storing secrets."""
    safe_metadata = sanitize_metadata(metadata)
    entry = AuditLog(
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        event_metadata=safe_metadata,
    )
    db.add(entry)
    await db.flush()
    security_logger.info(
        "audit_event",
        organization_id=str(organization_id),
        actor_user_id=str(actor_user_id) if actor_user_id else None,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id else None,
    )
    return entry
