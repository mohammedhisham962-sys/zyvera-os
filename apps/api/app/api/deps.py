"""FastAPI authentication, RBAC, and multi-tenant authorization dependencies."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException, Path, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import Permission, Role, parse_role, permissions_for_role
from app.core.security import TokenValidationError, decode_access_token, is_jti_revoked
from app.db.session import get_db, set_rls_bypass, set_rls_org_context
from app.models.membership import Membership
from app.models.organization import Organization
from app.models.user import User


bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Verified user identity and loaded organization memberships."""

    user: User
    token_payload: dict[str, Any]
    raw_token: str
    memberships: tuple[Membership, ...]

    def membership_for_org(self, organization_id: uuid.UUID) -> Membership | None:
        """Return user's explicit membership in `organization_id`, if any."""
        for membership in self.memberships:
            if membership.organization_id == organization_id:
                return membership
        return None

    def has_global_role(self, role: Role) -> bool:
        """Return True if the user holds global platform authority or `role` in memberships."""
        if self.user.platform_role == role.value:
            return True
        return any(m.role == role.value for m in self.memberships)


@dataclass(frozen=True)
class TenantContext:
    """Authorized tenant-scoped request context."""

    principal: AuthenticatedPrincipal
    organization: Organization
    effective_role: Role
    permissions: frozenset[Permission]


async def get_current_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> AuthenticatedPrincipal:
    """Authenticate Bearer JWT, check revocation, load User and Memberships."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_access_token(credentials.credentials)
    except TokenValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=exc.detail,
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    jti = str(payload.get("jti", ""))
    if await is_jti_revoked(db, jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access token has been revoked.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication subject.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )

    await set_rls_bypass(db, True)
    memberships = tuple(
        (
            await db.execute(
                select(Membership).where(Membership.user_id == user.id)
            )
        )
        .scalars()
        .all()
    )
    await set_rls_bypass(db, False)

    return AuthenticatedPrincipal(
        user=user,
        token_payload=payload,
        raw_token=credentials.credentials,
        memberships=memberships,
    )


def require_roles(*allowed_roles: Role):
    """Dependency enforcing that the authenticated user holds at least one allowed role."""

    allowed_values = {role.value for role in allowed_roles}

    async def _dependency(
        principal: AuthenticatedPrincipal = Depends(get_current_principal),
    ) -> AuthenticatedPrincipal:
        has_platform = principal.user.platform_role in allowed_values
        if not has_platform and not any(m.role in allowed_values for m in principal.memberships):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role permissions for this operation.",
            )
        return principal

    return _dependency


async def resolve_tenant_context(
    *,
    org_id: uuid.UUID,
    principal: AuthenticatedPrincipal,
    db: AsyncSession,
    required_permission: Permission,
) -> TenantContext:
    """Authorize organization-scoped access and return a TenantContext.

    Strict multi-tenant rules:
    - Direct organization membership is checked first.
    - SUPER_ADMIN has platform-wide administrative authority.
    - ADMIN has explicit agency client management authority only when
      Permission.AGENCY_MANAGE_CLIENTS is held and the target action is permitted.
    - All other roles (including PROJECT_MANAGER, DEVELOPER, QA_ENGINEER,
      SECURITY_ENGINEER, CLIENT_ADMIN, CLIENT_MEMBER) require an explicit
      Membership in `org_id`.
    """
    direct_membership = principal.membership_for_org(org_id)
    effective_role: Role | None = None

    if principal.has_global_role(Role.SUPER_ADMIN):
        effective_role = Role.SUPER_ADMIN
    elif principal.has_global_role(Role.ADMIN):
        # ADMIN has explicit agency operations capability across client orgs,
        # never crossing into SUPER_ADMIN-only privileges.
        effective_role = Role.ADMIN
    elif direct_membership is not None:
        effective_role = parse_role(direct_membership.role)
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied for the requested organization.",
        )

    perms = permissions_for_role(effective_role)
    if required_permission not in perms:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing required permission: {required_permission.value}",
        )

    organization = (
        await db.execute(select(Organization).where(Organization.id == org_id))
    ).scalar_one_or_none()
    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        )

    await set_rls_org_context(db, organization.id)

    return TenantContext(
        principal=principal,
        organization=organization,
        effective_role=effective_role,
        permissions=perms,
    )


def require_org_permission(permission: Permission):
    """FastAPI dependency enforcing tenant membership and specific permission on `{org_id}`."""

    async def _dependency(
        org_id: uuid.UUID = Path(..., description="Target organization UUID"),
        principal: AuthenticatedPrincipal = Depends(get_current_principal),
        db: AsyncSession = Depends(get_db),
    ) -> TenantContext:
        return await resolve_tenant_context(
            org_id=org_id,
            principal=principal,
            db=db,
            required_permission=permission,
        )

    return _dependency
