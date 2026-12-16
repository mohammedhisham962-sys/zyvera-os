"""Version-pinned deliverable, client, agency, security, and deployment approval endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.api.deps import (
    AuthenticatedPrincipal,
    TenantContext,
    get_current_principal,
    require_org_permission,
    resolve_tenant_context,
)
from app.core.rbac import CLIENT_ROLES, Permission, Role
from app.db.session import get_db, set_rls_bypass
from app.models.ticket import Ticket
from app.models.ticket_approval import TicketApproval
from app.schemas.tenant import (
    TicketApprovalCreateRequest,
    TicketApprovalDecisionRequest,
    TicketApprovalOut,
)
from app.services.audit import record_audit_log
from app.services.notifications import notify_organization_roles
from app.services.ticket_workflow import apply_transition

router = APIRouter(prefix="/organizations/{org_id}", tags=["approvals"])
directory_router = APIRouter(prefix="/approvals", tags=["approvals"])

_DEPLOYMENT_APPROVERS = frozenset({Role.SUPER_ADMIN, Role.ADMIN})
_AGENCY_APPROVERS = frozenset({Role.SUPER_ADMIN, Role.ADMIN, Role.PROJECT_MANAGER})
_SECURITY_APPROVERS = frozenset({Role.SUPER_ADMIN, Role.ADMIN, Role.SECURITY_ENGINEER})


def _approval_out(row: TicketApproval, *, viewer_is_client: bool = False) -> TicketApprovalOut:
    req_name = row.requester.full_name if row.requester else None
    dec_name = row.decider.full_name if row.decider else None
    if viewer_is_client:
        req_name = req_name if row.requested_by is None else "Zyvera / Org Member"
    return TicketApprovalOut(
        id=row.id,
        organization_id=row.organization_id,
        organization_name=row.organization.name if row.organization else None,
        ticket_id=row.ticket_id,
        ticket_number=row.ticket.ticket_number if row.ticket else None,
        ticket_title=row.ticket.title if row.ticket else None,
        ticket_status=row.ticket.status if row.ticket else None,
        ticket_version=row.ticket.version if row.ticket else row.deliverable_version,
        orchestration_run_id=row.orchestration_run_id,
        approval_type=row.approval_type,
        status=row.status,
        deliverable_version=row.deliverable_version,
        deliverable_ref=row.deliverable_ref,
        summary=row.summary,
        requested_by=None if viewer_is_client else row.requested_by,
        requested_by_name=req_name,
        decided_by=None if viewer_is_client else row.decided_by,
        decided_by_name=dec_name,
        decision_comment=row.decision_comment,
        decided_at=row.decided_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _assert_can_decide_approval(role: Role, ticket: Ticket, actor_user_id: uuid.UUID, approval_type: str) -> None:
    if approval_type == "DEPLOYMENT_APPROVAL":
        if role not in _DEPLOYMENT_APPROVERS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only agency or platform administrators may authorize production deployment.",
            )
    elif approval_type == "SECURITY_EXCEPTION":
        if role not in _SECURITY_APPROVERS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only Security Engineers or agency administrators may decide security approvals.",
            )
    elif approval_type in {"PLAN_APPROVAL", "AGENCY_REVIEW"}:
        if role not in _AGENCY_APPROVERS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only Project Managers or agency administrators may decide agency plan/review gates.",
            )
    elif approval_type == "CLIENT_REVIEW":
        if role in _AGENCY_APPROVERS or role == Role.CLIENT_ADMIN:
            return
        if role == Role.CLIENT_MEMBER and ticket.created_by == actor_user_id:
            return
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to decide this client review gate.",
        )


@directory_router.get("", response_model=list[TicketApprovalOut])
async def list_authorized_approvals(
    organization_id: uuid.UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(pending|approved|rejected|superseded)$"),
    approval_type: str | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> list[TicketApprovalOut]:
    """List approval requests across authorized organizations."""
    is_agency_admin = principal.has_global_role(Role.SUPER_ADMIN) or principal.has_global_role(Role.ADMIN)
    if organization_id is not None:
        await resolve_tenant_context(
            org_id=organization_id,
            principal=principal,
            db=db,
            required_permission=Permission.TICKET_READ,
        )
        org_scope: list[uuid.UUID] | None = [organization_id]
    elif is_agency_admin:
        await set_rls_bypass(db, True)
        org_scope = None
    else:
        await set_rls_bypass(db, True)
        org_scope = [m.organization_id for m in principal.memberships]

    stmt = (
        select(TicketApproval)
        .options(
            joinedload(TicketApproval.organization),
            joinedload(TicketApproval.ticket),
            joinedload(TicketApproval.requester),
            joinedload(TicketApproval.decider),
        )
        .order_by(TicketApproval.created_at.desc())
    )
    if org_scope is not None:
        if not org_scope:
            return []
        stmt = stmt.where(TicketApproval.organization_id.in_(org_scope))
    if status_filter:
        stmt = stmt.where(TicketApproval.status == status_filter)
    if approval_type:
        stmt = stmt.where(TicketApproval.approval_type == approval_type)

    rows = (await db.execute(stmt)).unique().scalars().all()
    membership_roles = {m.organization_id: m.role for m in principal.memberships}
    return [
        _approval_out(
            row,
            viewer_is_client=(
                not is_agency_admin
                and membership_roles.get(row.organization_id) in {r.value for r in CLIENT_ROLES}
            ),
        )
        for row in rows
    ]


@router.get("/tickets/{ticket_id}/approvals", response_model=list[TicketApprovalOut])
async def list_ticket_approvals(
    ticket_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> list[TicketApprovalOut]:
    """List all approval records for a ticket within `ctx.organization.id`."""
    rows = (
        await db.execute(
            select(TicketApproval)
            .options(
                joinedload(TicketApproval.organization),
                joinedload(TicketApproval.ticket),
                joinedload(TicketApproval.requester),
                joinedload(TicketApproval.decider),
            )
            .where(
                TicketApproval.organization_id == ctx.organization.id,
                TicketApproval.ticket_id == ticket_id,
            )
            .order_by(TicketApproval.created_at.desc())
        )
    ).unique().scalars().all()
    viewer_is_client = ctx.effective_role in CLIENT_ROLES
    return [_approval_out(row, viewer_is_client=viewer_is_client) for row in rows]


@router.post(
    "/tickets/{ticket_id}/approvals",
    response_model=TicketApprovalOut,
    status_code=status.HTTP_201_CREATED,
)
async def request_ticket_approval(
    ticket_id: uuid.UUID,
    payload: TicketApprovalCreateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_MANAGE)),
    db: AsyncSession = Depends(get_db),
) -> TicketApprovalOut:
    """Create a pending version-pinned approval gate for a ticket."""
    ticket = (
        await db.execute(
            select(Ticket).where(
                Ticket.id == ticket_id,
                Ticket.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")

    # Mark older pending approvals of the same type as superseded so only latest version is active.
    prior_pending = (
        await db.execute(
            select(TicketApproval).where(
                TicketApproval.organization_id == ctx.organization.id,
                TicketApproval.ticket_id == ticket.id,
                TicketApproval.approval_type == payload.approval_type,
                TicketApproval.status == "pending",
            )
        )
    ).scalars().all()
    for prior in prior_pending:
        prior.status = "superseded"

    approval = TicketApproval(
        organization_id=ctx.organization.id,
        ticket_id=ticket.id,
        orchestration_run_id=payload.orchestration_run_id,
        approval_type=payload.approval_type,
        status="pending",
        deliverable_version=int(ticket.version or 1),
        deliverable_ref=payload.deliverable_ref,
        summary=payload.summary,
        requested_by=ctx.principal.user.id,
    )
    db.add(approval)
    await db.flush()

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="approval.requested",
        entity_type="ticket_approval",
        entity_id=approval.id,
        metadata={
            "ticket_id": str(ticket.id),
            "approval_type": approval.approval_type,
            "deliverable_version": approval.deliverable_version,
        },
    )

    target_roles = (
        {Role.CLIENT_ADMIN.value, Role.CLIENT_MEMBER.value}
        if payload.approval_type == "CLIENT_REVIEW"
        else {Role.SUPER_ADMIN.value, Role.ADMIN.value, Role.PROJECT_MANAGER.value}
    )
    await notify_organization_roles(
        db,
        organization_id=ctx.organization.id,
        roles=target_roles,
        event_type="approval_requested",
        title=f"Approval requested: {ticket.ticket_number}",
        message=f"{payload.approval_type.replace('_', ' ')} requested for {ticket.ticket_number} (v{approval.deliverable_version}).",
        ticket_id=ticket.id,
        exclude_user_id=ctx.principal.user.id,
        metadata={"approval_id": str(approval.id), "approval_type": payload.approval_type},
    )

    loaded = (
        await db.execute(
            select(TicketApproval)
            .options(
                joinedload(TicketApproval.organization),
                joinedload(TicketApproval.ticket),
                joinedload(TicketApproval.requester),
                joinedload(TicketApproval.decider),
            )
            .where(TicketApproval.id == approval.id)
        )
    ).unique().scalar_one()
    return _approval_out(loaded, viewer_is_client=ctx.effective_role in CLIENT_ROLES)


@router.post("/approvals/{approval_id}/decide", response_model=TicketApprovalOut)
async def decide_ticket_approval(
    approval_id: uuid.UUID,
    payload: TicketApprovalDecisionRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> TicketApprovalOut:
    """Record an approval or rejection strictly tied to `deliverable_version`."""
    approval = (
        await db.execute(
            select(TicketApproval)
            .where(
                TicketApproval.id == approval_id,
                TicketApproval.organization_id == ctx.organization.id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if approval is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
    if approval.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Approval request is already '{approval.status}'.",
        )

    ticket = (
        await db.execute(
            select(Ticket)
            .options(joinedload(Ticket.project))
            .where(
                Ticket.id == approval.ticket_id,
                Ticket.organization_id == ctx.organization.id,
            )
            .with_for_update(of=Ticket)
        )
    ).unique().scalar_one()

    _assert_can_decide_approval(
        ctx.effective_role, ticket, ctx.principal.user.id, approval.approval_type
    )

    if int(ticket.version or 1) != payload.expected_deliverable_version or approval.deliverable_version != payload.expected_deliverable_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ticket deliverable changed since this approval was requested. Refresh before deciding.",
        )
    if payload.decision == "rejected" and not payload.comment:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Rejection requires an explanatory comment.",
        )

    approval.status = payload.decision
    approval.decided_by = ctx.principal.user.id
    approval.decision_comment = payload.comment
    approval.decided_at = datetime.now(UTC)

    if payload.advance_ticket:
        next_status: str | None = None
        if approval.approval_type == "PLAN_APPROVAL" and ticket.status == "PLANNED":
            next_status = "APPROVED_FOR_DEVELOPMENT" if payload.decision == "approved" else "REJECTED"
        elif approval.approval_type == "CLIENT_REVIEW" and ticket.status == "CLIENT_REVIEW":
            next_status = "AWAITING_DEPLOYMENT_APPROVAL" if payload.decision == "approved" else "IN_PROGRESS"
        elif approval.approval_type == "DEPLOYMENT_APPROVAL" and ticket.status == "AWAITING_DEPLOYMENT_APPROVAL":
            next_status = "READY_TO_DEPLOY" if payload.decision == "approved" else "REJECTED"
        if next_status is not None:
            await apply_transition(
                db,
                ticket=ticket,
                project=ticket.project,
                actor_user_id=ctx.principal.user.id,
                role=ctx.effective_role,
                permissions=ctx.permissions,
                target_status=next_status,
                reason=payload.comment or f"{approval.approval_type} {payload.decision}",
                expected_version=int(ticket.version or 1),
            )
            if approval.approval_type == "CLIENT_REVIEW" and payload.decision == "approved" and next_status == "AWAITING_DEPLOYMENT_APPROVAL":
                db.add(
                    TicketApproval(
                        organization_id=ctx.organization.id,
                        ticket_id=ticket.id,
                        orchestration_run_id=approval.orchestration_run_id,
                        approval_type="DEPLOYMENT_APPROVAL",
                        status="pending",
                        deliverable_version=int(ticket.version or 1),
                        deliverable_ref=approval.deliverable_ref,
                        summary=f"Client accepted deliverable v{approval.deliverable_version}. Production deployment awaits administrator sign-off.",
                        requested_by=ctx.principal.user.id,
                    )
                )
                await notify_organization_roles(
                    db,
                    organization_id=ctx.organization.id,
                    roles={Role.SUPER_ADMIN.value, Role.ADMIN.value},
                    event_type="deployment_approval_requested",
                    title=f"Deployment approval requested: {ticket.ticket_number}",
                    message=f"Client approved {ticket.ticket_number}; production deployment authorization is now required.",
                    ticket_id=ticket.id,
                    metadata={"ticket_id": str(ticket.id)},
                )
            elif approval.approval_type == "CLIENT_REVIEW" and payload.decision == "rejected" and next_status == "IN_PROGRESS":
                from app.models.ticket_comment import TicketComment

                db.add(
                    TicketComment(
                        organization_id=ctx.organization.id,
                        ticket_id=ticket.id,
                        author_id=ctx.principal.user.id,
                        body=f"[Client Review Rejected]: {payload.comment}",
                        visibility="public",
                        comment_type="COMMENT",
                    )
                )

    await db.flush()
    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action=f"approval.{payload.decision}",
        entity_type="ticket_approval",
        entity_id=approval.id,
        metadata={
            "ticket_id": str(ticket.id),
            "approval_type": approval.approval_type,
            "deliverable_version": approval.deliverable_version,
            "decision": payload.decision,
        },
    )

    await notify_organization_roles(
        db,
        organization_id=ctx.organization.id,
        roles={Role.ADMIN.value, Role.PROJECT_MANAGER.value, Role.CLIENT_ADMIN.value},
        event_type="approval_decided",
        title=f"{approval.approval_type.replace('_', ' ')} {payload.decision}",
        message=f"{ticket.ticket_number} ({approval.approval_type}) was {payload.decision}.",
        ticket_id=ticket.id,
        exclude_user_id=ctx.principal.user.id,
        metadata={"approval_id": str(approval.id), "decision": payload.decision},
    )

    loaded = (
        await db.execute(
            select(TicketApproval)
            .options(
                joinedload(TicketApproval.organization),
                joinedload(TicketApproval.ticket),
                joinedload(TicketApproval.requester),
                joinedload(TicketApproval.decider),
            )
            .where(TicketApproval.id == approval.id)
        )
    ).unique().scalar_one()
    return _approval_out(loaded, viewer_is_client=ctx.effective_role in CLIENT_ROLES)
