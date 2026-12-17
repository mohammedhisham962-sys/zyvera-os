"""Central LangGraph-aligned workflow orchestrator coordinating all eight agents.

Drives tickets through explicit graph states, conditional retry/clarification
branches, PostgreSQL checkpoint persistence, isolated task workspaces, and
mandatory human approval gates. Every Ticket.status mutation goes strictly
through `app.services.ticket_workflow.apply_transition`.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Coroutine

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.agents.checkpoint import is_native_langgraph_available, postgres_checkpointer
from app.agents.tool_registry import SandboxedToolRunner
from app.agents.workers import AgentTaskInput, AgentTaskOutput, get_agent_worker
from app.core.rbac import Permission, Role
from app.core.vault import decrypt_secret
from app.models.agent_definition import AgentDefinition, AgentType, get_contract
from app.models.task_planning import (
    AgentExecutionEvent,
    AgentTaskAssignment,
    ExecutionPlan,
    ExecutionStatus,
    FailureRecord,
    OrchestrationRun,
    Subtask,
)
from app.models.ticket import Ticket
from app.models.ticket_approval import TicketApproval
from app.models.ticket_comment import TicketComment
from app.models.workspace import ProjectRepoConfig, TaskWorkspace
from app.services import workspace_engine
from app.services.audit import record_audit_log
from app.services.github_adapter import GitHubAdapter, GitHubIntegrationError, MockGitHubAdapter
from app.services.notifications import notify_organization_roles
from app.services.ticket_workflow import apply_transition

NodeHandler = Callable[["GraphRuntimeContext"], Coroutine[Any, Any, str]]

_AGENT_TYPE_ALIASES: dict[str, str] = {
    "project_manager": AgentType.PROJECT_MANAGER.value,
    "project manager": AgentType.PROJECT_MANAGER.value,
    "pm": AgentType.PROJECT_MANAGER.value,
    "ui_ux_designer": AgentType.UI_UX_DESIGNER.value,
    "ui/ux designer": AgentType.UI_UX_DESIGNER.value,
    "ui_ux": AgentType.UI_UX_DESIGNER.value,
    "ui/ux": AgentType.UI_UX_DESIGNER.value,
    "uiux": AgentType.UI_UX_DESIGNER.value,
    "designer": AgentType.UI_UX_DESIGNER.value,
    "ui_designer": AgentType.UI_UX_DESIGNER.value,
    "ux_designer": AgentType.UI_UX_DESIGNER.value,
    "frontend_developer": AgentType.FRONTEND_DEVELOPER.value,
    "frontend developer": AgentType.FRONTEND_DEVELOPER.value,
    "frontend": AgentType.FRONTEND_DEVELOPER.value,
    "frontend_engineer": AgentType.FRONTEND_DEVELOPER.value,
    "ui_developer": AgentType.FRONTEND_DEVELOPER.value,
    "backend_developer": AgentType.BACKEND_DEVELOPER.value,
    "backend developer": AgentType.BACKEND_DEVELOPER.value,
    "backend": AgentType.BACKEND_DEVELOPER.value,
    "backend_engineer": AgentType.BACKEND_DEVELOPER.value,
    "api_developer": AgentType.BACKEND_DEVELOPER.value,
    "database_engineer": AgentType.DATABASE_ENGINEER.value,
    "database engineer": AgentType.DATABASE_ENGINEER.value,
    "database": AgentType.DATABASE_ENGINEER.value,
    "db_engineer": AgentType.DATABASE_ENGINEER.value,
    "dba": AgentType.DATABASE_ENGINEER.value,
    "qa_engineer": AgentType.QA_ENGINEER.value,
    "qa engineer": AgentType.QA_ENGINEER.value,
    "qa": AgentType.QA_ENGINEER.value,
    "tester": AgentType.QA_ENGINEER.value,
    "quality_assurance": AgentType.QA_ENGINEER.value,
    "security_engineer": AgentType.SECURITY_ENGINEER.value,
    "security engineer": AgentType.SECURITY_ENGINEER.value,
    "security": AgentType.SECURITY_ENGINEER.value,
    "sec_engineer": AgentType.SECURITY_ENGINEER.value,
    "appsec": AgentType.SECURITY_ENGINEER.value,
    "devops_engineer": AgentType.DEVOPS_ENGINEER.value,
    "devops engineer": AgentType.DEVOPS_ENGINEER.value,
    "devops": AgentType.DEVOPS_ENGINEER.value,
    "release_engineer": AgentType.DEVOPS_ENGINEER.value,
    "sre": AgentType.DEVOPS_ENGINEER.value,
}


def _normalize_agent_type(raw_agent: Any) -> str:
    """Resolve varied LLM agent labels/aliases into canonical AgentType values."""
    text = str(raw_agent or "").strip().lower()
    if text in _AGENT_TYPE_ALIASES:
        return _AGENT_TYPE_ALIASES[text]
    slug = re.sub(r"[\s/\-]+", "_", text).strip("_")
    if slug in _AGENT_TYPE_ALIASES:
        return _AGENT_TYPE_ALIASES[slug]
    for candidate in AgentType:
        if candidate.value in slug:
            return candidate.value
    return AgentType.BACKEND_DEVELOPER.value


def _safe_estimated_minutes(raw_value: Any) -> int:
    if isinstance(raw_value, (int, float)) and not isinstance(raw_value, bool):
        return max(5, min(480, int(raw_value)))
    match = re.search(r"\d+", str(raw_value or ""))
    if match:
        return max(5, min(480, int(match.group(0))))
    return 45


def _coerce_str_list(raw_value: Any) -> list[str]:
    if raw_value is None:
        return []
    if isinstance(raw_value, str):
        stripped = raw_value.strip()
        return [stripped] if stripped else []
    if isinstance(raw_value, list):
        return [str(item) for item in raw_value if item is not None and str(item).strip()]
    return [str(raw_value)]


async def _materialize_run_workspace(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    project_id: uuid.UUID,
    ticket: Ticket,
    run_id: uuid.UUID,
) -> tuple[Path, str]:
    """Create or rehydrate an isolated task workspace directory from repository settings."""
    repo_cfg = (
        await db.execute(
            select(ProjectRepoConfig).where(
                ProjectRepoConfig.organization_id == organization_id,
                ProjectRepoConfig.project_id == project_id,
            )
        )
    ).scalar_one_or_none()

    remote_clone_url: str | None = None
    remote_token: str | None = None
    if repo_cfg and not repo_cfg.local_repo_path:
        if repo_cfg.repo_owner and repo_cfg.repo_name:
            remote_clone_url = f"https://github.com/{repo_cfg.repo_owner}/{repo_cfg.repo_name}.git"
        elif ticket.project.repository_url:
            remote_clone_url = ticket.project.repository_url
        if repo_cfg.auth_mode != "mock" and repo_cfg.encrypted_token:
            remote_token = decrypt_secret(repo_cfg.encrypted_token)

    return workspace_engine.create_isolated_workspace(
        organization_id=organization_id,
        project_id=project_id,
        ticket_id=ticket.id,
        ticket_number=ticket.ticket_number,
        run_id=run_id,
        source_local_repo=repo_cfg.local_repo_path if repo_cfg else None,
        remote_clone_url=remote_clone_url,
        remote_token=remote_token,
        default_branch=(repo_cfg.default_branch if repo_cfg else ticket.project.default_branch) or "main",
    )


@dataclass
class GraphRuntimeContext:
    """Mutable graph state persisted via PostgreSQL checkpoints at every superstep."""

    db: AsyncSession
    run: OrchestrationRun
    ticket: Ticket
    actor_user_id: uuid.UUID
    actor_role: Role
    actor_permissions: frozenset[Permission]
    workspace_dir: Path | None = None
    workspace_record: TaskWorkspace | None = None
    plan_record: ExecutionPlan | None = None
    subtasks: list[Subtask] = field(default_factory=list)
    prior_outputs: dict[str, Any] = field(default_factory=dict)
    rework_feedback: str | None = None
    step_counter: int = 0
    assignment_counter: int = 0
    last_checkpoint_id: str | None = None
    auto_approve_plan: bool = True
    require_deployment_gate: bool = True


async def _record_step_checkpoint(
    ctx: GraphRuntimeContext,
    *,
    node_name: str,
    status_value: str,
) -> None:
    ctx.step_counter += 1
    ctx.run.current_node = node_name
    ctx.run.status = status_value
    checkpoint_id = f"{int(time.time() * 1000):016d}-{ctx.step_counter:04d}-{uuid.uuid4().hex[:6]}"
    snapshot = {
        "run_id": str(ctx.run.id),
        "ticket_id": str(ctx.ticket.id),
        "ticket_status": ctx.ticket.status,
        "ticket_version": ctx.ticket.version,
        "current_node": node_name,
        "status": status_value,
        "retry_count": ctx.run.retry_count,
        "rework_feedback": ctx.rework_feedback,
        "prior_outputs": ctx.prior_outputs,
        "workspace_path": str(ctx.workspace_dir) if ctx.workspace_dir else None,
    }
    await postgres_checkpointer.aput(
        ctx.db,
        thread_id=ctx.run.thread_id,
        organization_id=ctx.run.organization_id,
        checkpoint_id=checkpoint_id,
        parent_checkpoint_id=ctx.last_checkpoint_id,
        checkpoint_state=snapshot,
        metadata={"source": "loop", "step": ctx.step_counter, "node": node_name},
    )
    await postgres_checkpointer.aput_writes(
        ctx.db,
        thread_id=ctx.run.thread_id,
        checkpoint_id=checkpoint_id,
        task_id=node_name,
        writes=[("current_node", node_name), ("ticket_status", ctx.ticket.status)],
    )
    ctx.last_checkpoint_id = checkpoint_id
    await ctx.db.flush()


async def _transition_ticket_safely(
    ctx: GraphRuntimeContext,
    *,
    target_status: str,
    reason: str | None = None,
) -> None:
    if ctx.ticket.status == target_status:
        return
    await apply_transition(
        ctx.db,
        ticket=ctx.ticket,
        project=ctx.ticket.project,
        actor_user_id=ctx.actor_user_id,
        role=Role.ADMIN if target_status in {"READY_TO_DEPLOY", "DEPLOYED"} and ctx.actor_role in {Role.SUPER_ADMIN, Role.ADMIN} else Role.PROJECT_MANAGER if ctx.actor_role not in {Role.SUPER_ADMIN, Role.ADMIN} else ctx.actor_role,
        permissions=frozenset({Permission.TICKET_MANAGE}),
        target_status=target_status,
        reason=reason,
        expected_version=int(ctx.ticket.version or 1),
    )


async def _execute_subtask(
    ctx: GraphRuntimeContext,
    *,
    subtask: Subtask,
) -> AgentTaskOutput:
    worker = get_agent_worker(subtask.agent_type)
    base_contract = get_contract(AgentType(subtask.agent_type))
    agent_def = (
        await ctx.db.execute(
            select(AgentDefinition).where(AgentDefinition.agent_type == subtask.agent_type)
        )
    ).scalar_one_or_none()
    effective_contract = base_contract
    if agent_def is not None:
        from dataclasses import replace

        effective_contract = replace(
            base_contract,
            allowed_tools=frozenset(agent_def.allowed_tools or base_contract.allowed_tools),
            restricted_tools=frozenset(agent_def.restricted_tools or base_contract.restricted_tools),
            retry_limit=int(agent_def.retry_limit or base_contract.retry_limit),
        )

    ctx.assignment_counter += 1
    assignment = AgentTaskAssignment(
        organization_id=ctx.run.organization_id,
        subtask_id=subtask.id,
        orchestration_run_id=ctx.run.id,
        agent_type=subtask.agent_type,
        sequence_order=ctx.assignment_counter,
        started_at=datetime.now(UTC),
        status=ExecutionStatus.RUNNING.value,
        retry_count=ctx.run.retry_count,
        max_retries=effective_contract.retry_limit,
    )
    ctx.db.add(assignment)
    subtask.status = ExecutionStatus.RUNNING.value
    await ctx.db.flush()

    tools = SandboxedToolRunner(
        db=ctx.db,
        organization_id=ctx.run.organization_id,
        orchestration_run_id=ctx.run.id,
        contract=effective_contract,
        workspace_dir=ctx.workspace_dir,
    )
    task_input = AgentTaskInput(
        organization_id=ctx.run.organization_id,
        project_id=ctx.run.project_id,
        ticket_id=ctx.ticket.id,
        task_id=subtask.id,
        orchestration_run_id=ctx.run.id,
        assigned_role=subtask.agent_type,
        requirement_context=f"{ctx.ticket.title}: {ctx.ticket.description}",
        project_context={"project_key": ctx.ticket.project.project_key, "name": ctx.ticket.project.name},
        prior_agent_outputs=ctx.prior_outputs,
        acceptance_criteria=list(subtask.acceptance_criteria or []),
        permitted_tools=sorted(worker.contract.allowed_tools),
        retry_attempt=ctx.run.retry_count,
        rework_feedback=ctx.rework_feedback,
    )

    output = await worker.run(ctx.db, task_input=task_input, tools=tools)
    assignment.status = output.status
    assignment.output = output.model_dump(mode="json")
    assignment.completed_at = datetime.now(UTC)
    subtask.status = output.status
    if output.status in {"completed", "awaiting_approval"}:
        subtask.completed_at = datetime.now(UTC)
    ctx.prior_outputs[subtask.agent_type] = output.model_dump(mode="json")
    await ctx.db.flush()
    return output


async def _node_receive_ticket_event(ctx: GraphRuntimeContext) -> str:
    workspace_dir, branch_name = await _materialize_run_workspace(
        ctx.db,
        organization_id=ctx.run.organization_id,
        project_id=ctx.run.project_id,
        ticket=ctx.ticket,
        run_id=ctx.run.id,
    )
    ctx.workspace_dir = workspace_dir
    ws = TaskWorkspace(
        organization_id=ctx.run.organization_id,
        project_id=ctx.run.project_id,
        ticket_id=ctx.ticket.id,
        orchestration_run_id=ctx.run.id,
        branch_name=branch_name,
        workspace_path=str(workspace_dir),
        status="active",
    )
    ctx.db.add(ws)
    ctx.workspace_record = ws

    if ctx.ticket.status == "SUBMITTED":
        await _transition_ticket_safely(
            ctx, target_status="TRIAGE", reason="Autonomous orchestrator initiated ticket triage"
        )
    elif ctx.ticket.status == "IN_PROGRESS":
        await _record_step_checkpoint(ctx, node_name="receive_ticket_event", status_value=ExecutionStatus.RUNNING.value)
        return "plan_ticket"
    await _record_step_checkpoint(ctx, node_name="receive_ticket_event", status_value=ExecutionStatus.RUNNING.value)
    return "plan_ticket"


async def _node_plan_ticket(ctx: GraphRuntimeContext) -> str:
    pm_task_id = uuid.uuid4()
    plan_subtask = Subtask(
        id=pm_task_id,
        organization_id=ctx.run.organization_id,
        plan_id=uuid.uuid4(),  # replaced below after plan creation
        sequence_order=0,
        title="Analyze ticket and build project execution plan",
        agent_type=AgentType.PROJECT_MANAGER.value,
        depends_on=[],
        acceptance_criteria=["Classify ticket and emit ordered subtasks or clarification questions"],
        estimated_minutes=20,
        status=ExecutionStatus.PENDING.value,
    )
    # Create plan container first so FK on subtasks is valid
    existing_max_version = (
        await ctx.db.execute(
            select(func.coalesce(func.max(ExecutionPlan.version), 0)).where(
                ExecutionPlan.orchestration_run_id == ctx.run.id
            )
        )
    ).scalar_one()
    plan_record = ExecutionPlan(
        organization_id=ctx.run.organization_id,
        orchestration_run_id=ctx.run.id,
        ticket_id=ctx.ticket.id,
        version=int(existing_max_version or 0) + 1,
        plan_hash="pending",
        needs_clarification=False,
        plan_summary="Pending Project Manager analysis.",
        plan_json={},
    )
    ctx.db.add(plan_record)
    await ctx.db.flush()
    plan_subtask.plan_id = plan_record.id
    ctx.db.add(plan_subtask)
    await ctx.db.flush()

    pm_output = await _execute_subtask(ctx, subtask=plan_subtask)
    details = pm_output.detailed_result
    needs_clarification = pm_output.status == "needs_clarification" or bool(details.get("needs_clarification"))
    questions = details.get("clarification_questions") or []
    question_text = "; ".join(str(q) for q in questions) if questions else None

    plan_json = {
        "ticket_classification": details.get("ticket_classification", ctx.ticket.ticket_type),
        "complexity": details.get("complexity", "MEDIUM"),
        "summary": pm_output.summary,
        "subtasks": details.get("subtasks", []),
    }
    plan_hash = hashlib.sha256(json.dumps(plan_json, sort_keys=True).encode("utf-8")).hexdigest()
    plan_record.plan_hash = plan_hash
    plan_record.needs_clarification = needs_clarification
    plan_record.clarification_question = question_text
    plan_record.plan_summary = pm_output.summary
    plan_record.plan_json = plan_json
    ctx.run.plan_hash = plan_hash
    ctx.plan_record = plan_record

    if needs_clarification:
        q_body = question_text or "Please clarify acceptance criteria before engineering work begins."
        ctx.db.add(
            TicketComment(
                organization_id=ctx.run.organization_id,
                ticket_id=ctx.ticket.id,
                author_id=ctx.actor_user_id,
                body=q_body,
                visibility="public",
                comment_type="CLARIFICATION_REQUEST",
            )
        )
        await _transition_ticket_safely(ctx, target_status="AWAITING_CLARIFICATION", reason=q_body)
        await notify_organization_roles(
            ctx.db,
            organization_id=ctx.run.organization_id,
            roles={Role.CLIENT_ADMIN.value, Role.CLIENT_MEMBER.value},
            event_type="clarification_requested",
            title=f"Clarification needed: {ctx.ticket.ticket_number}",
            message=q_body,
            ticket_id=ctx.ticket.id,
        )
        await _record_step_checkpoint(
            ctx, node_name="plan_ticket", status_value=ExecutionStatus.NEEDS_CLARIFICATION.value
        )
        return "__END__"

    raw_subtasks = details.get("subtasks") or []
    if isinstance(raw_subtasks, dict):
        raw_subtasks = [raw_subtasks]
    elif not isinstance(raw_subtasks, list):
        raw_subtasks = []

    created_subtasks: list[Subtask] = []
    for idx, raw_item in enumerate(raw_subtasks, start=1):
        st = {"title": raw_item} if isinstance(raw_item, str) else raw_item
        if not isinstance(st, dict):
            continue
        agent_val = _normalize_agent_type(
            st.get("agent") or st.get("agent_type") or st.get("role") or st.get("assignee")
        )
        subtask = Subtask(
            organization_id=ctx.run.organization_id,
            plan_id=plan_record.id,
            sequence_order=idx,
            title=str(st.get("title") or f"Step {idx}")[:255],
            agent_type=agent_val,
            depends_on=_coerce_str_list(st.get("depends_on")),
            acceptance_criteria=_coerce_str_list(st.get("acceptance_criteria")),
            estimated_minutes=_safe_estimated_minutes(st.get("estimated_minutes")),
            status=ExecutionStatus.PENDING.value,
        )
        ctx.db.add(subtask)
        created_subtasks.append(subtask)
    ctx.subtasks = created_subtasks
    await ctx.db.flush()

    if ctx.ticket.status in {"TRIAGE", "IN_PROGRESS"}:
        if ctx.ticket.status == "TRIAGE":
            await _transition_ticket_safely(ctx, target_status="PLANNED", reason="Project plan produced by PM Agent")
    if ctx.auto_approve_plan:
        if ctx.ticket.status == "PLANNED":
            await _transition_ticket_safely(
                ctx,
                target_status="APPROVED_FOR_DEVELOPMENT",
                reason="Execution plan authorized for development",
            )
        await _record_step_checkpoint(ctx, node_name="plan_ticket", status_value=ExecutionStatus.RUNNING.value)
        return "execute_design_and_build"

    ctx.db.add(
        TicketApproval(
            organization_id=ctx.run.organization_id,
            ticket_id=ctx.ticket.id,
            orchestration_run_id=ctx.run.id,
            approval_type="PLAN_APPROVAL",
            status="pending",
            deliverable_version=int(ctx.ticket.version or 1),
            deliverable_ref=plan_hash,
            summary=pm_output.summary,
            requested_by=ctx.actor_user_id,
        )
    )
    await _record_step_checkpoint(ctx, node_name="plan_ticket", status_value=ExecutionStatus.AWAITING_APPROVAL.value)
    return "__END__"


async def _node_execute_design_and_build(ctx: GraphRuntimeContext) -> str:
    await _transition_ticket_safely(
        ctx, target_status="IN_PROGRESS", reason="Specialized engineering agents executing plan in sandbox"
    )
    build_agent_set = {
        AgentType.UI_UX_DESIGNER.value,
        AgentType.DATABASE_ENGINEER.value,
        AgentType.BACKEND_DEVELOPER.value,
        AgentType.FRONTEND_DEVELOPER.value,
    }
    build_tasks = [s for s in ctx.subtasks if s.agent_type in build_agent_set]
    if not any(
        s.agent_type in {AgentType.BACKEND_DEVELOPER.value, AgentType.FRONTEND_DEVELOPER.value}
        for s in build_tasks
    ):
        fallback = Subtask(
            organization_id=ctx.run.organization_id,
            plan_id=ctx.plan_record.id,  # type: ignore[union-attr]
            sequence_order=len(ctx.subtasks) + 1,
            title="Implement requested ticket deliverable",
            agent_type=AgentType.BACKEND_DEVELOPER.value,
            depends_on=[],
            status=ExecutionStatus.PENDING.value,
        )
        ctx.db.add(fallback)
        await ctx.db.flush()
        ctx.subtasks.append(fallback)
        build_tasks.append(fallback)

    # Topological execution honoring `depends_on` task titles, breaking any cycle by sequence_order.
    remaining = sorted(build_tasks, key=lambda s: int(s.sequence_order or 0))
    completed_titles: set[str] = {
        s.title for s in ctx.subtasks if s.status == ExecutionStatus.COMPLETED.value
    }
    while remaining:
        progressed = False
        for idx, candidate in enumerate(remaining):
            deps = [str(d) for d in (candidate.depends_on or [])]
            if all(d in completed_titles or not any(r.title == d for r in remaining) for d in deps):
                await _execute_subtask(ctx, subtask=candidate)
                completed_titles.add(candidate.title)
                remaining.pop(idx)
                progressed = True
                break
        if not progressed:
            nxt = remaining.pop(0)
            await _execute_subtask(ctx, subtask=nxt)
            completed_titles.add(nxt.title)

    if ctx.workspace_dir and ctx.workspace_record:
        diff_text, changed = workspace_engine.workspace_git_diff(ctx.workspace_dir)
        ctx.workspace_record.diff_summary = diff_text
        ctx.workspace_record.changed_files = changed
        ctx.workspace_record.status = "modified"

    await _record_step_checkpoint(ctx, node_name="execute_design_and_build", status_value=ExecutionStatus.RUNNING.value)
    return "verify_qa_and_security"


async def _agent_retry_limit(db: AsyncSession, agent_type: str, default: int = 3) -> int:
    row = (
        await db.execute(select(AgentDefinition.retry_limit).where(AgentDefinition.agent_type == agent_type))
    ).scalar_one_or_none()
    return max(0, int(row)) if row is not None else default


async def _node_verify_qa_and_security(ctx: GraphRuntimeContext) -> str:
    await _transition_ticket_safely(
        ctx, target_status="CODE_REVIEW", reason="Engineering changes ready for automated QA & code review"
    )
    await _transition_ticket_safely(
        ctx, target_status="TESTING", reason="QA Engineer executing sandbox verification tests"
    )

    qa_subtasks = sorted(
        [s for s in ctx.subtasks if s.agent_type == AgentType.QA_ENGINEER.value],
        key=lambda s: int(s.sequence_order or 0),
    )
    if not qa_subtasks:
        qa_st = Subtask(
            organization_id=ctx.run.organization_id,
            plan_id=ctx.plan_record.id,  # type: ignore[union-attr]
            sequence_order=len(ctx.subtasks) + 1,
            title="Execute QA verification suite",
            agent_type=AgentType.QA_ENGINEER.value,
            depends_on=[],
            status=ExecutionStatus.PENDING.value,
        )
        ctx.db.add(qa_st)
        await ctx.db.flush()
        ctx.subtasks.append(qa_st)
        qa_subtasks = [qa_st]

    qa_retry_budget = await _agent_retry_limit(ctx.db, AgentType.QA_ENGINEER.value, default=3)
    qa_failed_out: AgentTaskOutput | None = None
    qa_failed_subtask: Subtask | None = None
    test_outputs: list[str] = []
    for qa_st in qa_subtasks:
        qa_out = await _execute_subtask(ctx, subtask=qa_st)
        if qa_out.test_evidence:
            raw_ev = str(qa_out.test_evidence.get("stdout") or qa_out.test_evidence.get("stderr") or "").strip()
            if raw_ev:
                test_outputs.append(raw_ev)
        if qa_out.status == "failed":
            qa_failed_out = qa_out
            qa_failed_subtask = qa_st
            break
    if ctx.workspace_record and test_outputs:
        ctx.workspace_record.test_output = "\n---\n".join(test_outputs)[:6000]

    if qa_failed_out is not None and qa_failed_subtask is not None:
        can_retry = ctx.run.retry_count < qa_retry_budget
        ctx.db.add(
            FailureRecord(
                organization_id=ctx.run.organization_id,
                orchestration_run_id=ctx.run.id,
                subtask_id=qa_failed_subtask.id,
                agent_type=AgentType.QA_ENGINEER.value,
                error_type="qa_test_failure",
                error_message="; ".join(qa_failed_out.blockers) or qa_failed_out.summary,
                handled_by="orchestrator",
                triggered_retry=can_retry,
            )
        )
        if can_retry:
            ctx.run.retry_count += 1
            ctx.rework_feedback = qa_failed_out.summary
            await _transition_ticket_safely(
                ctx, target_status="IN_PROGRESS", reason=f"QA failure returned for rework (attempt {ctx.run.retry_count})"
            )
            await _record_step_checkpoint(ctx, node_name="verify_qa_and_security", status_value=ExecutionStatus.RUNNING.value)
            return "execute_design_and_build"

        await _transition_ticket_safely(
            ctx, target_status="BLOCKED", reason="QA verification failed after maximum retry budget"
        )
        ctx.run.error_message = "QA verification failed after max retries."
        ctx.run.completed_at = datetime.now(UTC)
        await _record_step_checkpoint(ctx, node_name="verify_qa_and_security", status_value=ExecutionStatus.FAILED.value)
        return "__END__"

    if ctx.workspace_record:
        ctx.workspace_record.status = "tested"

    await _transition_ticket_safely(
        ctx, target_status="SECURITY_REVIEW", reason="Security Engineer reviewing workspace diff and static scan"
    )
    sec_subtasks = sorted(
        [s for s in ctx.subtasks if s.agent_type == AgentType.SECURITY_ENGINEER.value],
        key=lambda s: int(s.sequence_order or 0),
    )
    if not sec_subtasks:
        sec_st = Subtask(
            organization_id=ctx.run.organization_id,
            plan_id=ctx.plan_record.id,  # type: ignore[union-attr]
            sequence_order=len(ctx.subtasks) + 1,
            title="Audit deliverable for OWASP and secret exposure",
            agent_type=AgentType.SECURITY_ENGINEER.value,
            depends_on=[],
            status=ExecutionStatus.PENDING.value,
        )
        ctx.db.add(sec_st)
        await ctx.db.flush()
        ctx.subtasks.append(sec_st)
        sec_subtasks = [sec_st]

    sec_retry_budget = await _agent_retry_limit(ctx.db, AgentType.SECURITY_ENGINEER.value, default=2)
    sec_failed_out: AgentTaskOutput | None = None
    sec_failed_subtask: Subtask | None = None
    for sec_st in sec_subtasks:
        sec_out = await _execute_subtask(ctx, subtask=sec_st)
        if sec_out.status == "failed":
            sec_failed_out = sec_out
            sec_failed_subtask = sec_st
            break

    if sec_failed_out is not None and sec_failed_subtask is not None:
        can_retry = ctx.run.retry_count < sec_retry_budget
        ctx.db.add(
            FailureRecord(
                organization_id=ctx.run.organization_id,
                orchestration_run_id=ctx.run.id,
                subtask_id=sec_failed_subtask.id,
                agent_type=AgentType.SECURITY_ENGINEER.value,
                error_type="security_gate_blocked",
                error_message=sec_failed_out.summary,
                handled_by="orchestrator",
                triggered_retry=can_retry,
            )
        )
        if can_retry:
            ctx.run.retry_count += 1
            ctx.rework_feedback = sec_failed_out.summary
            await _transition_ticket_safely(
                ctx, target_status="IN_PROGRESS", reason=f"Security findings returned for remediation (attempt {ctx.run.retry_count})"
            )
            await _record_step_checkpoint(ctx, node_name="verify_qa_and_security", status_value=ExecutionStatus.RUNNING.value)
            return "execute_design_and_build"

        await _transition_ticket_safely(
            ctx, target_status="BLOCKED", reason="Security findings remain unresolved after retry limit"
        )
        ctx.run.error_message = sec_failed_out.summary
        ctx.run.completed_at = datetime.now(UTC)
        await _record_step_checkpoint(ctx, node_name="verify_qa_and_security", status_value=ExecutionStatus.FAILED.value)
        return "__END__"

    await _record_step_checkpoint(ctx, node_name="verify_qa_and_security", status_value=ExecutionStatus.RUNNING.value)
    return "prepare_release_and_client_gate"


async def _node_prepare_release_and_client_gate(ctx: GraphRuntimeContext) -> str:
    devops_subtasks = sorted(
        [s for s in ctx.subtasks if s.agent_type == AgentType.DEVOPS_ENGINEER.value],
        key=lambda s: int(s.sequence_order or 0),
    )
    if not devops_subtasks:
        ops_st = Subtask(
            organization_id=ctx.run.organization_id,
            plan_id=ctx.plan_record.id,  # type: ignore[union-attr]
            sequence_order=len(ctx.subtasks) + 1,
            title="Prepare commit, PR metadata, and rollback checklist",
            agent_type=AgentType.DEVOPS_ENGINEER.value,
            depends_on=[],
            status=ExecutionStatus.PENDING.value,
        )
        ctx.db.add(ops_st)
        await ctx.db.flush()
        ctx.subtasks.append(ops_st)
        devops_subtasks = [ops_st]

    ops_out: AgentTaskOutput | None = None
    for ops_st in devops_subtasks:
        ops_out = await _execute_subtask(ctx, subtask=ops_st)
    assert ops_out is not None
    commit_info = ops_out.detailed_result.get("commit") or {}
    commit_sha = str(commit_info.get("commit_sha") or "")

    # Prepare PR through GitHub adapter (real if non-mock configured, explicit MockGitHubAdapter otherwise).
    repo_cfg = (
        await ctx.db.execute(
            select(ProjectRepoConfig).where(
                ProjectRepoConfig.organization_id == ctx.run.organization_id,
                ProjectRepoConfig.project_id == ctx.run.project_id,
            )
        )
    ).scalar_one_or_none()
    if ctx.workspace_record:
        ctx.workspace_record.commit_sha = commit_sha or None
        ctx.workspace_record.status = "committed"
        if repo_cfg and repo_cfg.repo_owner and repo_cfg.repo_name:
            if repo_cfg.auth_mode != "mock":
                token = decrypt_secret(repo_cfg.encrypted_token) if repo_cfg.encrypted_token else None
                if not token:
                    err_msg = "GitHub access token is missing for non-mock repository configuration."
                    ctx.workspace_record.status = "push_failed"
                    ctx.run.error_message = err_msg
                    ctx.run.metadata_json = {**ctx.run.metadata_json, "github_pr_error": err_msg}
                    ctx.run.completed_at = datetime.now(UTC)
                    ctx.db.add(
                        FailureRecord(
                            organization_id=ctx.run.organization_id,
                            orchestration_run_id=ctx.run.id,
                            subtask_id=devops_subtasks[-1].id,
                            agent_type=AgentType.DEVOPS_ENGINEER.value,
                            error_type="github_credentials_missing",
                            error_message=err_msg,
                            handled_by="orchestrator",
                            triggered_retry=False,
                        )
                    )
                    await _record_step_checkpoint(
                        ctx,
                        node_name="prepare_release_and_client_gate",
                        status_value=ExecutionStatus.FAILED.value,
                    )
                    return "__END__"

                adapter = GitHubAdapter(owner=repo_cfg.repo_owner, repo=repo_cfg.repo_name, token=token)
                try:
                    if ctx.workspace_dir:
                        workspace_engine.push_workspace_branch(
                            ctx.workspace_dir,
                            owner=repo_cfg.repo_owner,
                            repo=repo_cfg.repo_name,
                            branch_name=ctx.workspace_record.branch_name,
                            token=token,
                            protected_branches={repo_cfg.default_branch},
                        )
                    pr = await adapter.create_pull_request(
                        title=f"[{ctx.ticket.ticket_number}] {ctx.ticket.title}",
                        body=ops_out.summary,
                        head_branch=ctx.workspace_record.branch_name,
                        base_branch=repo_cfg.default_branch,
                    )
                    ctx.workspace_record.pr_number = pr.number
                    ctx.workspace_record.pr_url = pr.html_url
                    ctx.workspace_record.is_mock_pr = False
                    ctx.workspace_record.pr_state = pr.state
                    ctx.workspace_record.pr_merged = False
                    ctx.workspace_record.pr_synced_at = datetime.now(UTC)
                    ctx.workspace_record.status = "pr_opened"
                except (GitHubIntegrationError, RuntimeError, workspace_engine.WorkspaceSecurityError) as exc:
                    err_msg = str(exc)[:1800]
                    ctx.workspace_record.status = "push_failed"
                    ctx.run.error_message = err_msg
                    ctx.run.metadata_json = {**ctx.run.metadata_json, "github_pr_error": err_msg}
                    ctx.run.completed_at = datetime.now(UTC)
                    ctx.db.add(
                        FailureRecord(
                            organization_id=ctx.run.organization_id,
                            orchestration_run_id=ctx.run.id,
                            subtask_id=devops_subtasks[-1].id,
                            agent_type=AgentType.DEVOPS_ENGINEER.value,
                            error_type="github_delivery_error",
                            error_message=err_msg,
                            handled_by="orchestrator",
                            triggered_retry=False,
                        )
                    )
                    await _record_step_checkpoint(
                        ctx,
                        node_name="prepare_release_and_client_gate",
                        status_value=ExecutionStatus.FAILED.value,
                    )
                    return "__END__"
            else:
                mock_adapter = MockGitHubAdapter(
                    owner=repo_cfg.repo_owner,
                    repo=repo_cfg.repo_name,
                    default_branch=repo_cfg.default_branch,
                )
                pr = await mock_adapter.create_pull_request(
                    title=f"[{ctx.ticket.ticket_number}] {ctx.ticket.title}",
                    body=ops_out.summary,
                    head_branch=ctx.workspace_record.branch_name,
                    base_branch=repo_cfg.default_branch,
                )
                ctx.workspace_record.pr_number = pr.number
                ctx.workspace_record.pr_url = pr.html_url
                ctx.workspace_record.is_mock_pr = True
                ctx.workspace_record.pr_state = pr.state
                ctx.workspace_record.pr_merged = False
                ctx.workspace_record.pr_synced_at = datetime.now(UTC)

    await _transition_ticket_safely(
        ctx, target_status="CLIENT_REVIEW", reason="QA and Security passed; deliverable prepared for client review"
    )

    ctx.db.add(
        TicketApproval(
            organization_id=ctx.run.organization_id,
            ticket_id=ctx.ticket.id,
            orchestration_run_id=ctx.run.id,
            approval_type="CLIENT_REVIEW",
            status="pending",
            deliverable_version=int(ctx.ticket.version or 1),
            deliverable_ref=(ctx.workspace_record.commit_sha if ctx.workspace_record else None) or ctx.run.plan_hash,
            summary=ops_out.summary,
            requested_by=ctx.actor_user_id,
        )
    )
    await notify_organization_roles(
        ctx.db,
        organization_id=ctx.run.organization_id,
        roles={Role.CLIENT_ADMIN.value, Role.CLIENT_MEMBER.value},
        event_type="client_review_ready",
        title=f"Ready for Client Review: {ctx.ticket.ticket_number}",
        message=f"Deliverable v{ctx.ticket.version} passed QA and Security review and is awaiting your sign-off.",
        ticket_id=ctx.ticket.id,
    )
    await _record_step_checkpoint(
        ctx,
        node_name="prepare_release_and_client_gate",
        status_value=ExecutionStatus.AWAITING_APPROVAL.value,
    )
    return "__END__"


_GRAPH_NODES: dict[str, NodeHandler] = {
    "receive_ticket_event": _node_receive_ticket_event,
    "plan_ticket": _node_plan_ticket,
    "execute_design_and_build": _node_execute_design_and_build,
    "verify_qa_and_security": _node_verify_qa_and_security,
    "prepare_release_and_client_gate": _node_prepare_release_and_client_gate,
}


async def start_ticket_orchestration(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    ticket_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    actor_role: Role,
    actor_permissions: frozenset[Permission],
    auto_approve_plan: bool = True,
) -> OrchestrationRun:
    """Execute the stateful orchestrator graph from ticket intake through client review gate."""
    ticket = (
        await db.execute(
            select(Ticket)
            .options(joinedload(Ticket.project))
            .where(Ticket.id == ticket_id, Ticket.organization_id == organization_id)
            .with_for_update(of=Ticket)
        )
    ).unique().scalar_one()

    allowed_start_statuses = {"SUBMITTED", "TRIAGE", "PLANNED", "APPROVED_FOR_DEVELOPMENT", "IN_PROGRESS"}
    if ticket.status not in allowed_start_statuses:
        raise ValueError(
            f"Ticket '{ticket.ticket_number}' cannot start autonomous orchestration while in status '{ticket.status}'."
        )

    active_run = (
        await db.execute(
            select(OrchestrationRun).where(
                OrchestrationRun.organization_id == organization_id,
                OrchestrationRun.ticket_id == ticket.id,
                OrchestrationRun.status.in_(
                    [
                        ExecutionStatus.RUNNING.value,
                        ExecutionStatus.PENDING.value,
                        ExecutionStatus.NEEDS_CLARIFICATION.value,
                    ]
                ),
            )
        )
    ).scalar_one_or_none()
    if active_run is not None:
        raise ValueError(
            f"An active orchestration run ({active_run.id}) already exists with status '{active_run.status}'."
        )

    native_ok, native_reason = is_native_langgraph_available()
    run = OrchestrationRun(
        organization_id=organization_id,
        project_id=ticket.project_id,
        ticket_id=ticket.id,
        initiated_by=actor_user_id,
        thread_id=f"org-{organization_id}-ticket-{ticket.id}-{uuid.uuid4().hex[:8]}",
        engine_mode="langgraph_native" if native_ok else "langgraph_compatible_fallback",
        status=ExecutionStatus.RUNNING.value,
        current_node="receive_ticket_event",
        metadata_json={
            "native_langgraph_available": native_ok,
            "native_langgraph_note": native_reason,
        },
    )
    db.add(run)
    await db.flush()

    ctx = GraphRuntimeContext(
        db=db,
        run=run,
        ticket=ticket,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        actor_permissions=actor_permissions,
        auto_approve_plan=auto_approve_plan,
    )

    current_node = "receive_ticket_event"
    max_hops = 20
    hops = 0
    while current_node != "__END__":
        hops += 1
        if hops > max_hops:
            run.status = ExecutionStatus.FAILED.value
            run.error_message = "Orchestrator exceeded maximum graph superstep limit."
            run.completed_at = datetime.now(UTC)
            break
        handler = _GRAPH_NODES[current_node]
        current_node = await handler(ctx)

    if run.status in {ExecutionStatus.COMPLETED.value, ExecutionStatus.FAILED.value, ExecutionStatus.AWAITING_APPROVAL.value} and run.completed_at is None:
        run.completed_at = datetime.now(UTC)

    await record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="orchestration.run_progressed",
        entity_type="orchestration_run",
        entity_id=run.id,
        metadata={"ticket_id": str(ticket.id), "status": run.status, "node": run.current_node},
    )
    await db.flush()
    return run


async def resume_orchestration_after_clarification(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    run_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    actor_role: Role,
    actor_permissions: frozenset[Permission],
    clarification_answer: str,
) -> OrchestrationRun:
    """Restore durable PostgreSQL checkpoint and continue orchestration after clarification."""
    run = (
        await db.execute(
            select(OrchestrationRun).where(
                OrchestrationRun.id == run_id,
                OrchestrationRun.organization_id == organization_id,
            )
        )
    ).scalar_one()
    ckpt = await postgres_checkpointer.aget_tuple(
        db, thread_id=run.thread_id, organization_id=organization_id
    )
    if ckpt is None:
        raise ValueError("No durable checkpoint found for this organization and orchestration thread.")

    ticket = (
        await db.execute(
            select(Ticket)
            .options(joinedload(Ticket.project))
            .where(Ticket.id == run.ticket_id, Ticket.organization_id == organization_id)
            .with_for_update(of=Ticket)
        )
    ).unique().scalar_one()

    snapshot = ckpt.checkpoint.get("channel_values") or {}
    ws_path = snapshot.get("workspace_path")
    ws_dir = Path(ws_path) if ws_path else None
    ws_record = (
        await db.execute(select(TaskWorkspace).where(TaskWorkspace.orchestration_run_id == run.id))
    ).scalar_one_or_none()
    if ws_dir is None or not ws_dir.exists():
        ws_dir, new_branch = await _materialize_run_workspace(
            db,
            organization_id=organization_id,
            project_id=run.project_id,
            ticket=ticket,
            run_id=run.id,
        )
        if ws_record is not None:
            ws_record.workspace_path = str(ws_dir)
            if not ws_record.branch_name:
                ws_record.branch_name = new_branch

    if ticket.status == "AWAITING_CLARIFICATION":
        await apply_transition(
            db,
            ticket=ticket,
            project=ticket.project,
            actor_user_id=actor_user_id,
            role=actor_role,
            permissions=actor_permissions,
            target_status="TRIAGE",
            reason=clarification_answer,
            expected_version=int(ticket.version or 1),
        )
    ticket.description = f"{ticket.description}\n\n[Clarification Resolved]: {clarification_answer}"
    run.status = ExecutionStatus.RUNNING.value

    prior_assign_count = (
        await db.execute(
            select(AgentTaskAssignment.id).where(AgentTaskAssignment.orchestration_run_id == run.id)
        )
    ).scalars().all()
    ctx = GraphRuntimeContext(
        db=db,
        run=run,
        ticket=ticket,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        actor_permissions=actor_permissions,
        workspace_dir=ws_dir,
        workspace_record=ws_record,
        prior_outputs=dict(snapshot.get("prior_outputs") or {}),
        step_counter=int(ckpt.metadata.get("step", 1)),
        assignment_counter=len(prior_assign_count),
        last_checkpoint_id=ckpt.checkpoint_id,
    )

    current_node = "plan_ticket"
    hops = 0
    while current_node != "__END__" and hops < 20:
        hops += 1
        current_node = await _GRAPH_NODES[current_node](ctx)
    if run.status in {ExecutionStatus.COMPLETED.value, ExecutionStatus.FAILED.value, ExecutionStatus.AWAITING_APPROVAL.value} and run.completed_at is None:
        run.completed_at = datetime.now(UTC)
    await db.flush()
    return run
