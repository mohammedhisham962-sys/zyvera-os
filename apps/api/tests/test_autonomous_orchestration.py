"""End-to-end tests for AI gateway, 8-agent workforce, LangGraph-compatible orchestrator,
durable PostgreSQL checkpointing, sandboxed workspaces, QA rework loops, and release gates.
"""

from __future__ import annotations

import subprocess
import uuid
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agents.checkpoint import postgres_checkpointer
from app.agents.tool_registry import SandboxedToolRunner, ToolPermissionError
from app.core.config import get_settings
from app.core.rbac import Role
from app.core.security import hash_password, token_revocation_store
from app.db.session import get_db, set_rls_bypass
from app.main import create_app
from app.models import (
    AgentExecutionEvent,
    AgentTaskAssignment,
    AuditLog,
    ExecutionPlan,
    FailureRecord,
    Membership,
    Notification,
    OrchestrationRun,
    Organization,
    OrganizationInvitation,
    Project,
    ProjectMember,
    ProjectRepoConfig,
    Subtask,
    TaskWorkspace,
    Ticket,
    TicketApproval,
    TicketComment,
    TicketTransition,
    User,
)
from app.models.agent_definition import AgentType, get_contract
from app.services.workspace_engine import WorkspaceSecurityError, read_workspace_file


@pytest.fixture
async def orch_ctx():
    """Isolated FastAPI test client and DB session factory with complete cleanup."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    org_ids: list[uuid.UUID] = []
    user_ids: list[uuid.UUID] = []
    thread_ids: list[str] = []
    app = create_app()

    async def override_get_db():
        async with session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = override_get_db
    token_revocation_store.clear()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        yield {
            "client": client,
            "session_factory": session_factory,
            "org_ids": org_ids,
            "user_ids": user_ids,
            "thread_ids": thread_ids,
        }

    token_revocation_store.clear()
    app.dependency_overrides.clear()

    async with session_factory() as cleanup:
        await set_rls_bypass(cleanup, True)
        if thread_ids:
            await cleanup.execute(text("DELETE FROM checkpoint_writes WHERE thread_id = ANY(:t)"), {"t": thread_ids})
            await cleanup.execute(text("DELETE FROM checkpoints WHERE thread_id = ANY(:t)"), {"t": thread_ids})
        if org_ids:
            await cleanup.execute(delete(AgentExecutionEvent).where(AgentExecutionEvent.organization_id.in_(org_ids)))
            await cleanup.execute(delete(FailureRecord).where(FailureRecord.organization_id.in_(org_ids)))
            await cleanup.execute(delete(AgentTaskAssignment).where(AgentTaskAssignment.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Subtask).where(Subtask.organization_id.in_(org_ids)))
            await cleanup.execute(delete(ExecutionPlan).where(ExecutionPlan.organization_id.in_(org_ids)))
            await cleanup.execute(delete(TaskWorkspace).where(TaskWorkspace.organization_id.in_(org_ids)))
            await cleanup.execute(delete(OrchestrationRun).where(OrchestrationRun.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Notification).where(Notification.organization_id.in_(org_ids)))
            await cleanup.execute(delete(TicketApproval).where(TicketApproval.organization_id.in_(org_ids)))
            await cleanup.execute(delete(TicketTransition).where(TicketTransition.organization_id.in_(org_ids)))
            await cleanup.execute(delete(TicketComment).where(TicketComment.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Ticket).where(Ticket.organization_id.in_(org_ids)))
            await cleanup.execute(delete(ProjectRepoConfig).where(ProjectRepoConfig.organization_id.in_(org_ids)))
            await cleanup.execute(delete(ProjectMember).where(ProjectMember.organization_id.in_(org_ids)))
            await cleanup.execute(delete(OrganizationInvitation).where(OrganizationInvitation.organization_id.in_(org_ids)))
            await cleanup.execute(delete(AuditLog).where(AuditLog.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Project).where(Project.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Membership).where(Membership.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Organization).where(Organization.id.in_(org_ids)))
        if user_ids:
            await cleanup.execute(delete(Membership).where(Membership.user_id.in_(user_ids)))
            await cleanup.execute(delete(User).where(User.id.in_(user_ids)))
        await cleanup.commit()

    await engine.dispose()


async def _add_user(ctx: dict, org_id: uuid.UUID, role: Role, prefix: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4().hex[:8]
    pw = f"OrchPass!{uid}"
    email = f"{prefix}.{uid}@example.com"
    async with ctx["session_factory"]() as session:
        await set_rls_bypass(session, True)
        user = User(
            email=email,
            full_name=f"{prefix} User",
            password_hash=hash_password(pw),
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()
        session.add(Membership(organization_id=org_id, user_id=user.id, role=role.value))
        await session.commit()
        ctx["user_ids"].append(user.id)
    login = await ctx["client"].post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200
    return user.id, login.json()["access_token"]


async def test_agents_ai_gateway_and_tool_permissions(orch_ctx, tmp_path: Path) -> None:
    """Verify 8-agent seeding, encrypted AI provider config, and sandbox/tool enforcement."""
    client: AsyncClient = orch_ctx["client"]
    uid = uuid.uuid4().hex[:8]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"cadmin.{uid}@example.com",
            "full_name": "Client Owner",
            "password": f"ClientPass!{uid}",
            "organization_name": f"Agent Org {uid}",
            "organization_slug": f"agent-org-{uid}",
        },
    )
    assert reg.status_code == 201
    org_id = reg.json()["organization"]["id"]
    cadmin_tok = reg.json()["access_token"]
    orch_ctx["org_ids"].append(uuid.UUID(org_id))
    orch_ctx["user_ids"].append(uuid.UUID(reg.json()["user"]["id"]))

    _, admin_tok = await _add_user(orch_ctx, uuid.UUID(org_id), Role.ADMIN, "admin")

    # All 8 specialized agents load cleanly
    agents_res = await client.get("/api/v1/agents", headers={"Authorization": f"Bearer {cadmin_tok}"})
    assert agents_res.status_code == 200
    assert len(agents_res.json()) == 8
    assert {a["agent_type"] for a in agents_res.json()} == {at.value for at in AgentType}

    # Clients cannot alter agent config or view provider keys
    assert (
        await client.patch(
            "/api/v1/agents/backend_developer",
            headers={"Authorization": f"Bearer {cadmin_tok}"},
            json={"retry_limit": 5},
        )
    ).status_code == 403
    assert (
        await client.get("/api/v1/ai-providers", headers={"Authorization": f"Bearer {cadmin_tok}"})
    ).status_code == 403

    # Admin can configure provider with encrypted secret; response exposes only hint
    upd_prov = await client.patch(
        "/api/v1/ai-providers/openai",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"api_key": "sk-test-secret-key-value-7890", "is_enabled": False},
    )
    assert upd_prov.status_code == 200
    assert upd_prov.json()["has_api_key"] is True
    assert upd_prov.json()["key_hint"] == "...7890"
    assert "sk-test-secret" not in upd_prov.text

    # Clear key back to clean state
    await client.patch(
        "/api/v1/ai-providers/openai",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"clear_api_key": True, "is_enabled": False},
    )

    # Tool permissions & workspace path containment enforcement
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir()
    (ws_dir / "main.py").write_text("print('ok')\n", encoding="utf-8")
    with pytest.raises(WorkspaceSecurityError):
        read_workspace_file(ws_dir, "../../.env")

    async with orch_ctx["session_factory"]() as session:
        runner = SandboxedToolRunner(
            db=session,
            organization_id=uuid.UUID(org_id),
            orchestration_run_id=uuid.uuid4(),
            contract=get_contract(AgentType.PROJECT_MANAGER),
            workspace_dir=ws_dir,
        )
        with pytest.raises(ToolPermissionError):
            await runner.invoke("write_sandbox_file", path="evil.py", content="x=1")


async def test_full_autonomous_pipeline_with_qa_rework_and_release_gate(orch_ctx, tmp_path: Path) -> None:
    """Verify end-to-end 8-agent workflow, QA rework retry loop, checkpointing, and human deploy gate."""
    client: AsyncClient = orch_ctx["client"]
    uid = uuid.uuid4().hex[:8]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"founder.{uid}@example.com",
            "full_name": "Acme Founder",
            "password": f"FounderPass!{uid}",
            "organization_name": f"Acme Software {uid}",
            "organization_slug": f"acme-sw-{uid}",
        },
    )
    assert reg.status_code == 201
    org_id = reg.json()["organization"]["id"]
    client_tok = reg.json()["access_token"]
    orch_ctx["org_ids"].append(uuid.UUID(org_id))
    orch_ctx["user_ids"].append(uuid.UUID(reg.json()["user"]["id"]))

    _, admin_tok = await _add_user(orch_ctx, uuid.UUID(org_id), Role.ADMIN, "adm")
    _, pm_tok = await _add_user(orch_ctx, uuid.UUID(org_id), Role.PROJECT_MANAGER, "pm")

    # Initialize controlled local git test repository
    local_repo = tmp_path / "client-app"
    local_repo.mkdir()
    (local_repo / "app.py").write_text("APP_NAME = 'acme'\n", encoding="utf-8")
    subprocess.run(["git", "init", "-b", "main"], cwd=local_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Client Dev"], cwd=local_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@acme.test"], cwd=local_repo, check=True, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=local_repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=local_repo, check=True, capture_output=True)

    proj = await client.post(
        f"/api/v1/organizations/{org_id}/projects",
        headers={"Authorization": f"Bearer {client_tok}"},
        json={"name": "Acme Portal", "project_key": "ACME", "technology_stack": ["Python", "Next.js"]},
    )
    assert proj.status_code == 201
    proj_id = proj.json()["id"]

    repo_cfg = await client.put(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/repository",
        headers={"Authorization": f"Bearer {client_tok}"},
        json={
            "provider": "github",
            "repo_owner": "acme-inc",
            "repo_name": "acme-portal",
            "local_repo_path": str(local_repo),
            "default_branch": "main",
            "auth_mode": "mock",
        },
    )
    assert repo_cfg.status_code == 200
    verify_res = await client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/repository/verify",
        headers={"Authorization": f"Bearer {client_tok}"},
    )
    assert verify_res.status_code == 200
    assert verify_res.json()["status"] == "local_verified"

    # Submit feature ticket including UI, database schema, and initial QA failure trigger
    tkt = await client.post(
        f"/api/v1/organizations/{org_id}/tickets",
        headers={"Authorization": f"Bearer {client_tok}"},
        json={
            "project_id": proj_id,
            "title": "Build invoicing dashboard feature with database schema and UI",
            "description": "Deliver invoicing UI page, database table, API endpoint, and unit tests. [simulate_qa_failure]",
            "ticket_type": "FEATURE",
            "priority": "HIGH",
        },
    )
    assert tkt.status_code == 201
    tkt_id = tkt.json()["id"]

    # Run autonomous orchestrator
    run_res = await client.post(
        f"/api/v1/organizations/{org_id}/orchestration/tickets/{tkt_id}/run",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"auto_approve_plan": True},
    )
    assert run_res.status_code == 201, run_res.text
    run_data = run_res.json()
    orch_ctx["thread_ids"].append(run_data["thread_id"])

    # Verify QA failure triggered rework retry (retry_count == 1) and recovered cleanly
    assert run_data["status"] == "awaiting_approval"
    assert run_data["retry_count"] == 1
    assert len(run_data["failures"]) == 1
    assert run_data["failures"][0]["triggered_retry"] is True
    assert len(run_data["checkpoints"]) >= 5
    assert run_data["workspace"] is not None
    assert run_data["workspace"]["commit_sha"]

    executed_agents = {a["agent_type"] for a in run_data["assignments"]}
    assert executed_agents == {at.value for at in AgentType}

    # Ticket should now be at CLIENT_REVIEW with a pending CLIENT_REVIEW approval
    tkt_detail = (
        await client.get(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}",
            headers={"Authorization": f"Bearer {client_tok}"},
        )
    ).json()
    assert tkt_detail["status"] == "CLIENT_REVIEW"

    approvals = (
        await client.get(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/approvals",
            headers={"Authorization": f"Bearer {client_tok}"},
        )
    ).json()
    pending_client = [a for a in approvals if a["approval_type"] == "CLIENT_REVIEW" and a["status"] == "pending"][0]

    # Client approves deliverable -> moves to AWAITING_DEPLOYMENT_APPROVAL (production deploy still blocked!)
    dec = await client.post(
        f"/api/v1/organizations/{org_id}/approvals/{pending_client['id']}/decide",
        headers={"Authorization": f"Bearer {client_tok}"},
        json={
            "decision": "approved",
            "expected_deliverable_version": tkt_detail["version"],
            "comment": "Accepted in staging",
            "advance_ticket": True,
        },
    )
    assert dec.status_code == 200
    after_client = (
        await client.get(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}",
            headers={"Authorization": f"Bearer {client_tok}"},
        )
    ).json()
    assert after_client["status"] == "AWAITING_DEPLOYMENT_APPROVAL"

    # Client cannot authorize READY_TO_DEPLOY; ADMIN explicitly authorizes release
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/status",
            headers={"Authorization": f"Bearer {client_tok}"},
            json={"status": "READY_TO_DEPLOY"},
        )
    ).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/status",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"status": "READY_TO_DEPLOY"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/status",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"status": "DEPLOYED"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/status",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json={"status": "COMPLETED"},
        )
    ).status_code == 200


async def test_clarification_pause_checkpoint_isolation_and_resume(orch_ctx) -> None:
    """Verify durable PostgreSQL checkpoint pauses for clarification and resumes with tenant checks."""
    client: AsyncClient = orch_ctx["client"]
    uid = uuid.uuid4().hex[:8]
    reg_a = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"clara.{uid}@example.com",
            "full_name": "Org A Owner",
            "password": f"ClarPass!{uid}",
            "organization_name": f"Clar A {uid}",
            "organization_slug": f"clar-a-{uid}",
        },
    )
    reg_b = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"clarb.{uid}@example.com",
            "full_name": "Org B Owner",
            "password": f"ClarPassB!{uid}",
            "organization_name": f"Clar B {uid}",
            "organization_slug": f"clar-b-{uid}",
        },
    )
    org_a_id = reg_a.json()["organization"]["id"]
    tok_a = reg_a.json()["access_token"]
    tok_b = reg_b.json()["access_token"]
    orch_ctx["org_ids"].extend([uuid.UUID(org_a_id), uuid.UUID(reg_b.json()["organization"]["id"])])
    orch_ctx["user_ids"].extend([uuid.UUID(reg_a.json()["user"]["id"]), uuid.UUID(reg_b.json()["user"]["id"])])

    _, pm_tok = await _add_user(orch_ctx, uuid.UUID(org_a_id), Role.PROJECT_MANAGER, "pm")

    proj = await client.post(
        f"/api/v1/organizations/{org_a_id}/projects",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"name": "Clarify App", "project_key": "CLAR"},
    )
    proj_id = proj.json()["id"]

    tkt = await client.post(
        f"/api/v1/organizations/{org_a_id}/tickets",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={
            "project_id": proj_id,
            "title": "Ambiguous integration ticket",
            "description": "[needs_clarification] Add webhook support without specifying endpoint details.",
        },
    )
    tkt_id = tkt.json()["id"]

    paused = await client.post(
        f"/api/v1/organizations/{org_a_id}/orchestration/tickets/{tkt_id}/run",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"auto_approve_plan": True},
    )
    assert paused.status_code == 201
    paused_data = paused.json()
    orch_ctx["thread_ids"].append(paused_data["thread_id"])
    assert paused_data["status"] == "needs_clarification"
    assert paused_data["needs_clarification"] is True

    # Cross-org checkpoint lookup using thread_id alone MUST return None!
    async with orch_ctx["session_factory"]() as session:
        cross_ckpt = await postgres_checkpointer.aget_tuple(
            session,
            thread_id=paused_data["thread_id"],
            organization_id=uuid.UUID(reg_b.json()["organization"]["id"]),
        )
        assert cross_ckpt is None

    # Cross-org resume endpoint blocked with 403
    assert (
        await client.post(
            f"/api/v1/organizations/{org_a_id}/orchestration/runs/{paused_data['id']}/resume",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"clarification_answer": "Hijack attempt"},
        )
    ).status_code == 403

    # Clear the clarification marker and resume cleanly from checkpoint
    await client.patch(
        f"/api/v1/organizations/{org_a_id}/tickets/{tkt_id}",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"description": "Add webhook support for Stripe billing events with HMAC validation."},
    )
    resumed = await client.post(
        f"/api/v1/organizations/{org_a_id}/orchestration/runs/{paused_data['id']}/resume",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"clarification_answer": "Use Stripe HMAC webhook endpoint on /webhooks/stripe."},
    )
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["status"] == "awaiting_approval"
    assert len(resumed.json()["checkpoints"]) > len(paused_data["checkpoints"])
