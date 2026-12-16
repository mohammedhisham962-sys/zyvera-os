"""In-app notification creation and preference-aware delivery service."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.membership import Membership
from app.models.notification import Notification, NotificationPreference


async def notify_users(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    user_ids: list[uuid.UUID],
    event_type: str,
    title: str,
    message: str,
    ticket_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> list[Notification]:
    """Create in-app notifications respecting each recipient's muted events and preferences."""
    unique_ids = list(dict.fromkeys(user_ids))
    if not unique_ids:
        return []

    pref_rows = (
        await db.execute(
            select(NotificationPreference).where(NotificationPreference.user_id.in_(unique_ids))
        )
    ).scalars().all()
    prefs_by_user = {row.user_id: row for row in pref_rows}

    created: list[Notification] = []
    for uid in unique_ids:
        pref = prefs_by_user.get(uid)
        if pref is not None:
            if not pref.in_app_enabled:
                continue
            if event_type in (pref.muted_events or []):
                continue
        entry = Notification(
            organization_id=organization_id,
            user_id=uid,
            ticket_id=ticket_id,
            event_type=event_type,
            title=title[:255],
            message=message,
            channel="in_app",
            delivery_status="delivered",
            is_read=False,
            event_metadata=metadata or {},
        )
        db.add(entry)
        created.append(entry)

    if created:
        await db.flush()
    return created


async def notify_organization_roles(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    roles: set[str],
    event_type: str,
    title: str,
    message: str,
    ticket_id: uuid.UUID | None = None,
    exclude_user_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> list[Notification]:
    """Notify all organization members holding one of `roles`."""
    rows = (
        await db.execute(
            select(Membership.user_id).where(
                Membership.organization_id == organization_id,
                Membership.role.in_(list(roles)),
            )
        )
    ).scalars().all()
    recipients = [uid for uid in rows if uid != exclude_user_id]
    return await notify_users(
        db,
        organization_id=organization_id,
        user_ids=recipients,
        event_type=event_type,
        title=title,
        message=message,
        ticket_id=ticket_id,
        metadata=metadata,
    )
