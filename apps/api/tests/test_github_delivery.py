"""Tests for Phase 3 autonomous GitHub delivery, workspace security, PR sync, and approval chaining."""

from __future__ import annotations

import subprocess
import uuid
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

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
from app.services.github_adapter import (
    GitHubAdapter,
    GitHubIntegrationError,
    GitHubPullRequestResult,
    GitHubRepoMetadata,
)
from app.services.workspace_engine import (
    WorkspaceSecurityError,
    commit_workspace_changes,
    create_isolated_workspace,
    inspect_workspace_tree,
    push_workspace_branch,
    read_workspace_file,
)


@pytest.fixture
async def delivery_ctx():
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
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
            await cleanup.execute(delete(AuditLog).where(AuditLog.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Project).where(Project.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Membership).where(Membership.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Organization).where(Organization.id.in_(org_ids)))
        if user_ids:
            await cleanup.execute(delete(Membership).where(Membership.user_id.in_(user_ids)))
            await cleanup.execute(delete(User).where(User.id.in_(user_ids)))
        await cleanup.commit()

    await engine.dispose()


async def _add_member(ctx: dict, org_id: uuid.UUID, role: Role, prefix: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4().hex[:8]
    pw = f"DelivPass!{uid}"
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


def test_workspace_security_protected_branches_and_cache_exclusion(tmp_path: Path) -> None:
    """Verify secret file exclusions, pycache git exclusion, and protected-branch push denial."""
    src_repo = tmp_path / "client_src"
    src_repo.mkdir()
    (src_repo / "app.py").write_text("print('hi')\n", encoding="utf-8")
    (src_repo / ".env.staging").write_text("SECRET=123\n", encoding="utf-8")
    (src_repo / "cert.pem").write_text("PRIVATE\n", encoding="utf-8")
    subprocess.run(["git", "init", "-b", "main"], cwd=src_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=src_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=src_repo, check=True, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=src_repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=src_repo, check=True, capture_output=True)

    ws_dir, branch_name = create_isolated_workspace(
        organization_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        ticket_id=uuid.uuid4(),
        ticket_number="DEL-1",
        run_id=uuid.uuid4(),
        source_local_repo=str(src_repo),
        default_branch="main",
    )
    assert branch_name.startswith("zyvera/del-1-")

    tree = inspect_workspace_tree(ws_dir)
    assert "app.py" in tree
    assert ".env.staging" not in tree
    assert "cert.pem" not in tree

    with pytest.raises(WorkspaceSecurityError):
        read_workspace_file(ws_dir, ".env.staging")
    with pytest.raises(WorkspaceSecurityError):
        read_workspace_file(ws_dir, "cert.pem")

    # Ensure __pycache__/.pyc files are excluded when committing changes
    (ws_dir / "__pycache__").mkdir(exist_ok=True)
    (ws_dir / "__pycache__" / "app.cpython-313.pyc").write_bytes(b"\x00\x01")
    (ws_dir / "feature.py").write_text("VALUE = 1\n", encoding="utf-8")
    _sha, changed = commit_workspace_changes(ws_dir, "feat: add feature module")
    assert "feature.py" in changed
    assert not any(".pyc" in path or "__pycache__" in path for path in changed)

    # Protected branches must be rejected unconditionally
    for forbidden in ("main", "master", "develop", "release/v1"):
        with pytest.raises(WorkspaceSecurityError):
            push_workspace_branch(
                ws_dir,
                owner="acme",
                repo="demo",
                branch_name=forbidden,
                token="ghp_dummy_token_value",
                protected_branches={"develop"},
            )


async def test_github_delivery_verification_failure_pr_sync_and_approval_chain(
    delivery_ctx, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify host-path guard, real-mode verify, failure surfacing, PR sync, and DEPLOYMENT_APPROVAL chaining."""
    client: AsyncClient = delivery_ctx["client"]
    uid = uuid.uuid4().hex[:8]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"owner.{uid}@example.com",
            "full_name": "Org Owner",
            "password": f"OwnerPass!{uid}",
            "organization_name": f"Delivery Org {uid}",
            "organization_slug": f"deliv-org-{uid}",
        },
    )
    assert reg.status_code == 201
    org_id = reg.json()["organization"]["id"]
    owner_tok = reg.json()["access_token"]
    delivery_ctx["org_ids"].append(uuid.UUID(org_id))
    delivery_ctx["user_ids"].append(uuid.UUID(reg.json()["user"]["id"]))

    _, pm_tok = await _add_member(delivery_ctx, uuid.UUID(org_id), Role.PROJECT_MANAGER, "pm")

    proj = await client.post(
        f"/api/v1/organizations/{org_id}/projects",
        headers={"Authorization": f"Bearer {owner_tok}"},
        json={
            "name": "Delivery Portal",
            "project_key": "DLV",
            "repository_url": "https://github.com/acme-org/delivery-portal.git",
        },
    )
    assert proj.status_code == 201
    proj_id = proj.json()["id"]

    # Client cannot configure Zyvera internal directory as local_repo_path
    zyvera_api_dir = str(Path(__file__).resolve().parents[1])
    bad_path_res = await client.put(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/repository",
        headers={"Authorization": f"Bearer {owner_tok}"},
        json={"provider": "github", "local_repo_path": zyvera_api_dir, "auth_mode": "mock"},
    )
    assert bad_path_res.status_code == 403

    # Valid external git repository auto-parses owner/repo from project.repository_url
    local_repo = tmp_path / "external_app"
    local_repo.mkdir()
    (local_repo / "README.md").write_text("# Demo\n", encoding="utf-8")
    subprocess.run(["git", "init", "-b", "main"], cwd=local_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Demo"], cwd=local_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "demo@example.com"], cwd=local_repo, check=True, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=local_repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=local_repo, check=True, capture_output=True)

    pat_cfg = await client.put(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/repository",
        headers={"Authorization": f"Bearer {owner_tok}"},
        json={
            "provider": "github",
            "local_repo_path": str(local_repo),
            "auth_mode": "pat",
            "access_token": "ghp_invalid_test_pat_1234567890",
        },
    )
    assert pat_cfg.status_code == 200
    assert pat_cfg.json()["repo_owner"] == "acme-org"
    assert pat_cfg.json()["repo_name"] == "delivery-portal"

    # Even with valid local_repo_path, verify MUST validate GitHub API when auth_mode != 'mock'
    async def mock_verify_fail(self):
        raise GitHubIntegrationError("GitHub credentials rejected or lack repository scope.")

    monkeypatch.setattr(GitHubAdapter, "verify_repository", mock_verify_fail)
    fail_verify = await client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/repository/verify",
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert fail_verify.status_code == 400
    assert "rejected" in fail_verify.json()["detail"].lower()

    async def mock_verify_ok(self):
        return GitHubRepoMetadata(
            full_name="acme-org/delivery-portal",
            default_branch="main",
            private=True,
            html_url="https://github.com/acme-org/delivery-portal",
            is_mock=False,
        )

    monkeypatch.setattr(GitHubAdapter, "verify_repository", mock_verify_ok)
    ok_verify = await client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/repository/verify",
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert ok_verify.status_code == 200
    assert ok_verify.json()["status"] == "verified"
    assert ok_verify.json()["local_verified"] is True

    # Submit ticket and simulate failed GitHub push -> run MUST fail, NOT advance to CLIENT_REVIEW!
    tkt = await client.post(
        f"/api/v1/organizations/{org_id}/tickets",
        headers={"Authorization": f"Bearer {owner_tok}"},
        json={
            "project_id": proj_id,
            "title": "Add health endpoint feature",
            "description": "Implement status endpoint and unit test.",
        },
    )
    assert tkt.status_code == 201
    tkt_id = tkt.json()["id"]

    def mock_push_fail(*args, **kwargs):
        raise RuntimeError("Git push failed: authentication error")

    monkeypatch.setattr("app.services.workspace_engine.push_workspace_branch", mock_push_fail)
    failed_run = await client.post(
        f"/api/v1/organizations/{org_id}/orchestration/tickets/{tkt_id}/run",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"auto_approve_plan": True},
    )
    assert failed_run.status_code == 201
    failed_data = failed_run.json()
    delivery_ctx["thread_ids"].append(failed_data["thread_id"])
    assert failed_data["status"] == "failed"
    assert failed_data["workspace"]["status"] == "push_failed"
    assert "authentication error" in failed_data["error_message"]

    # Ticket stays at SECURITY_REVIEW (did NOT silently advance to CLIENT_REVIEW)
    mid_tkt = (
        await client.get(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}",
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()
    assert mid_tkt["status"] == "SECURITY_REVIEW"

    # Now push via explicit push-pr with mocked GitHub REST success + sync PR state
    def mock_push_ok(*args, **kwargs):
        return None

    async def mock_create_pr(self, *, title, body, head_branch, base_branch):
        return GitHubPullRequestResult(
            number=42,
            html_url="https://github.com/acme-org/delivery-portal/pull/42",
            state="open",
            head_branch=head_branch,
            base_branch=base_branch,
            is_mock=False,
        )

    async def mock_get_pr(self, pr_number: int):
        return {
            "number": pr_number,
            "state": "closed",
            "merged": True,
            "html_url": "https://github.com/acme-org/delivery-portal/pull/42",
            "review_count": 1,
            "is_mock": False,
        }

    monkeypatch.setattr("app.services.workspace_engine.push_workspace_branch", mock_push_ok)
    monkeypatch.setattr(GitHubAdapter, "create_pull_request", mock_create_pr)
    monkeypatch.setattr(GitHubAdapter, "get_pull_request", mock_get_pr)

    ws_id = failed_data["workspace"]["id"]
    pushed = await client.post(
        f"/api/v1/organizations/{org_id}/workspaces/{ws_id}/push-pr",
        headers={"Authorization": f"Bearer {pm_tok}"},
    )
    assert pushed.status_code == 200
    assert pushed.json()["pr_number"] == 42
    assert pushed.json()["is_mock_pr"] is False
    assert pushed.json()["status"] == "pr_opened"

    synced = await client.post(
        f"/api/v1/organizations/{org_id}/workspaces/{ws_id}/sync-pr",
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert synced.status_code == 200
    assert synced.json()["pr_merged"] is True
    assert synced.json()["status"] == "pr_merged"

    # Verify idempotency guard & CLIENT_REVIEW -> DEPLOYMENT_APPROVAL chaining on a fresh ticket
    tkt2 = await client.post(
        f"/api/v1/organizations/{org_id}/tickets",
        headers={"Authorization": f"Bearer {owner_tok}"},
        json={
            "project_id": proj_id,
            "title": "Add release badge feature",
            "description": "Implement release badge status endpoint.",
        },
    )
    tkt2_id = tkt2.json()["id"]
    run2 = await client.post(
        f"/api/v1/organizations/{org_id}/orchestration/tickets/{tkt2_id}/run",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"auto_approve_plan": True},
    )
    assert run2.status_code == 201
    run2_data = run2.json()
    delivery_ctx["thread_ids"].append(run2_data["thread_id"])
    assert run2_data["status"] == "awaiting_approval"
    assert run2_data["workspace"]["is_mock_pr"] is False
    assert run2_data["workspace"]["pr_number"] == 42

    # Assignment ordering starts cleanly with project_manager -> devops_engineer last
    assert run2_data["assignments"][0]["agent_type"] == "project_manager"
    assert run2_data["assignments"][-1]["agent_type"] == "devops_engineer"

    # Re-running while ticket is CLIENT_REVIEW returns 409 conflict cleanly without creating orphan run
    dup = await client.post(
        f"/api/v1/organizations/{org_id}/orchestration/tickets/{tkt2_id}/run",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"auto_approve_plan": True},
    )
    assert dup.status_code == 409

    # Client approves CLIENT_REVIEW -> automatically creates pending DEPLOYMENT_APPROVAL
    approvals = (
        await client.get(
            f"/api/v1/organizations/{org_id}/tickets/{tkt2_id}/approvals",
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()
    client_gate = [a for a in approvals if a["approval_type"] == "CLIENT_REVIEW"][0]
    tkt2_ver = (
        await client.get(
            f"/api/v1/organizations/{org_id}/tickets/{tkt2_id}",
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()["version"]

    dec = await client.post(
        f"/api/v1/organizations/{org_id}/approvals/{client_gate['id']}/decide",
        headers={"Authorization": f"Bearer {owner_tok}"},
        json={
            "decision": "approved",
            "expected_deliverable_version": tkt2_ver,
            "comment": "Looks great",
            "advance_ticket": True,
        },
    )
    assert dec.status_code == 200
    approvals_after = (
        await client.get(
            f"/api/v1/organizations/{org_id}/tickets/{tkt2_id}/approvals",
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    ).json()
    deploy_gates = [a for a in approvals_after if a["approval_type"] == "DEPLOYMENT_APPROVAL"]
    assert len(deploy_gates) == 1
    assert deploy_gates[0]["status"] == "pending"
