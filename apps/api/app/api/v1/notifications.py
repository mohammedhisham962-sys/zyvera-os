"""In-app notifications and per-user delivery preference endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthenticatedPrincipal, get_current_principal
from app.db.session import get_db, set_rls_bypass
from app.models.notification import Notification, NotificationPreference
from app.schemas.tenant import (
    NotificationOut,
    NotificationPreferenceOut,
    NotificationPreferenceUpdateRequest,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=list[NotificationOut])
async def list_my_notifications(
    unread_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> list[NotificationOut]:
    """List in-app notifications belonging strictly to the authenticated user."""
    await set_rls_bypass(db, True)
    stmt = (
        select(Notification)
        .where(Notification.user_id == principal.user.id)
        .order_by(Notification.created_at.desc())
        .limit(limit)
    )
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    rows = (await db.execute(stmt)).scalars().all()
    return [NotificationOut.model_validate(row) for row in rows]


@router.post("/{notification_id}/read", response_model=NotificationOut)
async def mark_notification_read(
    notification_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> NotificationOut:
    """Mark one notification owned by the authenticated user as read."""
    await set_rls_bypass(db, True)
    entry = (
        await db.execute(
            select(Notification).where(
                Notification.id == notification_id,
                Notification.user_id == principal.user.id,
            )
        )
    ).scalar_one_or_none()
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")
    entry.is_read = True
    entry.read_at = datetime.now(UTC)
    await db.flush()
    return NotificationOut.model_validate(entry)


@router.post("/read-all", response_model=dict[str, int])
async def mark_all_notifications_read(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """Mark all unread notifications for the authenticated user as read."""
    await set_rls_bypass(db, True)
    result = await db.execute(
        update(Notification)
        .where(Notification.user_id == principal.user.id, Notification.is_read.is_(False))
        .values(is_read=True, read_at=datetime.now(UTC))
    )
    return {"updated": int(result.rowcount or 0)}


@router.get("/preferences", response_model=NotificationPreferenceOut)
async def get_notification_preferences(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> NotificationPreferenceOut:
    """Return notification preferences for the authenticated user."""
    pref = (
        await db.execute(
            select(NotificationPreference).where(NotificationPreference.user_id == principal.user.id)
        )
    ).scalar_one_or_none()
    if pref is None:
        return NotificationPreferenceOut(in_app_enabled=True, email_enabled=False, muted_events=[])
    return NotificationPreferenceOut.model_validate(pref)


@router.put("/preferences", response_model=NotificationPreferenceOut)
async def update_notification_preferences(
    payload: NotificationPreferenceUpdateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> NotificationPreferenceOut:
    """Update notification channel preferences for the authenticated user."""
    pref = (
        await db.execute(
            select(NotificationPreference).where(NotificationPreference.user_id == principal.user.id)
        )
    ).scalar_one_or_none()
    if pref is None:
        pref = NotificationPreference(
            user_id=principal.user.id,
            in_app_enabled=payload.in_app_enabled,
            email_enabled=payload.email_enabled,
            muted_events=payload.muted_events,
        )
        db.add(pref)
    else:
        pref.in_app_enabled = payload.in_app_enabled
        pref.email_enabled = payload.email_enabled
        pref.muted_events = payload.muted_events
    await db.flush()
    return NotificationPreferenceOut.model_validate(pref)
