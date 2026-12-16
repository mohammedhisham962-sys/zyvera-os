"""ORM model registry exported for SQLAlchemy and Alembic metadata."""

from app.db.base import Base
from app.models.agent_definition import AgentDefinition
from app.models.ai_config import AIConnectionTest, AICredential, AIProviderConfig, AIUsageMetric
from app.models.audit_log import AuditLog
from app.models.invitation import OrganizationInvitation
from app.models.membership import Membership
from app.models.notification import Notification, NotificationPreference
from app.models.organization import Organization
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.revoked_token import RevokedToken
from app.models.task_planning import (
    AgentExecutionEvent,
    AgentTaskAssignment,
    ExecutionPlan,
    FailureRecord,
    OrchestrationRun,
    Subtask,
)
from app.models.ticket import Ticket
from app.models.ticket_approval import TicketApproval
from app.models.ticket_attachment import TicketAttachment
from app.models.ticket_comment import TicketComment
from app.models.ticket_transition import TicketTransition
from app.models.user import User
from app.models.workspace import ProjectRepoConfig, TaskWorkspace

__all__ = [
    "AIConnectionTest",
    "AICredential",
    "AIProviderConfig",
    "AIUsageMetric",
    "AgentDefinition",
    "AgentExecutionEvent",
    "AgentTaskAssignment",
    "AuditLog",
    "Base",
    "ExecutionPlan",
    "FailureRecord",
    "Membership",
    "Notification",
    "NotificationPreference",
    "OrchestrationRun",
    "Organization",
    "OrganizationInvitation",
    "Project",
    "ProjectMember",
    "ProjectRepoConfig",
    "RevokedToken",
    "Subtask",
    "TaskWorkspace",
    "Ticket",
    "TicketApproval",
    "TicketAttachment",
    "TicketComment",
    "TicketTransition",
    "User",
]
