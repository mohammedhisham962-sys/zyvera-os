"""Project repository connection, verification, and task workspace inspection routes."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import TenantContext, require_org_permission
from app.core.rbac import Permission, Role
from app.core.vault import decrypt_secret, encrypt_secret
from app.db.session import get_db
from app.models.project import Project
from app.models.workspace import ProjectRepoConfig, TaskWorkspace
from app.services import workspace_engine
from app.services.audit import record_audit_log
from app.services.github_adapter import GitHubAdapter, GitHubIntegrationError, MockGitHubAdapter

router = APIRouter(prefix="/organizations/{org_id}", tags=["workspaces"])


class RepoConfigOut(BaseModel):
    project_id: uuid.UUID
    organization_id: uuid.UUID
    provider: str
    repo_owner: str | None
    repo_name: str | None
    local_repo_path: str | None
    default_branch: str
    auth_mode: str
    has_token: bool
    token_hint: str | None
    last_status: str
    last_verified_at: datetime | None


class RepoConfigUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["github", "gitlab", "bitbucket", "custom"] = "github"
    repo_owner: str | None = Field(default=None, max_length=120)
    repo_name: str | None = Field(default=None, max_length=120)
    local_repo_path: str | None = Field(default=None, max_length=512)
    default_branch: str = Field(default="main", min_length=1, max_length=120)
    auth_mode: Literal["mock", "pat", "github_app"] = "mock"
    access_token: str | None = Field(default=None, max_length=512)
    clear_token: bool = False


class TaskWorkspaceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    ticket_id: uuid.UUID
    orchestration_run_id: uuid.UUID | None
    branch_name: str
    status: str
    diff_summary: str | None
    changed_files: list[str]
    commit_sha: str | None
    pr_number: int | None
    pr_url: str | None
    is_mock_pr: bool = True
    pr_state: str | None = None
    pr_merged: bool = False
    pr_synced_at: datetime | None = None
    test_output: str | None
    created_at: datetime


def _parse_github_owner_repo(repository_url: str | None) -> tuple[str | None, str | None]:
    if not repository_url:
        return None, None
    match = re.match(
        r"^https://github\.com/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?$",
        repository_url.strip(),
        re.IGNORECASE,
    )
    if not match:
        return None, None
    return match.group(1), match.group(2)


def _repo_out(cfg: ProjectRepoConfig) -> RepoConfigOut:
    return RepoConfigOut(
        project_id=cfg.project_id,
        organization_id=cfg.organization_id,
        provider=cfg.provider,
        repo_owner=cfg.repo_owner,
        repo_name=cfg.repo_name,
        local_repo_path=cfg.local_repo_path,
        default_branch=cfg.default_branch,
        auth_mode=cfg.auth_mode,
        has_token=bool(cfg.encrypted_token),
        token_hint=cfg.token_hint,
        last_status=cfg.last_status,
        last_verified_at=cfg.last_verified_at,
    )


@router.get("/projects/{project_id}/repository", response_model=RepoConfigOut)
async def get_project_repo_config(
    project_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.PROJECT_READ)),
    db: AsyncSession = Depends(get_db),
) -> RepoConfigOut:
    """Fetch repository adapter connection settings for a project (never returning tokens)."""
    proj = (
        await db.execute(
            select(Project).where(Project.id == project_id, Project.organization_id == ctx.organization.id)
        )
    ).scalar_one_or_none()
    if proj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    cfg = (
        await db.execute(
            select(ProjectRepoConfig).where(
                ProjectRepoConfig.project_id == project_id,
                ProjectRepoConfig.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if cfg is None:
        inferred_owner, inferred_repo = _parse_github_owner_repo(proj.repository_url)
        return RepoConfigOut(
            project_id=proj.id,
            organization_id=proj.organization_id,
            provider=proj.repository_provider or "github",
            repo_owner=inferred_owner,
            repo_name=inferred_repo,
            local_repo_path=None,
            default_branch=proj.default_branch,
            auth_mode="mock",
            has_token=False,
            token_hint=None,
            last_status="unverified",
            last_verified_at=None,
        )
    if not cfg.repo_owner or not cfg.repo_name:
        inferred_owner, inferred_repo = _parse_github_owner_repo(proj.repository_url)
        if inferred_owner and not cfg.repo_owner:
            cfg.repo_owner = inferred_owner
        if inferred_repo and not cfg.repo_name:
            cfg.repo_name = inferred_repo
    return _repo_out(cfg)


@router.put("/projects/{project_id}/repository", response_model=RepoConfigOut)
async def upsert_project_repo_config(
    project_id: uuid.UUID,
    payload: RepoConfigUpdateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.PROJECT_UPDATE)),
    db: AsyncSession = Depends(get_db),
) -> RepoConfigOut:
    """Configure repository connection metadata and encrypted access token for a project."""
    proj = (
        await db.execute(
            select(Project).where(Project.id == project_id, Project.organization_id == ctx.organization.id)
        )
    ).scalar_one_or_none()
    if proj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    cleaned_local: str | None = None
    if payload.local_repo_path and payload.local_repo_path.strip():
        candidate = Path(payload.local_repo_path.strip()).resolve()
        if not candidate.is_dir():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="local_repo_path must point to an existing directory.",
            )
        sandbox_root = workspace_engine.resolve_sandbox_root()
        platform_root = Path(__file__).resolve().parents[5]
        if candidate == sandbox_root or sandbox_root in candidate.parents:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="local_repo_path cannot point inside Zyvera internal sandbox storage.",
            )
        if ctx.effective_role not in {Role.SUPER_ADMIN, Role.ADMIN}:
            if candidate == platform_root or platform_root in candidate.parents or not (candidate / ".git").is_dir():
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Client local_repo_path must point to an external Git repository outside Zyvera OS.",
                )
        cleaned_local = str(candidate)

    cfg = (
        await db.execute(
            select(ProjectRepoConfig).where(
                ProjectRepoConfig.project_id == project_id,
                ProjectRepoConfig.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    inferred_owner, inferred_repo = _parse_github_owner_repo(proj.repository_url)
    effective_owner = (payload.repo_owner or inferred_owner or "").strip() or None
    effective_repo = (payload.repo_name or inferred_repo or "").strip() or None

    if cfg is None:
        cfg = ProjectRepoConfig(
            organization_id=ctx.organization.id,
            project_id=proj.id,
            provider=payload.provider,
            repo_owner=effective_owner,
            repo_name=effective_repo,
            local_repo_path=cleaned_local,
            default_branch=payload.default_branch,
            auth_mode=payload.auth_mode,
        )
        db.add(cfg)
    else:
        cfg.provider = payload.provider
        cfg.repo_owner = effective_owner
        cfg.repo_name = effective_repo
        cfg.local_repo_path = cleaned_local
        cfg.default_branch = payload.default_branch
        cfg.auth_mode = payload.auth_mode

    if payload.clear_token:
        cfg.encrypted_token = None
        cfg.token_hint = None
    elif payload.access_token and payload.access_token.strip():
        encrypted, hint = encrypt_secret(payload.access_token)
        cfg.encrypted_token = encrypted
        cfg.token_hint = hint

    await db.flush()
    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="project.repository_configured",
        entity_type="project_repo_config",
        entity_id=cfg.id,
        metadata={"project_id": str(proj.id), "auth_mode": cfg.auth_mode},
    )
    return _repo_out(cfg)


@router.post("/projects/{project_id}/repository/verify", response_model=dict[str, Any])
async def verify_project_repo_connection(
    project_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.PROJECT_READ)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Verify repository reachability via GitHub REST API or local directory validation."""
    cfg = (
        await db.execute(
            select(ProjectRepoConfig).where(
                ProjectRepoConfig.project_id == project_id,
                ProjectRepoConfig.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if cfg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository adapter not configured yet.")

    local_verified = False
    if cfg.local_repo_path:
        path = Path(cfg.local_repo_path)
        local_verified = path.is_dir()
        if not local_verified:
            cfg.last_status = "unreachable"
            cfg.last_verified_at = datetime.now(UTC)
            await db.flush()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Configured local_repo_path is unreachable.",
            )
        if cfg.auth_mode == "mock":
            cfg.last_status = "local_verified"
            cfg.last_verified_at = datetime.now(UTC)
            await db.flush()
            return {
                "status": cfg.last_status,
                "local_verified": True,
                "is_mock": False,
                "local_repo_path": cfg.local_repo_path,
            }

    if not cfg.repo_owner or not cfg.repo_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="repo_owner and repo_name are required.")

    token = decrypt_secret(cfg.encrypted_token) if cfg.encrypted_token else None
    if cfg.auth_mode == "mock":
        meta = await MockGitHubAdapter(
            owner=cfg.repo_owner, repo=cfg.repo_name, default_branch=cfg.default_branch
        ).verify_repository()
        cfg.last_status = "mock_verified"
        cfg.last_verified_at = datetime.now(UTC)
        await db.flush()
        return {
            "status": cfg.last_status,
            "local_verified": local_verified,
            "is_mock": True,
            "full_name": meta.full_name,
            "default_branch": meta.default_branch,
        }

    if cfg.provider != "github":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Remote API verification is currently supported only for 'github' (not '{cfg.provider}').",
        )

    try:
        meta = await GitHubAdapter(owner=cfg.repo_owner, repo=cfg.repo_name, token=token).verify_repository()
        cfg.last_status = "verified"
        cfg.last_verified_at = datetime.now(UTC)
        await db.flush()
        return {
            "status": cfg.last_status,
            "local_verified": local_verified,
            "is_mock": False,
            "full_name": meta.full_name,
            "default_branch": meta.default_branch,
        }
    except GitHubIntegrationError as exc:
        cfg.last_status = "error"
        cfg.last_verified_at = datetime.now(UTC)
        await db.flush()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/tickets/{ticket_id}/workspaces", response_model=list[TaskWorkspaceOut])
async def list_ticket_workspaces(
    ticket_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> list[TaskWorkspaceOut]:
    """List isolated execution workspaces and git diffs for a ticket."""
    rows = (
        await db.execute(
            select(TaskWorkspace)
            .where(
                TaskWorkspace.organization_id == ctx.organization.id,
                TaskWorkspace.ticket_id == ticket_id,
            )
            .order_by(TaskWorkspace.created_at.desc())
        )
    ).scalars().all()
    return [TaskWorkspaceOut.model_validate(r) for r in rows]


@router.post("/workspaces/{workspace_id}/sync-pr", response_model=TaskWorkspaceOut)
async def sync_workspace_pull_request(
    workspace_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> TaskWorkspaceOut:
    """Synchronize live GitHub (or mock) pull request state onto TaskWorkspace."""
    ws = (
        await db.execute(
            select(TaskWorkspace).where(
                TaskWorkspace.id == workspace_id,
                TaskWorkspace.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if ws is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    if not ws.pr_number:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Workspace has no pull request yet.")

    cfg = (
        await db.execute(
            select(ProjectRepoConfig).where(
                ProjectRepoConfig.organization_id == ctx.organization.id,
                ProjectRepoConfig.project_id == ws.project_id,
            )
        )
    ).scalar_one_or_none()
    if cfg is None or not cfg.repo_owner or not cfg.repo_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Repository metadata is not configured.")

    if ws.is_mock_pr or cfg.auth_mode == "mock":
        pr_info = await MockGitHubAdapter(
            owner=cfg.repo_owner, repo=cfg.repo_name, default_branch=cfg.default_branch
        ).get_pull_request(ws.pr_number)
    else:
        token = decrypt_secret(cfg.encrypted_token) if cfg.encrypted_token else None
        try:
            pr_info = await GitHubAdapter(owner=cfg.repo_owner, repo=cfg.repo_name, token=token).get_pull_request(ws.pr_number)
        except GitHubIntegrationError as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    ws.pr_state = str(pr_info.get("state") or "open")
    ws.pr_merged = bool(pr_info.get("merged", False))
    ws.pr_synced_at = datetime.now(UTC)
    if pr_info.get("html_url"):
        ws.pr_url = str(pr_info["html_url"])
    if ws.pr_merged:
        ws.status = "pr_merged"
    await db.flush()
    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="workspace.pr_synced",
        entity_type="task_workspace",
        entity_id=ws.id,
        metadata={"pr_number": ws.pr_number, "pr_state": ws.pr_state, "pr_merged": ws.pr_merged},
    )
    return TaskWorkspaceOut.model_validate(ws)


@router.post("/workspaces/{workspace_id}/push-pr", response_model=TaskWorkspaceOut)
async def push_and_open_workspace_pr(
    workspace_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_MANAGE)),
    db: AsyncSession = Depends(get_db),
) -> TaskWorkspaceOut:
    """Push committed local branch changes to GitHub and open a real Pull Request."""
    ws = (
        await db.execute(
            select(TaskWorkspace).where(
                TaskWorkspace.id == workspace_id,
                TaskWorkspace.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if ws is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")

    cfg = (
        await db.execute(
            select(ProjectRepoConfig).where(
                ProjectRepoConfig.organization_id == ctx.organization.id,
                ProjectRepoConfig.project_id == ws.project_id,
            )
        )
    ).scalar_one_or_none()
    if cfg is None or cfg.auth_mode == "mock" or not cfg.encrypted_token or not cfg.repo_owner or not cfg.repo_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Configure a non-mock GitHub repository owner, name, and encrypted PAT before pushing.",
        )

    ws_path = Path(ws.workspace_path)
    if not ws_path.is_dir():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Workspace directory no longer exists on disk.")

    token = decrypt_secret(cfg.encrypted_token)
    if not token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Repository access token missing.")

    from app.models.ticket import Ticket

    ticket = (
        await db.execute(select(Ticket).where(Ticket.id == ws.ticket_id, Ticket.organization_id == ctx.organization.id))
    ).scalar_one()

    try:
        workspace_engine.push_workspace_branch(
            ws_path,
            owner=cfg.repo_owner,
            repo=cfg.repo_name,
            branch_name=ws.branch_name,
            token=token,
            protected_branches={cfg.default_branch},
        )
        adapter = GitHubAdapter(owner=cfg.repo_owner, repo=cfg.repo_name, token=token)
        pr = await adapter.create_pull_request(
            title=f"[{ticket.ticket_number}] {ticket.title}",
            body=f"Prepared by Zyvera OS isolated workspace `{ws.branch_name}`.",
            head_branch=ws.branch_name,
            base_branch=cfg.default_branch,
        )
    except (GitHubIntegrationError, RuntimeError, workspace_engine.WorkspaceSecurityError) as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    ws.pr_number = pr.number
    ws.pr_url = pr.html_url
    ws.is_mock_pr = False
    ws.pr_state = pr.state
    ws.pr_merged = False
    ws.pr_synced_at = datetime.now(UTC)
    ws.status = "pr_opened"
    await db.flush()
    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="workspace.pr_opened",
        entity_type="task_workspace",
        entity_id=ws.id,
        metadata={"pr_number": ws.pr_number, "pr_url": ws.pr_url},
    )
    return TaskWorkspaceOut.model_validate(ws)
