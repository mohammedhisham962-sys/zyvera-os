"""Orchestration run trigger, resume, monitoring, and checkpoint inspection endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agents.checkpoint import is_native_langgraph_available, postgres_checkpointer
from app.agents.orchestrator import resume_orchestration_after_clarification, start_ticket_orchestration
from app.core.ai_provider import ProviderError
from app.core.rbac import Permission, Role
from app.db.session import get_db, set_rls_bypass
from app.models.task_planning import (
    AgentExecutionEvent,
    AgentTaskAssignment,
    ExecutionPlan,
    FailureRecord,
    OrchestrationRun,
    Subtask,
)
from app.models.workspace import TaskWorkspace
from app.api.deps import (
    AuthenticatedPrincipal,
    TenantContext,
    get_current_principal,
    require_org_permission,
    resolve_tenant_context,
)

router = APIRouter(prefix="/organizations/{org_id}/orchestration", tags=["orchestration"])
directory_router = APIRouter(prefix="/orchestration", tags=["orchestration"])


class StartOrchestrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    auto_approve_plan: bool = True


class ResumeClarificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clarification_answer: str = Field(..., min_length=2, max_length=2000)


class SubtaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    sequence_order: int
    title: str
    agent_type: str
    depends_on: list[str]
    acceptance_criteria: list[str]
    estimated_minutes: int
    status: str
    created_at: datetime
    completed_at: datetime | None


class AssignmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    subtask_id: uuid.UUID
    agent_type: str
    status: str
    retry_count: int
    max_retries: int
    output: dict[str, Any] | None
    error_message: str | None
    assigned_at: datetime
    completed_at: datetime | None


class FailureRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    agent_type: str
    error_type: str
    error_message: str | None
    handled_by: str | None
    triggered_retry: bool
    failed_at: datetime


class ExecutionEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    subtask_id: uuid.UUID | None
    agent_type: str
    event_type: str
    payload: dict[str, Any]
    occurred_at: datetime


class OrchestrationRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    ticket_id: uuid.UUID
    thread_id: str
    engine_mode: str
    plan_hash: str
    current_node: str
    status: str
    retry_count: int
    error_message: str | None
    metadata_json: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class OrchestrationRunDetailOut(OrchestrationRunOut):
    plan_summary: str | None = None
    needs_clarification: bool = False
    clarification_question: str | None = None
    subtasks: list[SubtaskOut] = Field(default_factory=list)
    assignments: list[AssignmentOut] = Field(default_factory=list)
    failures: list[FailureRecordOut] = Field(default_factory=list)
    events: list[ExecutionEventOut] = Field(default_factory=list)
    checkpoints: list[dict[str, Any]] = Field(default_factory=list)
    workspace: dict[str, Any] | None = None


async def _build_run_detail(db: AsyncSession, run: OrchestrationRun) -> OrchestrationRunDetailOut:
    plans = sorted(run.execution_plans, key=lambda p: p.version)
    latest_plan = plans[-1] if plans else None
    subtasks: list[SubtaskOut] = []
    if latest_plan is not None:
        subtasks = [
            SubtaskOut.model_validate(s)
            for s in sorted(latest_plan.subtasks, key=lambda item: item.sequence_order)
        ]

    checkpoints = await postgres_checkpointer.alist(
        db, thread_id=run.thread_id, organization_id=run.organization_id
    )
    ws = (
        await db.execute(select(TaskWorkspace).where(TaskWorkspace.orchestration_run_id == run.id))
    ).scalar_one_or_none()
    ws_dict = None
    if ws is not None:
        ws_dict = {
            "id": str(ws.id),
            "branch_name": ws.branch_name,
            "status": ws.status,
            "changed_files": list(ws.changed_files or []),
            "diff_summary": ws.diff_summary,
            "commit_sha": ws.commit_sha,
            "pr_number": ws.pr_number,
            "pr_url": ws.pr_url,
            "is_mock_pr": ws.is_mock_pr,
            "pr_state": ws.pr_state,
            "pr_merged": ws.pr_merged,
            "pr_synced_at": ws.pr_synced_at.isoformat() if ws.pr_synced_at else None,
            "test_output": ws.test_output,
        }

    base = OrchestrationRunOut.model_validate(run)
    return OrchestrationRunDetailOut(
        **base.model_dump(),
        plan_summary=latest_plan.plan_summary if latest_plan else None,
        needs_clarification=latest_plan.needs_clarification if latest_plan else False,
        clarification_question=latest_plan.clarification_question if latest_plan else None,
        subtasks=subtasks,
        assignments=[
            AssignmentOut.model_validate(a)
            for a in sorted(run.assignments, key=lambda item: (item.sequence_order, item.assigned_at))
        ],
        failures=[
            FailureRecordOut.model_validate(f)
            for f in sorted(run.failure_records, key=lambda item: item.failed_at)
        ],
        events=[
            ExecutionEventOut.model_validate(e)
            for e in sorted(run.execution_events, key=lambda item: item.occurred_at)
        ],
        checkpoints=[
            {
                "checkpoint_id": c.checkpoint_id,
                "parent_checkpoint_id": c.parent_checkpoint_id,
                "node": c.metadata.get("node"),
                "step": c.metadata.get("step"),
                "persisted_at": c.metadata.get("persisted_at"),
            }
            for c in checkpoints
        ],
        workspace=ws_dict,
    )


@directory_router.get("/runs", response_model=list[OrchestrationRunOut])
async def list_orchestration_runs(
    organization_id: uuid.UUID | None = Query(default=None),
    ticket_id: uuid.UUID | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> list[OrchestrationRunOut]:
    """List durable workflow orchestration runs across authorized organizations."""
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

    stmt = select(OrchestrationRun).order_by(OrchestrationRun.created_at.desc()).limit(100)
    if org_scope is not None:
        if not org_scope:
            return []
        stmt = stmt.where(OrchestrationRun.organization_id.in_(org_scope))
    if ticket_id is not None:
        stmt = stmt.where(OrchestrationRun.ticket_id == ticket_id)
    rows = (await db.execute(stmt)).scalars().all()
    return [OrchestrationRunOut.model_validate(r) for r in rows]


@directory_router.get("/engine-status", response_model=dict[str, Any])
async def get_orchestrator_engine_status(
    _principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> dict[str, Any]:
    """Report actual runtime availability of native LangGraph vs fallback graph engine."""
    native_ok, reason = is_native_langgraph_available()
    return {
        "native_langgraph_available": native_ok,
        "engine_mode": "langgraph_native" if native_ok else "langgraph_compatible_fallback",
        "detail": "Native LangGraph runtime active." if native_ok else reason,
    }


@router.post(
    "/tickets/{ticket_id}/run",
    response_model=OrchestrationRunDetailOut,
    status_code=status.HTTP_201_CREATED,
)
async def trigger_ticket_orchestration(
    ticket_id: uuid.UUID,
    payload: StartOrchestrationRequest | None = None,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_MANAGE)),
    db: AsyncSession = Depends(get_db),
) -> OrchestrationRunDetailOut:
    """Invoke the central orchestrator workflow on a ticket (PM/Admin only)."""
    req = payload or StartOrchestrationRequest()
    try:
        run = await start_ticket_orchestration(
            db,
            organization_id=ctx.organization.id,
            ticket_id=ticket_id,
            actor_user_id=ctx.principal.user.id,
            actor_role=ctx.effective_role,
            actor_permissions=ctx.permissions,
            auto_approve_plan=req.auto_approve_plan,
        )
    except ProviderError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    loaded = (
        await db.execute(
            select(OrchestrationRun)
            .options(
                selectinload(OrchestrationRun.execution_plans).selectinload(ExecutionPlan.subtasks),
                selectinload(OrchestrationRun.assignments),
                selectinload(OrchestrationRun.failure_records),
                selectinload(OrchestrationRun.execution_events),
            )
            .where(OrchestrationRun.id == run.id, OrchestrationRun.organization_id == ctx.organization.id)
        )
    ).unique().scalar_one()
    return await _build_run_detail(db, loaded)


@router.get("/runs/{run_id}", response_model=OrchestrationRunDetailOut)
async def get_orchestration_run_detail(
    run_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> OrchestrationRunDetailOut:
    """Retrieve full orchestration run detail, subtasks, events, workspace, and checkpoints."""
    run = (
        await db.execute(
            select(OrchestrationRun)
            .options(
                selectinload(OrchestrationRun.execution_plans).selectinload(ExecutionPlan.subtasks),
                selectinload(OrchestrationRun.assignments),
                selectinload(OrchestrationRun.failure_records),
                selectinload(OrchestrationRun.execution_events),
            )
            .where(OrchestrationRun.id == run_id, OrchestrationRun.organization_id == ctx.organization.id)
        )
    ).unique().scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Orchestration run not found.")
    return await _build_run_detail(db, run)


@router.post("/runs/{run_id}/resume", response_model=OrchestrationRunDetailOut)
async def resume_run_with_clarification(
    run_id: uuid.UUID,
    payload: ResumeClarificationRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> OrchestrationRunDetailOut:
    """Resume a paused orchestration run from its PostgreSQL checkpoint after clarification."""
    from app.models.task_planning import ExecutionStatus
    from app.models.ticket import Ticket

    run_preview = (
        await db.execute(
            select(OrchestrationRun).where(
                OrchestrationRun.id == run_id,
                OrchestrationRun.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if run_preview is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Orchestration run not found.")
    if run_preview.status != ExecutionStatus.NEEDS_CLARIFICATION.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Orchestration run cannot be resumed from status '{run_preview.status}'.",
        )
    if ctx.effective_role == Role.CLIENT_MEMBER:
        ticket_owner = (
            await db.execute(
                select(Ticket.created_by).where(
                    Ticket.id == run_preview.ticket_id,
                    Ticket.organization_id == ctx.organization.id,
                )
            )
        ).scalar_one_or_none()
        if ticket_owner != ctx.principal.user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Client members can only submit clarifications for tickets they created.",
            )

    try:
        run = await resume_orchestration_after_clarification(
            db,
            organization_id=ctx.organization.id,
            run_id=run_id,
            actor_user_id=ctx.principal.user.id,
            actor_role=ctx.effective_role,
            actor_permissions=ctx.permissions,
            clarification_answer=payload.clarification_answer,
        )
    except ProviderError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    loaded = (
        await db.execute(
            select(OrchestrationRun)
            .options(
                selectinload(OrchestrationRun.execution_plans).selectinload(ExecutionPlan.subtasks),
                selectinload(OrchestrationRun.assignments),
                selectinload(OrchestrationRun.failure_records),
                selectinload(OrchestrationRun.execution_events),
            )
            .where(OrchestrationRun.id == run.id, OrchestrationRun.organization_id == ctx.organization.id)
        )
    ).unique().scalar_one()
    return await _build_run_detail(db, loaded)
