"""Real-data dashboard overview metrics and system/audit monitoring endpoints."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.checkpoint import is_native_langgraph_available
from app.api.deps import AuthenticatedPrincipal, get_current_principal, require_roles
from app.core.rbac import Role
from app.db.session import check_database_health, get_db, set_rls_bypass
from app.models.audit_log import AuditLog
from app.models.organization import Organization
from app.models.project import Project
from app.models.task_planning import ExecutionStatus, OrchestrationRun
from app.models.ticket import Ticket
from app.models.ticket_approval import TicketApproval
from app.schemas.tenant import AuditLogOut

router = APIRouter(prefix="/monitoring", tags=["monitoring"])


@router.get("/overview", response_model=dict[str, Any])
async def get_workspace_overview_metrics(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return real PostgreSQL counts scoped strictly to the user's authorized organizations."""
    is_agency_admin = principal.has_global_role(Role.SUPER_ADMIN) or principal.has_global_role(Role.ADMIN)
    await set_rls_bypass(db, True)
    org_ids = [m.organization_id for m in principal.memberships]

    if not is_agency_admin and not org_ids:
        return {
            "organizations_count": 0,
            "projects_count": 0,
            "tickets_total": 0,
            "tickets_active": 0,
            "pending_approvals": 0,
            "active_orchestrations": 0,
            "failed_orchestrations": 0,
            "database_status": "ok",
        }

    org_q = select(func.count()).select_from(Organization)
    proj_q = select(func.count()).select_from(Project)
    tkt_q = select(func.count()).select_from(Ticket)
    tkt_active_q = select(func.count()).select_from(Ticket).where(
        Ticket.status.notin_(["COMPLETED", "CANCELLED"])
    )
    app_q = select(func.count()).select_from(TicketApproval).where(TicketApproval.status == "pending")
    run_active_q = select(func.count()).select_from(OrchestrationRun).where(
        OrchestrationRun.status.in_(
            [ExecutionStatus.RUNNING.value, ExecutionStatus.AWAITING_APPROVAL.value, ExecutionStatus.NEEDS_CLARIFICATION.value]
        )
    )
    run_failed_q = select(func.count()).select_from(OrchestrationRun).where(
        OrchestrationRun.status == ExecutionStatus.FAILED.value
    )

    if not is_agency_admin:
        org_q = org_q.where(Organization.id.in_(org_ids))
        proj_q = proj_q.where(Project.organization_id.in_(org_ids))
        tkt_q = tkt_q.where(Ticket.organization_id.in_(org_ids))
        tkt_active_q = tkt_active_q.where(Ticket.organization_id.in_(org_ids))
        app_q = app_q.where(TicketApproval.organization_id.in_(org_ids))
        run_active_q = run_active_q.where(OrchestrationRun.organization_id.in_(org_ids))
        run_failed_q = run_failed_q.where(OrchestrationRun.organization_id.in_(org_ids))

    db_health = await check_database_health()
    native_ok, native_note = is_native_langgraph_available()
    return {
        "organizations_count": int((await db.execute(org_q)).scalar_one()),
        "projects_count": int((await db.execute(proj_q)).scalar_one()),
        "tickets_total": int((await db.execute(tkt_q)).scalar_one()),
        "tickets_active": int((await db.execute(tkt_active_q)).scalar_one()),
        "pending_approvals": int((await db.execute(app_q)).scalar_one()),
        "active_orchestrations": int((await db.execute(run_active_q)).scalar_one()),
        "failed_orchestrations": int((await db.execute(run_failed_q)).scalar_one()),
        "database_status": db_health.get("status", "ok"),
        "orchestrator_engine_mode": "langgraph_native" if native_ok else "langgraph_compatible_fallback",
        "orchestrator_note": native_note,
    }


@router.get("/audit-logs", response_model=list[AuditLogOut])
async def list_global_audit_logs(
    organization_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _principal: AuthenticatedPrincipal = Depends(require_roles(Role.SUPER_ADMIN, Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> list[AuditLogOut]:
    """List recent audit log entries across all or one organization (Admin/Platform Owner)."""
    await set_rls_bypass(db, True)
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
    if organization_id is not None:
        stmt = stmt.where(AuditLog.organization_id == organization_id)
    rows = (await db.execute(stmt)).scalars().all()
    return [AuditLogOut.model_validate(row) for row in rows]
