"""Tenant-scoped schemas for organizations, memberships, invitations, projects, tickets, and audit logs."""

from __future__ import annotations

import ipaddress
import re
import uuid
from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.core.rbac import Role
from app.core.security import normalize_email
from app.core.ticket_workflow import (
    STATIC_TRANSITIONS,
    TICKET_STATUSES,
    validate_workflow_rule_pairs,
)


ORG_SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PROJECT_KEY_PATTERN = re.compile(r"^[A-Z][A-Z0-9_-]{1,19}$")
BRANCH_PATTERN = re.compile(r"^[A-Za-z0-9._/-]{1,120}$")
GITHUB_REPO_PATH_PATTERN = re.compile(r"^/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?/?$")
GITLAB_REPO_PATH_PATTERN = re.compile(r"^/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+(?:\.git)?/?$")

_BLOCKED_HOSTS = frozenset(
    {
        "localhost",
        "127.0.0.1",
        "::1",
        "0.0.0.0",
        "metadata.google.internal",
        "169.254.169.254",
    }
)


def derive_project_key(name: str) -> str:
    """Derive a valid uppercase project key from a project name."""
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", name.strip().upper()).strip("_")
    if not cleaned:
        cleaned = "PRJ"
    if not cleaned[0].isalpha():
        cleaned = f"P_{cleaned}"
    cleaned = cleaned[:20].rstrip("_-")
    if len(cleaned) < 2:
        cleaned = f"{cleaned}1"
    return cleaned


def validate_branch_name(branch: str) -> str:
    """Validate git default branch names against unsafe path/ref characters."""
    cleaned = branch.strip()
    if (
        not BRANCH_PATTERN.match(cleaned)
        or ".." in cleaned
        or cleaned.startswith("/")
        or cleaned.endswith("/")
        or cleaned.endswith(".lock")
        or "@{" in cleaned
    ):
        raise ValueError("Invalid default branch name.")
    return cleaned


def validate_repository_url(
    url: str | None,
    provider: str | None = "github",
) -> str | None:
    """Strictly validate repository URLs to prevent SSRF, unsafe schemes, or credential leaks."""
    if url is None:
        return None
    cleaned = url.strip()
    if not cleaned:
        return None

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https":
        raise ValueError("Repository URL must use HTTPS.")
    if parsed.username or parsed.password:
        raise ValueError("Repository URL must not contain embedded credentials.")
    if not parsed.hostname:
        raise ValueError("Repository URL must include a valid hostname.")

    host = parsed.hostname.lower().rstrip(".")
    if (
        host in _BLOCKED_HOSTS
        or host.endswith(".localhost")
        or host.endswith(".local")
        or host.endswith(".internal")
    ):
        raise ValueError("Private, loopback, or internal repository hosts are prohibited.")

    try:
        ip_obj = ipaddress.ip_address(host)
        if not ip_obj.is_global:
            raise ValueError("Non-public IP repository hosts are prohibited.")
    except ValueError as exc:
        if "Non-public IP" in str(exc):
            raise

    path = parsed.path or ""
    prov = (provider or "github").lower()
    if prov == "github":
        if host not in {"github.com", "www.github.com"}:
            raise ValueError("GitHub repository URLs must use github.com.")
        if not GITHUB_REPO_PATH_PATTERN.match(path):
            raise ValueError("GitHub repository URL must follow https://github.com/<owner>/<repo>.")
    elif prov == "gitlab":
        if host not in {"gitlab.com", "www.gitlab.com"}:
            raise ValueError("GitLab repository URLs must use gitlab.com.")
        if not GITLAB_REPO_PATH_PATTERN.match(path):
            raise ValueError("GitLab repository URL must include namespace and repository path.")
    elif prov == "bitbucket":
        if host not in {"bitbucket.org", "www.bitbucket.org"}:
            raise ValueError("Bitbucket repository URLs must use bitbucket.org.")
        if not GITHUB_REPO_PATH_PATTERN.match(path):
            raise ValueError("Bitbucket repository URL must follow https://bitbucket.org/<workspace>/<repo>.")
    elif prov == "custom":
        if "." not in host or not path or path == "/":
            raise ValueError("Custom repository URL must include a public domain and repository path.")
    else:
        raise ValueError("Unsupported repository provider.")

    return cleaned.rstrip("/")


def normalize_tech_stack(items: list[str] | None) -> list[str]:
    """Clean and deduplicate technology stack labels."""
    if not items:
        return []
    if len(items) > 25:
        raise ValueError("Technology stack cannot exceed 25 entries.")
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in items:
        item = raw.strip()
        if not item:
            continue
        if len(item) > 50:
            raise ValueError("Each technology stack entry must be at most 50 characters.")
        key = item.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(item)
    return cleaned


class OrganizationCreateRequest(BaseModel):
    """Create a client organization (agency admin only)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=2, max_length=255)
    slug: str | None = Field(default=None, min_length=2, max_length=120)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 2:
            raise ValueError("Organization name must contain at least 2 characters.")
        return stripped

    @field_validator("slug", mode="before")
    @classmethod
    def clean_slug(cls, value: str | None) -> str | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        cleaned = value.strip().lower()
        if not ORG_SLUG_PATTERN.match(cleaned):
            raise ValueError("Slug must use lowercase letters, digits, and single hyphens.")
        return cleaned


class OrganizationUpdateRequest(BaseModel):
    """Update organization metadata (agency admin only)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=255)
    slug: str | None = Field(default=None, min_length=2, max_length=120)

    @field_validator("name")
    @classmethod
    def clean_optional_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if len(stripped) < 2:
            raise ValueError("Organization name must contain at least 2 characters.")
        return stripped

    @field_validator("slug", mode="before")
    @classmethod
    def clean_optional_slug(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if not ORG_SLUG_PATTERN.match(cleaned):
            raise ValueError("Slug must use lowercase letters, digits, and single hyphens.")
        return cleaned

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "OrganizationUpdateRequest":
        if self.name is None and self.slug is None:
            raise ValueError("At least one field (name or slug) must be provided.")
        return self


class OrganizationSummaryOut(BaseModel):
    """Organization summary with aggregate member and project counts."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    status: str
    member_count: int = 0
    project_count: int = 0
    created_at: datetime
    updated_at: datetime


class MembershipCreateRequest(BaseModel):
    """Add an existing user (by user_id or email) to an organization."""

    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID | None = None
    email: EmailStr | None = None
    role: Role

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, value: str | None) -> str | None:
        if isinstance(value, str):
            return normalize_email(value)
        return value

    @model_validator(mode="after")
    def validate_identifier(self) -> "MembershipCreateRequest":
        if self.user_id is None and self.email is None:
            raise ValueError("Either user_id or email must be provided.")
        return self


class MembershipRoleUpdateRequest(BaseModel):
    """Update a member's organization role."""

    model_config = ConfigDict(extra="forbid")

    role: Role


class MembershipDetailOut(BaseModel):
    """Organization membership paired with non-sensitive user profile fields."""

    id: uuid.UUID
    organization_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    user_email: EmailStr
    user_full_name: str
    user_is_active: bool
    created_at: datetime


class InvitationCreateRequest(BaseModel):
    """Invite a new user to onboard into an organization."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    full_name: str | None = Field(default=None, max_length=255)
    role: Role

    @field_validator("email", mode="before")
    @classmethod
    def normalize_invite_email(cls, value: str) -> str:
        if isinstance(value, str):
            return normalize_email(value)
        return value

    @field_validator("full_name")
    @classmethod
    def clean_invite_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class InvitationOut(BaseModel):
    """Organization invitation summary (never exposes token hash or raw secrets)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    email: EmailStr
    full_name: str | None
    role: str
    status: str
    expires_at: datetime
    accepted_at: datetime | None
    created_at: datetime


class InvitationCreatedOut(InvitationOut):
    """Response returned once upon invitation creation (dev setup link in development only)."""

    dev_setup_path: str | None = None


class ProjectCreateRequest(BaseModel):
    """Create a project inside an organization."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=2, max_length=255)
    project_key: str | None = Field(default=None, min_length=2, max_length=24)
    description: str | None = Field(default=None, max_length=4000)
    repository_provider: Literal["github", "gitlab", "bitbucket", "custom"] = "github"
    repository_url: str | None = Field(default=None, max_length=512)
    default_branch: str = Field(default="main", min_length=1, max_length=120)
    technology_stack: list[str] = Field(default_factory=list)
    project_manager_id: uuid.UUID | None = None

    @field_validator("name")
    @classmethod
    def clean_project_name(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 2:
            raise ValueError("Project name must contain at least 2 characters.")
        return stripped

    @field_validator("project_key", mode="before")
    @classmethod
    def clean_project_key(cls, value: str | None) -> str | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        cleaned = value.strip().upper()
        if not PROJECT_KEY_PATTERN.match(cleaned):
            raise ValueError(
                "Project key must start with A-Z and use 2-20 characters (A-Z, 0-9, _, -)."
            )
        return cleaned

    @field_validator("default_branch")
    @classmethod
    def clean_default_branch(cls, value: str) -> str:
        return validate_branch_name(value)

    @field_validator("technology_stack")
    @classmethod
    def clean_stack(cls, value: list[str]) -> list[str]:
        return normalize_tech_stack(value)

    @model_validator(mode="after")
    def validate_repo(self) -> "ProjectCreateRequest":
        self.repository_url = validate_repository_url(
            self.repository_url,
            self.repository_provider,
        )
        return self


class ProjectUpdateRequest(BaseModel):
    """Update project details and repository metadata."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=255)
    project_key: str | None = Field(default=None, min_length=2, max_length=24)
    description: str | None = Field(default=None, max_length=4000)
    repository_provider: Literal["github", "gitlab", "bitbucket", "custom"] | None = None
    repository_url: str | None = Field(default=None, max_length=512)
    default_branch: str | None = Field(default=None, min_length=1, max_length=120)
    technology_stack: list[str] | None = None
    project_manager_id: uuid.UUID | None = None

    @field_validator("name")
    @classmethod
    def clean_optional_project_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if len(stripped) < 2:
            raise ValueError("Project name must contain at least 2 characters.")
        return stripped

    @field_validator("project_key", mode="before")
    @classmethod
    def clean_optional_project_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if not PROJECT_KEY_PATTERN.match(cleaned):
            raise ValueError(
                "Project key must start with A-Z and use 2-20 characters (A-Z, 0-9, _, -)."
            )
        return cleaned

    @field_validator("default_branch")
    @classmethod
    def clean_optional_branch(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_branch_name(value)

    @field_validator("technology_stack")
    @classmethod
    def clean_optional_stack(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return normalize_tech_stack(value)


class ProjectMemberAssignRequest(BaseModel):
    """Assign an organization member to a project."""

    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
    project_role: Literal[
        "project_manager",
        "developer",
        "qa_engineer",
        "security_engineer",
        "client_stakeholder",
        "contributor",
    ] = "contributor"


class ProjectMemberOut(BaseModel):
    """Project member assignment with non-sensitive user metadata."""

    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    user_id: uuid.UUID
    project_role: str
    user_email: EmailStr
    user_full_name: str
    created_at: datetime


class ProjectOut(BaseModel):
    """Organization-scoped project response."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    organization_name: str | None = None
    organization_slug: str | None = None
    name: str
    project_key: str
    description: str | None
    repository_provider: str | None
    repository_url: str | None
    default_branch: str
    technology_stack: list[str]
    project_manager_id: uuid.UUID | None
    project_manager_name: str | None = None
    project_manager_email: EmailStr | None = None
    member_count: int = 0
    status: str
    created_at: datetime
    updated_at: datetime


class ProjectDetailOut(ProjectOut):
    """Full project detail payload including assigned project members."""

    members: list[ProjectMemberOut] = Field(default_factory=list)


TicketTypeLiteral = Literal["FEATURE", "BUG", "MAINTENANCE"]
TicketPriorityLiteral = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
TicketStatusLiteral = Literal[
    "SUBMITTED",
    "TRIAGE",
    "AWAITING_CLARIFICATION",
    "PLANNED",
    "APPROVED_FOR_DEVELOPMENT",
    "IN_PROGRESS",
    "CODE_REVIEW",
    "TESTING",
    "SECURITY_REVIEW",
    "CLIENT_REVIEW",
    "AWAITING_DEPLOYMENT_APPROVAL",
    "READY_TO_DEPLOY",
    "DEPLOYED",
    "COMPLETED",
    "REJECTED",
    "BLOCKED",
    "CANCELLED",
]


class WorkflowTransitionRule(BaseModel):
    """A single directed status transition in a project workflow configuration."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_status: TicketStatusLiteral = Field(alias="from")
    to_status: TicketStatusLiteral = Field(alias="to")


class ProjectWorkflowOut(BaseModel):
    """Effective per-project workflow configuration and canonical transition graph."""

    project_id: uuid.UUID
    disabled_transitions: list[WorkflowTransitionRule] = Field(default_factory=list)
    required_reasons: list[WorkflowTransitionRule] = Field(default_factory=list)
    blocking_enabled: bool = True
    cancellation_enabled: bool = True
    statuses: list[str] = Field(default_factory=lambda: list(TICKET_STATUSES))
    transitions: list[WorkflowTransitionRule] = Field(default_factory=list)


class ProjectWorkflowUpdateRequest(BaseModel):
    """Restrict the canonical workflow for a project. Cannot add transitions."""

    model_config = ConfigDict(extra="forbid")

    disabled_transitions: list[WorkflowTransitionRule] = Field(default_factory=list)
    required_reasons: list[WorkflowTransitionRule] = Field(default_factory=list)
    blocking_enabled: bool = True
    cancellation_enabled: bool = True

    @model_validator(mode="after")
    def validate_rules(self) -> "ProjectWorkflowUpdateRequest":
        disabled = [
            (rule.from_status, rule.to_status) for rule in self.disabled_transitions
        ]
        required = [
            (rule.from_status, rule.to_status) for rule in self.required_reasons
        ]
        validate_workflow_rule_pairs(disabled, required)
        return self

TICKET_NUMBER_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]{1,63}$")
SAFE_FILENAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$")
SAFE_STORAGE_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._/-]{1,256}$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_UNSAFE_HTML_RE = re.compile(r"(<\s*/?\s*script\b|javascript:|on\w+\s*=)", re.IGNORECASE)

ALLOWED_ATTACHMENT_CONTENT_TYPES: frozenset[str] = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/gif",
        "application/pdf",
        "text/plain",
        "text/markdown",
        "application/json",
        "text/csv",
        "application/zip",
    }
)


def sanitize_ticket_text(value: str, *, field_name: str, min_len: int, max_len: int) -> str:
    """Strip control characters, block inline script injection, and validate bounds."""
    cleaned = _CONTROL_CHARS_RE.sub("", value).strip()
    if len(cleaned) < min_len:
        raise ValueError(f"{field_name} must contain at least {min_len} characters.")
    if len(cleaned) > max_len:
        raise ValueError(f"{field_name} must be at most {max_len} characters.")
    if _UNSAFE_HTML_RE.search(cleaned):
        raise ValueError(f"{field_name} contains prohibited script or event-handler markup.")
    return cleaned


class TicketCreateRequest(BaseModel):
    """Submit a ticket inside an authorized organization project."""

    model_config = ConfigDict(extra="forbid")

    project_id: uuid.UUID
    ticket_number: str | None = Field(default=None, min_length=2, max_length=64)
    title: str = Field(..., min_length=3, max_length=255)
    description: str = Field(..., min_length=5, max_length=10000)
    ticket_type: TicketTypeLiteral = "FEATURE"
    priority: TicketPriorityLiteral = "MEDIUM"
    due_date: datetime | None = None

    @field_validator("ticket_number", mode="before")
    @classmethod
    def clean_ticket_number(cls, value: str | None) -> str | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        cleaned = value.strip().upper()
        if not TICKET_NUMBER_PATTERN.match(cleaned):
            raise ValueError(
                "Ticket number must use 2-64 uppercase characters (A-Z, 0-9, _, -)."
            )
        return cleaned

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        return sanitize_ticket_text(value, field_name="Title", min_len=3, max_len=255)

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str) -> str:
        return sanitize_ticket_text(
            value, field_name="Description", min_len=5, max_len=10000
        )


class TicketUpdateRequest(BaseModel):
    """Update ticket details (title, description, type, or due date)."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=3, max_length=255)
    description: str | None = Field(default=None, min_length=5, max_length=10000)
    ticket_type: TicketTypeLiteral | None = None
    due_date: datetime | None = None

    @field_validator("title")
    @classmethod
    def clean_opt_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return sanitize_ticket_text(value, field_name="Title", min_len=3, max_len=255)

    @field_validator("description")
    @classmethod
    def clean_opt_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return sanitize_ticket_text(
            value, field_name="Description", min_len=5, max_len=10000
        )


class TicketPriorityUpdateRequest(BaseModel):
    """Update ticket priority."""

    model_config = ConfigDict(extra="forbid")

    priority: TicketPriorityLiteral


class TicketStatusUpdateRequest(BaseModel):
    """Update ticket workflow status with optional reason and concurrency token."""

    model_config = ConfigDict(extra="forbid")

    status: TicketStatusLiteral
    reason: str | None = Field(default=None, max_length=2000)
    expected_version: int | None = Field(default=None, ge=1)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return sanitize_ticket_text(value, field_name="Reason", min_len=1, max_len=2000)


class TicketAssignRequest(BaseModel):
    """Assign or unassign a ticket owner."""

    model_config = ConfigDict(extra="forbid")

    assignee_id: uuid.UUID | None = None


class TicketCommentCreateRequest(BaseModel):
    """Add a sanitized comment to a ticket.

    Internal visibility is only honored for authorized agency staff; the API
    rejects internal comments from client roles.
    """

    model_config = ConfigDict(extra="forbid")

    body: str = Field(..., min_length=1, max_length=5000)
    visibility: Literal["public", "internal"] = "public"

    @field_validator("body")
    @classmethod
    def clean_comment_body(cls, value: str) -> str:
        return sanitize_ticket_text(
            value, field_name="Comment", min_len=1, max_len=5000
        )


class TicketClarificationCreateRequest(BaseModel):
    """Agency-initiated clarification question shown to the client."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(..., min_length=3, max_length=5000)
    expected_version: int | None = Field(default=None, ge=1)

    @field_validator("question")
    @classmethod
    def clean_question(cls, value: str) -> str:
        return sanitize_ticket_text(
            value, field_name="Clarification question", min_len=3, max_len=5000
        )


class TicketClarificationResponseCreateRequest(BaseModel):
    """Client response that returns a ticket to triage."""

    model_config = ConfigDict(extra="forbid")

    response: str = Field(..., min_length=1, max_length=5000)
    clarification_id: uuid.UUID | None = None
    expected_version: int | None = Field(default=None, ge=1)

    @field_validator("response")
    @classmethod
    def clean_response(cls, value: str) -> str:
        return sanitize_ticket_text(
            value, field_name="Clarification response", min_len=1, max_len=5000
        )


class TicketInternalNoteCreateRequest(BaseModel):
    """Agency-only internal note hidden from client responses."""

    model_config = ConfigDict(extra="forbid")

    body: str = Field(..., min_length=1, max_length=5000)

    @field_validator("body")
    @classmethod
    def clean_note_body(cls, value: str) -> str:
        return sanitize_ticket_text(
            value, field_name="Internal note", min_len=1, max_len=5000
        )


class TicketCommentOut(BaseModel):
    """Ticket comment response with non-sensitive author details."""

    id: uuid.UUID
    organization_id: uuid.UUID
    ticket_id: uuid.UUID
    author_id: uuid.UUID | None = None
    author_name: str
    author_email: EmailStr | None = None
    body: str
    visibility: Literal["public", "internal"] = "public"
    comment_type: str = "COMMENT"
    created_at: datetime
    updated_at: datetime


class TicketActivityOut(BaseModel):
    """Unified ticket activity event (transition, comment, clarification, attachment)."""

    id: uuid.UUID
    kind: Literal[
        "status_transition",
        "comment",
        "clarification_request",
        "clarification_response",
        "internal_note",
        "attachment",
    ]
    created_at: datetime
    actor_id: uuid.UUID | None = None
    actor_name: str | None = None
    actor_email: EmailStr | None = None
    from_status: str | None = None
    to_status: str | None = None
    reason: str | None = None
    body: str | None = None
    visibility: str | None = None
    filename: str | None = None
    content_type: str | None = None
    size_bytes: int | None = None


class TicketAttachmentCreateRequest(BaseModel):
    """Record attachment metadata without allowing unrestricted file uploads."""

    model_config = ConfigDict(extra="forbid")

    filename: str = Field(..., min_length=1, max_length=255)
    content_type: str = Field(..., min_length=3, max_length=120)
    size_bytes: int = Field(..., ge=1, le=25_000_000)
    storage_key: str | None = Field(default=None, max_length=256)

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, value: str) -> str:
        cleaned = value.strip()
        if (
            "/" in cleaned
            or "\\" in cleaned
            or ".." in cleaned
            or not SAFE_FILENAME_PATTERN.match(cleaned)
        ):
            raise ValueError(
                "Filename must be a safe basename without path separators or '..'."
            )
        return cleaned

    @field_validator("content_type")
    @classmethod
    def validate_content_type(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in ALLOWED_ATTACHMENT_CONTENT_TYPES:
            raise ValueError(f"Unsupported attachment content_type '{cleaned}'.")
        return cleaned

    @field_validator("storage_key", mode="before")
    @classmethod
    def validate_storage_key(cls, value: str | None) -> str | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        cleaned = value.strip()
        if (
            ".." in cleaned
            or "://" in cleaned
            or "\\" in cleaned
            or cleaned.startswith("/")
            or not SAFE_STORAGE_KEY_PATTERN.match(cleaned)
        ):
            raise ValueError("Invalid attachment storage_key.")
        return cleaned


class TicketAttachmentOut(BaseModel):
    """Ticket attachment metadata response."""

    id: uuid.UUID
    organization_id: uuid.UUID
    ticket_id: uuid.UUID
    uploaded_by: uuid.UUID | None
    uploader_name: str | None = None
    filename: str
    content_type: str
    size_bytes: int
    storage_key: str | None
    created_at: datetime


class TicketOut(BaseModel):
    """Organization-scoped ticket summary response."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    organization_name: str | None = None
    project_id: uuid.UUID
    project_name: str | None = None
    project_key: str | None = None
    ticket_number: str
    title: str
    description: str
    ticket_type: str
    priority: str
    status: str
    created_by: uuid.UUID
    creator_name: str | None = None
    assignee_id: uuid.UUID | None = None
    assignee_name: str | None = None
    assignee_email: EmailStr | None = None
    due_date: datetime | None = None
    assigned_agent: str | None = None
    version: int = 1
    blocked_from_status: str | None = None
    blocked_reason: str | None = None
    comment_count: int = 0
    attachment_count: int = 0
    created_at: datetime
    updated_at: datetime


class TicketDetailOut(TicketOut):
    """Full ticket detail payload including comments, attachments, and allowed transitions."""

    comments: list[TicketCommentOut] = Field(default_factory=list)
    attachments: list[TicketAttachmentOut] = Field(default_factory=list)
    allowed_transitions: list[str] = Field(default_factory=list)


class AuditLogOut(BaseModel):
    """Audit log entry response."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    actor_user_id: uuid.UUID | None
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    metadata: dict[str, Any] = Field(validation_alias="event_metadata")
    created_at: datetime


ApprovalTypeLiteral = Literal[
    "PLAN_APPROVAL",
    "AGENCY_REVIEW",
    "SECURITY_EXCEPTION",
    "CLIENT_REVIEW",
    "DEPLOYMENT_APPROVAL",
]


class TicketApprovalCreateRequest(BaseModel):
    """Create a version-pinned approval gate for a ticket deliverable."""

    model_config = ConfigDict(extra="forbid")

    approval_type: ApprovalTypeLiteral
    deliverable_ref: str | None = Field(default=None, max_length=255)
    summary: str | None = Field(default=None, max_length=2000)
    orchestration_run_id: uuid.UUID | None = None

    @field_validator("deliverable_ref", "summary")
    @classmethod
    def sanitize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class TicketApprovalDecisionRequest(BaseModel):
    """Approve or reject a pending version-pinned approval request."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected"]
    expected_deliverable_version: int = Field(..., ge=1)
    comment: str | None = Field(default=None, max_length=2000)
    advance_ticket: bool = False

    @field_validator("comment")
    @classmethod
    def sanitize_comment(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class TicketApprovalOut(BaseModel):
    """Approval request with deliverable version pin and actor details."""

    id: uuid.UUID
    organization_id: uuid.UUID
    organization_name: str | None = None
    ticket_id: uuid.UUID
    ticket_number: str | None = None
    ticket_title: str | None = None
    ticket_status: str | None = None
    ticket_version: int = 1
    orchestration_run_id: uuid.UUID | None = None
    approval_type: str
    status: str
    deliverable_version: int
    deliverable_ref: str | None = None
    summary: str | None = None
    requested_by: uuid.UUID | None = None
    requested_by_name: str | None = None
    decided_by: uuid.UUID | None = None
    decided_by_name: str | None = None
    decision_comment: str | None = None
    decided_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class NotificationOut(BaseModel):
    """In-app notification item."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    user_id: uuid.UUID
    ticket_id: uuid.UUID | None = None
    event_type: str
    title: str
    message: str
    channel: str
    delivery_status: str
    is_read: bool
    read_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict, validation_alias="event_metadata")
    created_at: datetime


class NotificationPreferenceOut(BaseModel):
    """Per-user notification channel preferences."""

    model_config = ConfigDict(from_attributes=True)

    in_app_enabled: bool
    email_enabled: bool
    muted_events: list[str] = Field(default_factory=list)


class NotificationPreferenceUpdateRequest(BaseModel):
    """Update notification preferences for the authenticated user."""

    model_config = ConfigDict(extra="forbid")

    in_app_enabled: bool = True
    email_enabled: bool = False
    muted_events: list[str] = Field(default_factory=list, max_length=32)
