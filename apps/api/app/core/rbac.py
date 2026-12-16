"""Role-Based Access Control (RBAC) definitions and authorization rules."""

from __future__ import annotations

from enum import Enum


class Role(str, Enum):
    """Canonical Zyvera OS platform and organization roles."""

    SUPER_ADMIN = "SUPER_ADMIN"
    ADMIN = "ADMIN"
    PROJECT_MANAGER = "PROJECT_MANAGER"
    DEVELOPER = "DEVELOPER"
    QA_ENGINEER = "QA_ENGINEER"
    SECURITY_ENGINEER = "SECURITY_ENGINEER"
    CLIENT_ADMIN = "CLIENT_ADMIN"
    CLIENT_MEMBER = "CLIENT_MEMBER"


INTERNAL_AGENCY_ROLES: frozenset[Role] = frozenset(
    {
        Role.SUPER_ADMIN,
        Role.ADMIN,
        Role.PROJECT_MANAGER,
        Role.DEVELOPER,
        Role.QA_ENGINEER,
        Role.SECURITY_ENGINEER,
    }
)

CLIENT_ROLES: frozenset[Role] = frozenset(
    {
        Role.CLIENT_ADMIN,
        Role.CLIENT_MEMBER,
    }
)


class Permission(str, Enum):
    """Fine-grained backend permissions enforced across API endpoints."""

    ORG_READ = "org:read"
    ORG_MANAGE = "org:manage"
    AGENCY_MANAGE_CLIENTS = "agency:manage_clients"

    MEMBERSHIP_READ = "membership:read"
    MEMBERSHIP_MANAGE = "membership:manage"
    MEMBERSHIP_ASSIGN_INTERNAL = "membership:assign_internal"
    MEMBERSHIP_ASSIGN_SUPER_ADMIN = "membership:assign_super_admin"

    PROJECT_READ = "project:read"
    PROJECT_CREATE = "project:create"
    PROJECT_UPDATE = "project:update"

    TICKET_READ = "ticket:read"
    TICKET_CREATE = "ticket:create"
    TICKET_MANAGE = "ticket:manage"
    TICKET_UPDATE_ENGINEERING = "ticket:update_engineering"
    TICKET_UPDATE_QA = "ticket:update_qa"
    TICKET_UPDATE_SECURITY = "ticket:update_security"

    AUDIT_READ = "audit:read"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.SUPER_ADMIN: frozenset(Permission),
    Role.ADMIN: frozenset(
        {
            Permission.ORG_READ,
            Permission.ORG_MANAGE,
            Permission.AGENCY_MANAGE_CLIENTS,
            Permission.MEMBERSHIP_READ,
            Permission.MEMBERSHIP_MANAGE,
            Permission.MEMBERSHIP_ASSIGN_INTERNAL,
            Permission.PROJECT_READ,
            Permission.PROJECT_CREATE,
            Permission.PROJECT_UPDATE,
            Permission.TICKET_READ,
            Permission.TICKET_CREATE,
            Permission.TICKET_MANAGE,
            Permission.TICKET_UPDATE_ENGINEERING,
            Permission.TICKET_UPDATE_QA,
            Permission.TICKET_UPDATE_SECURITY,
            Permission.AUDIT_READ,
        }
    ),
    Role.PROJECT_MANAGER: frozenset(
        {
            Permission.ORG_READ,
            Permission.MEMBERSHIP_READ,
            Permission.PROJECT_READ,
            Permission.PROJECT_CREATE,
            Permission.PROJECT_UPDATE,
            Permission.TICKET_READ,
            Permission.TICKET_CREATE,
            Permission.TICKET_MANAGE,
            Permission.TICKET_UPDATE_ENGINEERING,
            Permission.TICKET_UPDATE_QA,
        }
    ),
    Role.DEVELOPER: frozenset(
        {
            Permission.ORG_READ,
            Permission.PROJECT_READ,
            Permission.TICKET_READ,
            Permission.TICKET_UPDATE_ENGINEERING,
        }
    ),
    Role.QA_ENGINEER: frozenset(
        {
            Permission.ORG_READ,
            Permission.PROJECT_READ,
            Permission.TICKET_READ,
            Permission.TICKET_UPDATE_QA,
        }
    ),
    Role.SECURITY_ENGINEER: frozenset(
        {
            Permission.ORG_READ,
            Permission.PROJECT_READ,
            Permission.TICKET_READ,
            Permission.TICKET_UPDATE_SECURITY,
            Permission.AUDIT_READ,
        }
    ),
    Role.CLIENT_ADMIN: frozenset(
        {
            Permission.ORG_READ,
            Permission.MEMBERSHIP_READ,
            Permission.MEMBERSHIP_MANAGE,
            Permission.PROJECT_READ,
            Permission.PROJECT_CREATE,
            Permission.PROJECT_UPDATE,
            Permission.TICKET_READ,
            Permission.TICKET_CREATE,
            Permission.AUDIT_READ,
        }
    ),
    Role.CLIENT_MEMBER: frozenset(
        {
            Permission.ORG_READ,
            Permission.PROJECT_READ,
            Permission.TICKET_READ,
            Permission.TICKET_CREATE,
        }
    ),
}


def parse_role(raw_role: str) -> Role:
    """Parse a stored role string into a strict Role enum."""
    try:
        return Role(raw_role)
    except ValueError as exc:
        raise ValueError(f"Unsupported role '{raw_role}'.") from exc


def permissions_for_role(role: Role) -> frozenset[Permission]:
    """Return the immutable permission set granted to a role."""
    return ROLE_PERMISSIONS[role]


def can_assign_role(actor_role: Role, target_role: Role) -> bool:
    """Enforce privilege-escalation safeguards when assigning or modifying roles."""
    if actor_role == Role.SUPER_ADMIN:
        return True
    if actor_role == Role.ADMIN:
        return target_role != Role.SUPER_ADMIN
    if actor_role == Role.CLIENT_ADMIN:
        return target_role in CLIENT_ROLES
    return False
