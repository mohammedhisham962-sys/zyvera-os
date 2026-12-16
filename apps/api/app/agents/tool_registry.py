"""Permission-controlled tool registry enforced across all eight AI agents."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import Permission
from app.models.agent_definition import AgentContract
from app.models.organization import Organization
from app.models.project import Project
from app.models.task_planning import AgentExecutionEvent
from app.models.ticket import Ticket
from app.services import workspace_engine


class ToolPermissionError(PermissionError):
    """Raised when an agent attempts to invoke a tool outside its contract/permissions."""


@dataclass(frozen=True)
class ToolDefinition:
    tool_id: str
    description: str
    required_permission: Permission
    timeout_seconds: int = 30
    requires_workspace: bool = False
    audit_required: bool = True


TOOL_CATALOG: dict[str, ToolDefinition] = {
    "read_org": ToolDefinition(
        tool_id="read_org",
        description="Read authorized organization metadata.",
        required_permission=Permission.ORG_READ,
    ),
    "read_project": ToolDefinition(
        tool_id="read_project",
        description="Read authorized project metadata and technology stack.",
        required_permission=Permission.PROJECT_READ,
    ),
    "read_ticket": ToolDefinition(
        tool_id="read_ticket",
        description="Read authorized ticket details within the target organization.",
        required_permission=Permission.TICKET_READ,
    ),
    "inspect_repo_tree": ToolDefinition(
        tool_id="inspect_repo_tree",
        description="List files inside the isolated task workspace.",
        required_permission=Permission.PROJECT_READ,
        requires_workspace=True,
    ),
    "read_repo_file": ToolDefinition(
        tool_id="read_repo_file",
        description="Read a file inside the isolated task workspace.",
        required_permission=Permission.PROJECT_READ,
        requires_workspace=True,
    ),
    "search_code": ToolDefinition(
        tool_id="search_code",
        description="Search code inside the isolated task workspace.",
        required_permission=Permission.PROJECT_READ,
        requires_workspace=True,
    ),
    "write_sandbox_file": ToolDefinition(
        tool_id="write_sandbox_file",
        description="Create or modify source/test files inside the isolated task workspace.",
        required_permission=Permission.TICKET_UPDATE_ENGINEERING,
        requires_workspace=True,
    ),
    "run_workspace_tests": ToolDefinition(
        tool_id="run_workspace_tests",
        description="Execute allow-listed test suites inside the isolated task workspace.",
        required_permission=Permission.PROJECT_READ,
        timeout_seconds=120,
        requires_workspace=True,
    ),
    "git_diff_workspace": ToolDefinition(
        tool_id="git_diff_workspace",
        description="Inspect unified git diff inside the isolated task workspace.",
        required_permission=Permission.PROJECT_READ,
        requires_workspace=True,
    ),
    "run_static_security_scan": ToolDefinition(
        tool_id="run_static_security_scan",
        description="Scan task workspace files for secrets and high-risk sinks.",
        required_permission=Permission.TICKET_UPDATE_SECURITY,
        requires_workspace=True,
    ),
    "prepare_git_commit": ToolDefinition(
        tool_id="prepare_git_commit",
        description="Commit verified changes on the isolated task branch.",
        required_permission=Permission.PROJECT_READ,
        requires_workspace=True,
    ),
    "check_release_health": ToolDefinition(
        tool_id="check_release_health",
        description="Validate clean working tree, branch isolation, and commit readiness inside the task workspace.",
        required_permission=Permission.PROJECT_READ,
        requires_workspace=True,
    ),
}


class SandboxedToolRunner:
    """Executes tool calls strictly scoped to one organization, contract, and workspace."""

    def __init__(
        self,
        *,
        db: AsyncSession,
        organization_id: uuid.UUID,
        orchestration_run_id: uuid.UUID,
        contract: AgentContract,
        workspace_dir: Path | None = None,
    ) -> None:
        self.db = db
        self.organization_id = organization_id
        self.orchestration_run_id = orchestration_run_id
        self.contract = contract
        self.workspace_dir = workspace_dir

    def _assert_allowed(self, tool_id: str) -> ToolDefinition:
        if tool_id not in TOOL_CATALOG:
            raise ToolPermissionError(f"Unknown tool '{tool_id}'.")
        if tool_id in self.contract.restricted_tools or tool_id not in self.contract.allowed_tools:
            raise ToolPermissionError(
                f"Agent '{self.contract.agent_type.value}' is not permitted to invoke '{tool_id}'."
            )
        tool = TOOL_CATALOG[tool_id]
        if tool.required_permission not in self.contract.permission_boundaries:
            raise ToolPermissionError(
                f"Agent '{self.contract.agent_type.value}' lacks permission '{tool.required_permission.value}'."
            )
        if tool.requires_workspace and self.workspace_dir is None:
            raise ToolPermissionError(f"Tool '{tool_id}' requires an active task workspace.")
        return tool

    async def _audit_tool_call(
        self,
        *,
        tool_id: str,
        subtask_id: uuid.UUID | None,
        summary: dict[str, Any],
    ) -> None:
        self.db.add(
            AgentExecutionEvent(
                organization_id=self.organization_id,
                orchestration_run_id=self.orchestration_run_id,
                subtask_id=subtask_id,
                agent_type=self.contract.agent_type.value,
                event_type=f"tool:{tool_id}",
                payload=summary,
            )
        )
        await self.db.flush()

    async def invoke(
        self,
        tool_id: str,
        *,
        subtask_id: uuid.UUID | None = None,
        **kwargs: Any,
    ) -> Any:
        tool = self._assert_allowed(tool_id)
        result: Any
        if tool_id == "read_org":
            org = (
                await self.db.execute(select(Organization).where(Organization.id == self.organization_id))
            ).scalar_one()
            result = {"id": str(org.id), "name": org.name, "slug": org.slug, "status": org.status}
        elif tool_id == "read_project":
            pid = uuid.UUID(str(kwargs["project_id"]))
            proj = (
                await self.db.execute(
                    select(Project).where(Project.id == pid, Project.organization_id == self.organization_id)
                )
            ).scalar_one()
            result = {
                "id": str(proj.id),
                "name": proj.name,
                "project_key": proj.project_key,
                "technology_stack": list(proj.technology_stack or []),
                "repository_url": proj.repository_url,
                "default_branch": proj.default_branch,
            }
        elif tool_id == "read_ticket":
            tid = uuid.UUID(str(kwargs["ticket_id"]))
            tkt = (
                await self.db.execute(
                    select(Ticket).where(Ticket.id == tid, Ticket.organization_id == self.organization_id)
                )
            ).scalar_one()
            result = {
                "id": str(tkt.id),
                "ticket_number": tkt.ticket_number,
                "title": tkt.title,
                "description": tkt.description,
                "ticket_type": tkt.ticket_type,
                "priority": tkt.priority,
                "status": tkt.status,
            }
        elif tool_id == "inspect_repo_tree":
            assert self.workspace_dir is not None
            result = workspace_engine.inspect_workspace_tree(self.workspace_dir)
        elif tool_id == "read_repo_file":
            assert self.workspace_dir is not None
            result = workspace_engine.read_workspace_file(self.workspace_dir, str(kwargs["path"]))
        elif tool_id == "search_code":
            assert self.workspace_dir is not None
            result = workspace_engine.search_workspace_code(self.workspace_dir, str(kwargs["query"]))
        elif tool_id == "write_sandbox_file":
            assert self.workspace_dir is not None
            result = workspace_engine.write_workspace_file(
                self.workspace_dir, str(kwargs["path"]), str(kwargs["content"])
            )
        elif tool_id == "run_workspace_tests":
            assert self.workspace_dir is not None
            res = workspace_engine.run_workspace_tests(
                self.workspace_dir, str(kwargs.get("command_key", "pytest"))
            )
            result = {
                "command": res.command_key,
                "returncode": res.returncode,
                "passed": res.passed,
                "stdout": res.stdout,
                "stderr": res.stderr,
            }
        elif tool_id == "git_diff_workspace":
            assert self.workspace_dir is not None
            diff_text, changed = workspace_engine.workspace_git_diff(self.workspace_dir)
            result = {"diff": diff_text, "changed_files": changed}
        elif tool_id == "run_static_security_scan":
            assert self.workspace_dir is not None
            result = workspace_engine.run_static_security_scan(self.workspace_dir)
        elif tool_id == "prepare_git_commit":
            assert self.workspace_dir is not None
            sha, changed = workspace_engine.commit_workspace_changes(
                self.workspace_dir, str(kwargs.get("message", "feat: apply ticket deliverable"))
            )
            result = {"commit_sha": sha, "changed_files": changed}
        elif tool_id == "check_release_health":
            assert self.workspace_dir is not None
            diff_text, changed = workspace_engine.workspace_git_diff(self.workspace_dir)
            tree = workspace_engine.inspect_workspace_tree(self.workspace_dir)
            result = {
                "clean_tree": len(changed) == 0,
                "uncommitted_files": changed,
                "tracked_files_count": len(tree),
                "diff_bytes": len(diff_text),
            }
        else:
            raise ToolPermissionError(f"Unhandled tool '{tool_id}'.")

        if tool.audit_required:
            await self._audit_tool_call(
                tool_id=tool_id,
                subtask_id=subtask_id,
                summary={"keys": sorted(kwargs.keys())},
            )
        return result
