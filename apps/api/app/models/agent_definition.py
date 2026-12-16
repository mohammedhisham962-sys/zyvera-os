"""Agent definition ORM model (`agent_definitions`) and typed 8-agent engineering contracts."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Dict, FrozenSet, List

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.rbac import Permission
from app.db.base import Base, TimestampMixin


class AgentType(str, Enum):
    """Typed agent categories — the eight specialized engineering agents."""

    PROJECT_MANAGER = "project_manager"
    UI_UX_DESIGNER = "ui_ux_designer"
    FRONTEND_DEVELOPER = "frontend_developer"
    BACKEND_DEVELOPER = "backend_developer"
    DATABASE_ENGINEER = "database_engineer"
    QA_ENGINEER = "qa_engineer"
    SECURITY_ENGINEER = "security_engineer"
    DEVOPS_ENGINEER = "devops_engineer"


class AgentStatus(str, Enum):
    """Execution state of an agent definition or assignment."""

    IDLE = "idle"
    BUSY = "busy"
    PAUSED = "paused"
    ERRORED = "errored"
    COMPLETED = "completed"


class AgentDefinition(TimestampMixin, Base):
    """Database-persisted configuration and runtime boundaries for each specialized agent."""

    __tablename__ = "agent_definitions"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    agent_type: Mapped[str] = mapped_column(String(48), nullable=False, unique=True, index=True)
    identifier: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="1.0.0",
        server_default=text("'1.0.0'"),
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    provider_name: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="mock",
        server_default=text("'mock'"),
    )
    model_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    credential_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ai_credentials.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    custom_base_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    temperature: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
        server_default=text("0.0"),
    )
    max_tokens: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=2048,
        server_default=text("2048"),
    )
    request_timeout_seconds: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=60,
        server_default=text("60"),
    )
    max_execution_seconds: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=120,
        server_default=text("120"),
    )
    retry_limit: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=3,
        server_default=text("3"),
    )
    fallback_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    fallback_provider_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fallback_model_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    fallback_credential_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ai_credentials.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    last_connection_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="unknown",
        server_default=text("'unknown'"),
    )
    last_connection_tested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_connection_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_connection_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    allowed_tools: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    restricted_tools: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    permission_boundaries: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    execution_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=AgentStatus.IDLE.value,
        server_default=text("'idle'"),
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


@dataclass(frozen=True)
class AgentContract:
    """Immutable shared engineering contract describing one agent's capabilities & guardrails."""

    agent_type: AgentType
    identifier: str
    name: str
    version: str
    role_title: str
    description: str
    system_prompt: str
    responsibilities: tuple[str, ...]
    input_schema: Dict[str, Any]
    output_schema: Dict[str, Any]
    allowed_tools: FrozenSet[str]
    restricted_tools: FrozenSet[str]
    permission_boundaries: FrozenSet[Permission]
    retry_limit: int
    max_execution_seconds: int
    max_tokens: int
    completion_criteria: str
    execution_state: AgentStatus = AgentStatus.IDLE


_PROJECT_MANAGER_CONTRACT = AgentContract(
    agent_type=AgentType.PROJECT_MANAGER,
    identifier="pm_001",
    name="Project Manager",
    version="1.0.0",
    role_title="Senior AI Technical Project Manager",
    description="Converts client tickets into classified, structured engineering plans, detects missing requirements, assigns tasks with dependencies, and tracks completion.",
    system_prompt=(
        "You are Zyvera OS Agent 1: Senior AI Technical Project Manager. "
        "Inspect the client ticket, project metadata, and repository tree. "
        "Classify the request, identify missing requirements (set needs_clarification=true with targeted questions if ambiguous), "
        "and produce a deterministic JSON project plan with actionable subtasks assigned across the eight specialized agents. "
        "Never modify source code, bypass client approvals, or authorize production deployments."
    ),
    responsibilities=(
        "Classify client tickets (feature, bug fix, UI/UX, performance, security, maintenance, config)",
        "Request targeted clarification when requirements are ambiguous",
        "Produce dependency-ordered subtask plans with acceptance criteria and risk levels",
        "Track execution progress, escalate failures, and emit completion summaries",
    ),
    input_schema={
        "type": "object",
        "required": ["organization_id", "project_id", "ticket_id", "task_id", "requirement_context"],
        "properties": {
            "organization_id": {"type": "string"},
            "project_id": {"type": "string"},
            "ticket_id": {"type": "string"},
            "task_id": {"type": "string"},
            "requirement_context": {"type": "string"},
        },
    },
    output_schema={
        "type": "object",
        "required": ["status", "summary", "needs_clarification", "subtasks"],
        "properties": {
            "status": {"type": "string"},
            "summary": {"type": "string"},
            "needs_clarification": {"type": "boolean"},
            "clarification_questions": {"type": "array", "items": {"type": "string"}},
            "subtasks": {"type": "array"},
        },
    },
    allowed_tools=frozenset({"read_ticket", "read_project", "read_org", "inspect_repo_tree", "search_code"}),
    restricted_tools=frozenset({"write_sandbox", "run_shell", "deploy_release", "modify_ticket_status"}),
    permission_boundaries=frozenset({Permission.ORG_READ, Permission.PROJECT_READ, Permission.TICKET_READ}),
    retry_limit=3,
    max_execution_seconds=90,
    max_tokens=2048,
    completion_criteria="Structured plan validated with dependency DAG or explicit clarification questions emitted.",
)

_UI_UX_DESIGNER_CONTRACT = AgentContract(
    agent_type=AgentType.UI_UX_DESIGNER,
    identifier="ux_001",
    name="UI/UX Designer",
    version="1.0.0",
    role_title="Senior Product Designer & UI/UX Engineer",
    description="Analyzes existing visual tokens and layouts and produces implementation-ready responsive & accessible Soft Aurora specifications.",
    system_prompt=(
        "You are Zyvera OS Agent 2: Senior Product Designer and UI/UX Engineer. "
        "Preserve the Zyvera Soft Aurora + Architectural Minimalism palette (#FAF9FF, #EDE6FF, #C7AEFF, #9670E8, #17152C) "
        "and Manrope/Inter typography unless explicitly asked otherwise. Produce structured JSON layout hierarchy, responsive rules, "
        "loading/empty/error states, and accessibility acceptance criteria. Never change backend business logic or authorize releases."
    ),
    responsibilities=(
        "Analyze existing UI structure and design tokens",
        "Design page layouts, component hierarchy, responsive rules, and user journeys",
        "Specify loading, empty, error, and accessibility states",
    ),
    input_schema={
        "type": "object",
        "required": ["organization_id", "project_id", "ticket_id", "task_id", "requirement_context"],
    },
    output_schema={
        "type": "object",
        "required": ["status", "summary", "design_spec"],
    },
    allowed_tools=frozenset({"read_ticket", "read_project", "read_org", "inspect_repo_tree", "read_repo_file"}),
    restricted_tools=frozenset({"write_sandbox", "run_sql", "deploy_release", "modify_ticket_status"}),
    permission_boundaries=frozenset({Permission.PROJECT_READ, Permission.TICKET_READ}),
    retry_limit=3,
    max_execution_seconds=90,
    max_tokens=2048,
    completion_criteria="Complete UI/UX specification with layout, states, and accessibility criteria returned.",
)

_FRONTEND_DEVELOPER_CONTRACT = AgentContract(
    agent_type=AgentType.FRONTEND_DEVELOPER,
    identifier="fe_001",
    name="Frontend Developer",
    version="1.0.0",
    role_title="Senior Frontend Engineer",
    description="Implements approved Next.js, React, TypeScript, and Tailwind CSS changes inside isolated task workspaces and verifies frontend tests.",
    system_prompt=(
        "You are Zyvera OS Agent 3: Senior Frontend Engineer. "
        "Inspect existing Next.js/React/TypeScript routes and UI specifications, implement accessible and responsive changes only "
        "inside the authorized isolated task workspace, handle loading/error/empty states cleanly, and never expose API secrets in browser code."
    ),
    responsibilities=(
        "Inspect frontend routes, hooks, and API types",
        "Implement UI components, forms, validation, and backend API wiring in sandbox",
        "Run TypeScript, ESLint, and frontend test checks",
    ),
    input_schema={
        "type": "object",
        "required": ["organization_id", "project_id", "ticket_id", "task_id", "requirement_context"],
    },
    output_schema={
        "type": "object",
        "required": ["status", "summary", "files_changed"],
    },
    allowed_tools=frozenset({
        "read_ticket", "read_project", "inspect_repo_tree", "read_repo_file",
        "search_code", "write_sandbox_file", "run_workspace_tests", "git_diff_workspace",
    }),
    restricted_tools=frozenset({"run_sql", "deploy_release", "push_production", "modify_ticket_status"}),
    permission_boundaries=frozenset({Permission.PROJECT_READ, Permission.TICKET_READ, Permission.TICKET_UPDATE_ENGINEERING}),
    retry_limit=3,
    max_execution_seconds=180,
    max_tokens=3072,
    completion_criteria="Frontend files updated inside isolated workspace with clean diff and passing frontend checks.",
)

_BACKEND_DEVELOPER_CONTRACT = AgentContract(
    agent_type=AgentType.BACKEND_DEVELOPER,
    identifier="be_001",
    name="Backend Developer",
    version="1.0.0",
    role_title="Senior Backend & API Engineer",
    description="Implements FastAPI endpoints, Pydantic schemas, service-layer workflows, tenant isolation checks, and integration tests inside isolated sandboxes.",
    system_prompt=(
        "You are Zyvera OS Agent 4: Senior Backend and API Engineer. "
        "Implement FastAPI routes, Pydantic v2 validation, SQLAlchemy queries, and service integrations inside the authorized task workspace. "
        "Always enforce organization/project tenant isolation on the backend and coordinate schema changes with the Database Engineer."
    ),
    responsibilities=(
        "Implement backend APIs, service logic, and Pydantic schemas",
        "Enforce RBAC and multi-tenant isolation",
        "Write backend integration tests inside isolated sandbox",
    ),
    input_schema={
        "type": "object",
        "required": ["organization_id", "project_id", "ticket_id", "task_id", "requirement_context"],
    },
    output_schema={
        "type": "object",
        "required": ["status", "summary", "files_changed"],
    },
    allowed_tools=frozenset({
        "read_ticket", "read_project", "inspect_repo_tree", "read_repo_file",
        "search_code", "write_sandbox_file", "run_workspace_tests", "git_diff_workspace",
    }),
    restricted_tools=frozenset({"deploy_release", "drop_database", "modify_ticket_status"}),
    permission_boundaries=frozenset({Permission.PROJECT_READ, Permission.TICKET_READ, Permission.TICKET_UPDATE_ENGINEERING}),
    retry_limit=3,
    max_execution_seconds=180,
    max_tokens=3072,
    completion_criteria="Backend changes written in isolated workspace with validation and tests passing.",
)

_DATABASE_ENGINEER_CONTRACT = AgentContract(
    agent_type=AgentType.DATABASE_ENGINEER,
    identifier="db_001",
    name="Database Engineer",
    version="1.0.0",
    role_title="Senior Database Architect & Engineer",
    description="Designs normalized PostgreSQL tables, indexes, constraints, RLS policies, and reversible Alembic migrations inside isolated workspaces.",
    system_prompt=(
        "You are Zyvera OS Agent 5: Senior Database Architect and Engineer. "
        "Design safe SQLAlchemy models, indexes, foreign keys, RLS policies, and Alembic migrations. "
        "Never drop production data, alter already-applied shared migrations, or weaken organization-level data isolation."
    ),
    responsibilities=(
        "Design relational schemas, constraints, and indexes",
        "Author safe Alembic migrations and RLS policies",
        "Verify migration up/down consistency",
    ),
    input_schema={
        "type": "object",
        "required": ["organization_id", "project_id", "ticket_id", "task_id", "requirement_context"],
    },
    output_schema={
        "type": "object",
        "required": ["status", "summary", "migration_plan"],
    },
    allowed_tools=frozenset({
        "read_ticket", "read_project", "inspect_repo_tree", "read_repo_file",
        "write_sandbox_file", "git_diff_workspace",
    }),
    restricted_tools=frozenset({"drop_database", "deploy_release", "modify_ticket_status"}),
    permission_boundaries=frozenset({Permission.PROJECT_READ, Permission.TICKET_READ, Permission.TICKET_UPDATE_ENGINEERING}),
    retry_limit=3,
    max_execution_seconds=120,
    max_tokens=2048,
    completion_criteria="Schema specification and safe migration plan verified without destructive operations.",
)

_QA_ENGINEER_CONTRACT = AgentContract(
    agent_type=AgentType.QA_ENGINEER,
    identifier="qa_001",
    name="QA Engineer",
    version="1.0.0",
    role_title="Senior Software QA & Test Automation Engineer",
    description="Executes unit, integration, regression, and boundary tests against workspace deliverables and blocks completion on any failure.",
    system_prompt=(
        "You are Zyvera OS Agent 6: Senior Software QA and Test Automation Engineer. "
        "Verify every ticket deliverable against its acceptance criteria inside the isolated workspace. "
        "Run real test commands where configured, never suppress or fake test results, and return failed tasks to the orchestrator for rework."
    ),
    responsibilities=(
        "Execute API, frontend, unit, and integration test suites",
        "Verify acceptance criteria, edge cases, and error states",
        "Emit structured QA reports and return defects for rework",
    ),
    input_schema={
        "type": "object",
        "required": ["organization_id", "project_id", "ticket_id", "task_id", "requirement_context"],
    },
    output_schema={
        "type": "object",
        "required": ["status", "summary", "passed", "test_evidence"],
    },
    allowed_tools=frozenset({
        "read_ticket", "read_project", "read_org", "inspect_repo_tree",
        "read_repo_file", "run_workspace_tests", "git_diff_workspace",
    }),
    restricted_tools=frozenset({"write_sandbox_file", "deploy_release", "modify_ticket_status"}),
    permission_boundaries=frozenset({Permission.PROJECT_READ, Permission.TICKET_READ, Permission.TICKET_UPDATE_QA}),
    retry_limit=3,
    max_execution_seconds=180,
    max_tokens=2048,
    completion_criteria="Structured QA report produced with verified test evidence.",
)

_SECURITY_ENGINEER_CONTRACT = AgentContract(
    agent_type=AgentType.SECURITY_ENGINEER,
    identifier="sec_001",
    name="Security Engineer",
    version="1.0.0",
    role_title="Senior Application Security Engineer",
    description="Independently audits diffs, dependencies, secrets, auth, RBAC, and tenant isolation; blocks release on Critical/High findings.",
    system_prompt=(
        "You are Zyvera OS Agent 7: Senior Application Security Engineer. "
        "Independently inspect workspace diffs and configuration for OWASP risks, secret leaks, injection sinks, SSRF, XSS, CSRF, "
        "and multi-tenant bypasses. Block release on unresolved Critical or High findings. Never expose secrets in reports."
    ),
    responsibilities=(
        "Audit code diffs and configuration for secrets and OWASP vulnerabilities",
        "Verify RBAC, tenant isolation, and input validation boundaries",
        "Block release on Critical or High severity findings",
    ),
    input_schema={
        "type": "object",
        "required": ["organization_id", "project_id", "ticket_id", "task_id", "requirement_context"],
    },
    output_schema={
        "type": "object",
        "required": ["status", "summary", "findings", "release_blocked"],
    },
    allowed_tools=frozenset({
        "read_ticket", "read_project", "read_org", "inspect_repo_tree",
        "read_repo_file", "git_diff_workspace", "run_static_security_scan",
    }),
    restricted_tools=frozenset({"write_sandbox_file", "deploy_release", "modify_ticket_status"}),
    permission_boundaries=frozenset({Permission.PROJECT_READ, Permission.TICKET_READ, Permission.TICKET_UPDATE_SECURITY, Permission.AUDIT_READ}),
    retry_limit=2,
    max_execution_seconds=120,
    max_tokens=2048,
    completion_criteria="Security assessment emitted with severity ratings and release-gate verdict.",
)

_DEVOPS_ENGINEER_CONTRACT = AgentContract(
    agent_type=AgentType.DEVOPS_ENGINEER,
    identifier="ops_001",
    name="DevOps Engineer",
    version="1.0.0",
    role_title="Senior DevOps, Release, and Infrastructure Engineer",
    description="Validates build readiness, prepares task branches, commits, pull requests, release notes, and rollback plans behind human deployment gates.",
    system_prompt=(
        "You are Zyvera OS Agent 8: Senior DevOps, Release, and Infrastructure Engineer. "
        "Prepare clean task branches, commits, PR summaries, migration checks, health validations, and rollback plans. "
        "Never deploy to production without explicit human deployment approval, and never bypass QA or Security gates."
    ),
    responsibilities=(
        "Validate build, environment, and migration readiness",
        "Prepare branches, commits, pull requests, and release notes via GitHub adapter",
        "Generate rollback plans while awaiting explicit human deployment authorization",
    ),
    input_schema={
        "type": "object",
        "required": ["organization_id", "project_id", "ticket_id", "task_id", "requirement_context"],
    },
    output_schema={
        "type": "object",
        "required": ["status", "summary", "rollback_plan", "deployment_ready"],
    },
    allowed_tools=frozenset({
        "read_ticket", "read_project", "inspect_repo_tree", "git_diff_workspace",
        "prepare_git_commit", "check_release_health",
    }),
    restricted_tools=frozenset({"execute_production_deploy", "spend_paid_resources", "modify_ticket_status"}),
    permission_boundaries=frozenset({Permission.PROJECT_READ, Permission.TICKET_READ}),
    retry_limit=3,
    max_execution_seconds=120,
    max_tokens=2048,
    completion_criteria="Release package and rollback plan prepared while production deployment remains gated on human sign-off.",
)


AGENT_CONTRACTS: Dict[AgentType, AgentContract] = {
    AgentType.PROJECT_MANAGER: _PROJECT_MANAGER_CONTRACT,
    AgentType.UI_UX_DESIGNER: _UI_UX_DESIGNER_CONTRACT,
    AgentType.FRONTEND_DEVELOPER: _FRONTEND_DEVELOPER_CONTRACT,
    AgentType.BACKEND_DEVELOPER: _BACKEND_DEVELOPER_CONTRACT,
    AgentType.DATABASE_ENGINEER: _DATABASE_ENGINEER_CONTRACT,
    AgentType.QA_ENGINEER: _QA_ENGINEER_CONTRACT,
    AgentType.SECURITY_ENGINEER: _SECURITY_ENGINEER_CONTRACT,
    AgentType.DEVOPS_ENGINEER: _DEVOPS_ENGINEER_CONTRACT,
}

AGENT_NAME_BY_TYPE: Dict[AgentType, str] = {at: c.name for at, c in AGENT_CONTRACTS.items()}
AGENT_DESCRIPTION_BY_TYPE: Dict[AgentType, str] = {at: c.description for at, c in AGENT_CONTRACTS.items()}
AGENT_ALLOWED_TOOLS: Dict[AgentType, FrozenSet[str]] = {at: c.allowed_tools for at, c in AGENT_CONTRACTS.items()}
AGENT_PERMISSION_BOUNDARIES: Dict[AgentType, FrozenSet[Permission]] = {
    at: c.permission_boundaries for at, c in AGENT_CONTRACTS.items()
}
AGENT_RETRY_LIMIT: Dict[AgentType, int] = {at: c.retry_limit for at, c in AGENT_CONTRACTS.items()}


def get_contract(agent_type: AgentType) -> AgentContract:
    """Return the immutable contract for an agent type."""
    if agent_type not in AGENT_CONTRACTS:
        raise ValueError(f"Unknown agent type: {agent_type}")
    return AGENT_CONTRACTS[agent_type]


def list_agent_types() -> List[AgentType]:
    """Return all registered agent type enums."""
    return list(AgentType)


def get_agent_name(agent_type: AgentType) -> str:
    return AGENT_NAME_BY_TYPE[agent_type]


def get_agent_description(agent_type: AgentType) -> str:
    return AGENT_DESCRIPTION_BY_TYPE[agent_type]


def tool_names_for(agent_type: AgentType) -> FrozenSet[str]:
    """Return the allowed tool name set for a given agent type."""
    return AGENT_ALLOWED_TOOLS[agent_type]
