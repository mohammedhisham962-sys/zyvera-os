"""Database-aware centralized ticket workflow engine.

All ticket status changes must flow through :func:`apply_transition`, which
enforces the canonical graph, per-role permissions, per-project restrictions,
reason requirements, and optimistic concurrency before writing an immutable
transition record and an audit event.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import CLIENT_ROLES, Permission, Role
from app.core.ticket_workflow import (
    ACTIVE_STATUSES,
    BLOCKED_TRANSITION_ROLES,
    CLIENT_CANCELLABLE_STATUSES,
    DEPLOYMENT_AUTHORIZED_ROLES,
    DEPLOYMENT_GATE_TRANSITIONS,
    MAX_REASON_LENGTH,
    STATIC_TRANSITIONS,
    TICKET_STATUSES,
    TRANSITION_ROLE_ALLOWLIST,
    WorkflowRules,
    workflow_rules_from_raw,
)
from app.models.project import Project
from app.models.ticket import Ticket
from app.models.ticket_transition import TicketTransition
from app.services.audit import record_audit_log


def rules_for_project(project: Project | None) -> WorkflowRules:
    """Return validated workflow restrictions for a project (defaults if absent)."""
    if project is None:
        return WorkflowRules()
    return workflow_rules_from_raw(project.workflow_rules)


def _is_manager(permissions: frozenset[Permission]) -> bool:
    return Permission.TICKET_MANAGE in permissions


def _client_member_owns_ticket(
    ticket: Ticket, role: Role, actor_user_id: uuid.UUID
) -> bool:
    """CLIENT_MEMBER may only drive tickets they submitted themselves."""
    return role != Role.CLIENT_MEMBER or ticket.created_by == actor_user_id


def role_can_transition(
    *,
    role: Role,
    permissions: frozenset[Permission],
    actor_user_id: uuid.UUID,
    ticket: Ticket,
    rules: WorkflowRules,
    target_status: str,
) -> bool:
    """Return True when `role` may move `ticket` to `target_status` under `rules`."""
    source = ticket.status
    target = target_status.upper()
    manager = _is_manager(permissions)

    if target not in TICKET_STATUSES or target == source:
        return False

    if source == "BLOCKED":
        if target not in ACTIVE_STATUSES or target != ticket.blocked_from_status:
            return False
        return manager or role in BLOCKED_TRANSITION_ROLES

    if target == "BLOCKED":
        if source not in ACTIVE_STATUSES or not rules.blocking_enabled:
            return False
        return manager or role in BLOCKED_TRANSITION_ROLES

    if target == "CANCELLED":
        if source not in ACTIVE_STATUSES or not rules.cancellation_enabled:
            return False
        if manager:
            return True
        if role not in CLIENT_ROLES:
            return False
        return (
            source in CLIENT_CANCELLABLE_STATUSES
            and _client_member_owns_ticket(ticket, role, actor_user_id)
        )

    if target not in STATIC_TRANSITIONS.get(source, frozenset()):
        return False
    if rules.is_disabled(source, target):
        return False
    if (source, target) in DEPLOYMENT_GATE_TRANSITIONS:
        return role in DEPLOYMENT_AUTHORIZED_ROLES
    if not (manager or role in TRANSITION_ROLE_ALLOWLIST[(source, target)]):
        return False
    if role in CLIENT_ROLES and not _client_member_owns_ticket(
        ticket, role, actor_user_id
    ):
        return False
    return True


def allowed_transitions_for(
    *,
    role: Role,
    permissions: frozenset[Permission],
    actor_user_id: uuid.UUID,
    ticket: Ticket,
    project: Project | None,
) -> list[str]:
    """Return the ordered list of statuses the actor may currently transition to."""
    rules = rules_for_project(project)
    return [
        target
        for target in TICKET_STATUSES
        if role_can_transition(
            role=role,
            permissions=permissions,
            actor_user_id=actor_user_id,
            ticket=ticket,
            rules=rules,
            target_status=target,
        )
    ]


def transition_requires_reason(
    *,
    ticket: Ticket,
    project: Project | None,
    target_status: str,
) -> bool:
    return rules_for_project(project).requires_reason(ticket.status, target_status)


def _raise_transition_denied(
    *,
    role: Role,
    ticket: Ticket,
    target_status: str,
    rules: WorkflowRules,
) -> None:
    source = ticket.status
    target = target_status.upper()

    if target not in TICKET_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown ticket status '{target_status}'.",
        )
    if target == source:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ticket already has the requested status.",
        )
    if source == "BLOCKED":
        if ticket.blocked_from_status is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Blocked ticket has no recorded previous status to restore.",
            )
        if target != ticket.blocked_from_status:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Blocked tickets can only return to "
                    f"'{ticket.blocked_from_status}'."
                ),
            )
        if role not in BLOCKED_TRANSITION_ROLES:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{role.value}' cannot unblock this ticket.",
            )
        return

    if target == "BLOCKED":
        if source not in ACTIVE_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Ticket in status '{source}' cannot be blocked.",
            )
        if not rules.blocking_enabled:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Blocking is disabled by the project workflow configuration.",
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{role.value}' cannot block tickets.",
        )

    if target == "CANCELLED":
        if source not in ACTIVE_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Ticket in status '{source}' cannot be cancelled.",
            )
        if not rules.cancellation_enabled:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cancellation is disabled by the project workflow configuration.",
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{role.value}' cannot cancel this ticket.",
        )

    if target not in STATIC_TRANSITIONS.get(source, frozenset()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid status transition from '{source}' to '{target}'.",
        )
    if rules.is_disabled(source, target):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Transition from '{source}' to '{target}' is disabled by the "
                "project workflow configuration."
            ),
        )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"Role '{role.value}' cannot transition ticket to '{target}'.",
    )


def assert_transition_allowed(
    *,
    role: Role,
    permissions: frozenset[Permission],
    actor_user_id: uuid.UUID,
    ticket: Ticket,
    project: Project | None,
    target_status: str,
    reason: str | None,
) -> None:
    """Validate a transition or raise an HTTP 400/403/409 with a safe message."""
    rules = rules_for_project(project)
    target = target_status.upper()

    if role == Role.CLIENT_MEMBER and not _client_member_owns_ticket(
        ticket, role, actor_user_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Client members can only act on tickets they submitted.",
        )

    if not role_can_transition(
        role=role,
        permissions=permissions,
        actor_user_id=actor_user_id,
        ticket=ticket,
        rules=rules,
        target_status=target,
    ):
        _raise_transition_denied(
            role=role,
            ticket=ticket,
            target_status=target,
            rules=rules,
        )

    if rules.requires_reason(ticket.status, target):
        cleaned = (reason or "").strip()
        if not cleaned:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A reason is required for this status transition.",
            )
        if len(cleaned) > MAX_REASON_LENGTH:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Reason must be at most {MAX_REASON_LENGTH} characters.",
            )


async def apply_transition(
    db: AsyncSession,
    *,
    ticket: Ticket,
    project: Project | None,
    actor_user_id: uuid.UUID,
    role: Role,
    permissions: frozenset[Permission],
    target_status: str,
    reason: str | None = None,
    expected_version: int | None = None,
) -> TicketTransition:
    """Validate and persist a status transition with audit and concurrency guards.

    Callers should load the ticket with ``SELECT ... FOR UPDATE`` so concurrent
    transitions serialize; ``expected_version`` additionally rejects stale
    clients with HTTP 409.
    """
    if expected_version is not None and int(ticket.version or 1) != expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This ticket changed since you loaded it. "
                "Refresh the ticket and try again."
            ),
        )

    assert_transition_allowed(
        role=role,
        permissions=permissions,
        actor_user_id=actor_user_id,
        ticket=ticket,
        project=project,
        target_status=target_status,
        reason=reason,
    )

    source = ticket.status
    target = target_status.upper()
    cleaned_reason = (reason or "").strip() or None

    ticket.status = target
    ticket.version = int(ticket.version or 1) + 1
    if target == "BLOCKED":
        ticket.blocked_from_status = source
        ticket.blocked_reason = cleaned_reason
    elif source == "BLOCKED":
        ticket.blocked_from_status = None
        ticket.blocked_reason = None

    transition = TicketTransition(
        organization_id=ticket.organization_id,
        ticket_id=ticket.id,
        actor_user_id=actor_user_id,
        from_status=source,
        to_status=target,
        reason=cleaned_reason,
    )
    db.add(transition)

    if target == "BLOCKED":
        action = "ticket.blocked"
    elif source == "BLOCKED":
        action = "ticket.unblocked"
    elif target == "CANCELLED":
        action = "ticket.cancelled"
    else:
        action = "ticket.status_transitioned"

    metadata: dict[str, Any] = {
        "previous_status": source,
        "new_status": target,
        "version": ticket.version,
    }
    if cleaned_reason:
        metadata["reason"] = cleaned_reason
    if target == "BLOCKED":
        metadata["blocked_from_status"] = source
    if source == "BLOCKED":
        metadata["restored_status"] = target

    await record_audit_log(
        db,
        organization_id=ticket.organization_id,
        actor_user_id=actor_user_id,
        action=action,
        entity_type="ticket",
        entity_id=ticket.id,
        metadata=metadata,
    )
    await db.flush()
    return transition
