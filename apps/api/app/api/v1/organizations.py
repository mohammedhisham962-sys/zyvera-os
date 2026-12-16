"""Organization, membership RBAC, onboarding invitation, and audit log endpoints."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.api.deps import (
    AuthenticatedPrincipal,
    TenantContext,
    require_org_permission,
    require_roles,
)
from app.core.config import get_settings
from app.core.rbac import INTERNAL_AGENCY_ROLES, Permission, Role, can_assign_role, parse_role
from app.db.session import get_db, set_rls_bypass, set_rls_org_context
from app.models.audit_log import AuditLog
from app.models.invitation import OrganizationInvitation
from app.models.membership import Membership
from app.models.organization import Organization
from app.models.project import Project
from app.models.user import User
from app.schemas.auth import slugify_name
from app.schemas.tenant import (
    AuditLogOut,
    InvitationCreatedOut,
    InvitationCreateRequest,
    InvitationOut,
    MembershipCreateRequest,
    MembershipDetailOut,
    MembershipRoleUpdateRequest,
    OrganizationCreateRequest,
    OrganizationSummaryOut,
    OrganizationUpdateRequest,
)
from app.services.audit import record_audit_log


router = APIRouter(prefix="/organizations", tags=["organizations"])


def _hash_invitation_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


async def _get_org_summary(db: AsyncSession, org: Organization) -> OrganizationSummaryOut:
    member_count = (
        await db.execute(
            select(func.count()).select_from(Membership).where(Membership.organization_id == org.id)
        )
    ).scalar_one()
    project_count = (
        await db.execute(
            select(func.count()).select_from(Project).where(Project.organization_id == org.id)
        )
    ).scalar_one()
    return OrganizationSummaryOut(
        id=org.id,
        name=org.name,
        slug=org.slug,
        status=org.status,
        member_count=int(member_count),
        project_count=int(project_count),
        created_at=org.created_at,
        updated_at=org.updated_at,
    )


def _assert_org_active_for_client_mutation(ctx: TenantContext) -> None:
    """Prevent client-side mutations when an organization is suspended."""
    if ctx.organization.status == "suspended" and ctx.effective_role not in {
        Role.SUPER_ADMIN,
        Role.ADMIN,
    }:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization is currently suspended.",
        )


@router.get("", response_model=list[OrganizationSummaryOut])
async def list_organizations(
    search: str | None = Query(default=None, max_length=120),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(active|suspended|archived)$"),
    _principal: AuthenticatedPrincipal = Depends(
        require_roles(Role.SUPER_ADMIN, Role.ADMIN)
    ),
    db: AsyncSession = Depends(get_db),
) -> list[OrganizationSummaryOut]:
    """List all client organizations for authorized agency administrators."""
    await set_rls_bypass(db, True)
    member_counts = (
        select(
            Membership.organization_id.label("org_id"),
            func.count(Membership.id).label("member_count"),
        )
        .group_by(Membership.organization_id)
        .subquery()
    )
    project_counts = (
        select(
            Project.organization_id.label("org_id"),
            func.count(Project.id).label("project_count"),
        )
        .group_by(Project.organization_id)
        .subquery()
    )

    stmt = (
        select(
            Organization,
            func.coalesce(member_counts.c.member_count, 0).label("member_count"),
            func.coalesce(project_counts.c.project_count, 0).label("project_count"),
        )
        .outerjoin(member_counts, Organization.id == member_counts.c.org_id)
        .outerjoin(project_counts, Organization.id == project_counts.c.org_id)
        .order_by(Organization.created_at.desc())
    )

    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(or_(Organization.name.ilike(term), Organization.slug.ilike(term)))

    if status_filter:
        stmt = stmt.where(Organization.status == status_filter)

    rows = (await db.execute(stmt)).all()
    return [
        OrganizationSummaryOut(
            id=org.id,
            name=org.name,
            slug=org.slug,
            status=org.status,
            member_count=int(m_count),
            project_count=int(p_count),
            created_at=org.created_at,
            updated_at=org.updated_at,
        )
        for org, m_count, p_count in rows
    ]


@router.post(
    "",
    response_model=OrganizationSummaryOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_organization(
    payload: OrganizationCreateRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_roles(Role.SUPER_ADMIN, Role.ADMIN)
    ),
    db: AsyncSession = Depends(get_db),
) -> OrganizationSummaryOut:
    """Create a new client organization (agency SUPER_ADMIN / ADMIN only)."""
    slug = payload.slug or slugify_name(payload.name)
    existing = (
        await db.execute(select(Organization).where(Organization.slug == slug))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An organization with this slug already exists.",
        )

    org = Organization(name=payload.name, slug=slug, status="active")
    db.add(org)
    await db.flush()
    await db.refresh(org)
    await set_rls_org_context(db, org.id)

    await record_audit_log(
        db,
        organization_id=org.id,
        actor_user_id=principal.user.id,
        action="organization.created",
        entity_type="organization",
        entity_id=org.id,
        metadata={"name": org.name, "slug": org.slug},
    )
    return await _get_org_summary(db, org)


@router.get("/{org_id}", response_model=OrganizationSummaryOut)
async def get_organization(
    ctx: TenantContext = Depends(require_org_permission(Permission.ORG_READ)),
    db: AsyncSession = Depends(get_db),
) -> OrganizationSummaryOut:
    """Return organization metadata and counts for an authorized member or admin."""
    return await _get_org_summary(db, ctx.organization)


@router.patch("/{org_id}", response_model=OrganizationSummaryOut)
async def update_organization(
    payload: OrganizationUpdateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.ORG_MANAGE)),
    db: AsyncSession = Depends(get_db),
) -> OrganizationSummaryOut:
    """Update organization name or slug (agency SUPER_ADMIN / ADMIN only)."""
    changes: dict[str, str] = {}
    if payload.slug is not None and payload.slug != ctx.organization.slug:
        conflict = (
            await db.execute(
                select(Organization).where(
                    Organization.slug == payload.slug,
                    Organization.id != ctx.organization.id,
                )
            )
        ).scalar_one_or_none()
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Another organization already uses this slug.",
            )
        changes["slug"] = payload.slug
        ctx.organization.slug = payload.slug

    if payload.name is not None and payload.name != ctx.organization.name:
        changes["name"] = payload.name
        ctx.organization.name = payload.name

    await db.flush()
    await db.refresh(ctx.organization)

    if changes:
        await record_audit_log(
            db,
            organization_id=ctx.organization.id,
            actor_user_id=ctx.principal.user.id,
            action="organization.updated",
            entity_type="organization",
            entity_id=ctx.organization.id,
            metadata={"updated_fields": sorted(changes.keys())},
        )
    return await _get_org_summary(db, ctx.organization)


@router.post("/{org_id}/activate", response_model=OrganizationSummaryOut)
async def activate_organization(
    ctx: TenantContext = Depends(require_org_permission(Permission.ORG_MANAGE)),
    db: AsyncSession = Depends(get_db),
) -> OrganizationSummaryOut:
    """Activate an organization (agency SUPER_ADMIN / ADMIN only)."""
    previous_status = ctx.organization.status
    ctx.organization.status = "active"
    await db.flush()
    await db.refresh(ctx.organization)

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="organization.activated",
        entity_type="organization",
        entity_id=ctx.organization.id,
        metadata={"previous_status": previous_status, "new_status": "active"},
    )
    return await _get_org_summary(db, ctx.organization)


@router.post("/{org_id}/suspend", response_model=OrganizationSummaryOut)
async def suspend_organization(
    ctx: TenantContext = Depends(require_org_permission(Permission.ORG_MANAGE)),
    db: AsyncSession = Depends(get_db),
) -> OrganizationSummaryOut:
    """Suspend an organization (agency SUPER_ADMIN / ADMIN only)."""
    previous_status = ctx.organization.status
    ctx.organization.status = "suspended"
    await db.flush()
    await db.refresh(ctx.organization)

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="organization.suspended",
        entity_type="organization",
        entity_id=ctx.organization.id,
        metadata={"previous_status": previous_status, "new_status": "suspended"},
    )
    return await _get_org_summary(db, ctx.organization)


@router.get("/{org_id}/memberships", response_model=list[MembershipDetailOut])
async def list_memberships(
    ctx: TenantContext = Depends(require_org_permission(Permission.MEMBERSHIP_READ)),
    db: AsyncSession = Depends(get_db),
) -> list[MembershipDetailOut]:
    """List all memberships scoped to `ctx.organization.id` with user details."""
    rows = (
        await db.execute(
            select(Membership)
            .options(joinedload(Membership.user))
            .where(Membership.organization_id == ctx.organization.id)
            .order_by(Membership.created_at.asc())
        )
    ).scalars().all()
    return [
        MembershipDetailOut(
            id=row.id,
            organization_id=row.organization_id,
            user_id=row.user_id,
            role=row.role,
            user_email=row.user.email,
            user_full_name=row.user.full_name,
            user_is_active=row.user.is_active,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.post(
    "/{org_id}/memberships",
    response_model=MembershipDetailOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_membership(
    payload: MembershipCreateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.MEMBERSHIP_MANAGE)),
    db: AsyncSession = Depends(get_db),
) -> MembershipDetailOut:
    """Add an existing user to the organization with strict privilege-escalation checks."""
    _assert_org_active_for_client_mutation(ctx)

    if not can_assign_role(ctx.effective_role, payload.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{ctx.effective_role.value}' cannot assign role '{payload.role.value}'.",
        )

    stmt = select(User)
    if payload.user_id is not None:
        stmt = stmt.where(User.id == payload.user_id)
    else:
        stmt = stmt.where(User.email == payload.email)
    target_user = (await db.execute(stmt)).scalar_one_or_none()
    if target_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Target user not found.",
        )

    existing = (
        await db.execute(
            select(Membership).where(
                Membership.organization_id == ctx.organization.id,
                Membership.user_id == target_user.id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User is already a member of this organization.",
        )

    membership = Membership(
        organization_id=ctx.organization.id,
        user_id=target_user.id,
        role=payload.role.value,
    )
    db.add(membership)
    await db.flush()

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="membership.created",
        entity_type="membership",
        entity_id=membership.id,
        metadata={
            "target_user_id": str(target_user.id),
            "role": payload.role.value,
        },
    )
    return MembershipDetailOut(
        id=membership.id,
        organization_id=membership.organization_id,
        user_id=membership.user_id,
        role=membership.role,
        user_email=target_user.email,
        user_full_name=target_user.full_name,
        user_is_active=target_user.is_active,
        created_at=membership.created_at,
    )


@router.patch("/{org_id}/memberships/{membership_id}", response_model=MembershipDetailOut)
async def update_membership_role(
    membership_id: uuid.UUID,
    payload: MembershipRoleUpdateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.MEMBERSHIP_MANAGE)),
    db: AsyncSession = Depends(get_db),
) -> MembershipDetailOut:
    """Update a member's role within `ctx.organization.id` and log the change."""
    _assert_org_active_for_client_mutation(ctx)

    membership = (
        await db.execute(
            select(Membership)
            .options(joinedload(Membership.user))
            .where(
                Membership.id == membership_id,
                Membership.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Membership not found.",
        )

    if membership.user_id == ctx.principal.user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Users cannot modify their own role.",
        )

    current_role = parse_role(membership.role)
    if not can_assign_role(ctx.effective_role, current_role) or not can_assign_role(
        ctx.effective_role, payload.role
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to modify this membership role.",
        )

    previous_role = membership.role
    membership.role = payload.role.value
    await db.flush()

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="membership.role_updated",
        entity_type="membership",
        entity_id=membership.id,
        metadata={
            "target_user_id": str(membership.user_id),
            "previous_role": previous_role,
            "new_role": payload.role.value,
        },
    )
    return MembershipDetailOut(
        id=membership.id,
        organization_id=membership.organization_id,
        user_id=membership.user_id,
        role=membership.role,
        user_email=membership.user.email,
        user_full_name=membership.user.full_name,
        user_is_active=membership.user.is_active,
        created_at=membership.created_at,
    )


@router.delete(
    "/{org_id}/memberships/{membership_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_membership(
    membership_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.MEMBERSHIP_MANAGE)),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Remove a membership from `ctx.organization.id` and log the removal."""
    _assert_org_active_for_client_mutation(ctx)

    membership = (
        await db.execute(
            select(Membership).where(
                Membership.id == membership_id,
                Membership.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Membership not found.",
        )

    if membership.user_id == ctx.principal.user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Users cannot remove their own membership.",
        )

    target_role = parse_role(membership.role)
    if not can_assign_role(ctx.effective_role, target_role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to remove this membership.",
        )

    removed_user_id = membership.user_id
    removed_role = membership.role
    await db.delete(membership)
    await db.flush()

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="membership.deleted",
        entity_type="membership",
        entity_id=membership_id,
        metadata={
            "target_user_id": str(removed_user_id),
            "removed_role": removed_role,
        },
    )


@router.get("/{org_id}/invitations", response_model=list[InvitationOut])
async def list_invitations(
    ctx: TenantContext = Depends(require_org_permission(Permission.MEMBERSHIP_READ)),
    db: AsyncSession = Depends(get_db),
) -> list[InvitationOut]:
    """List organization invitations without exposing token hashes or secrets."""
    rows = (
        await db.execute(
            select(OrganizationInvitation)
            .where(OrganizationInvitation.organization_id == ctx.organization.id)
            .order_by(OrganizationInvitation.created_at.desc())
        )
    ).scalars().all()
    return [InvitationOut.model_validate(row) for row in rows]


@router.post(
    "/{org_id}/invitations",
    response_model=InvitationCreatedOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_invitation(
    payload: InvitationCreateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.MEMBERSHIP_MANAGE)),
    db: AsyncSession = Depends(get_db),
) -> InvitationCreatedOut:
    """Create a single-use hashed invitation for secure client onboarding."""
    _assert_org_active_for_client_mutation(ctx)

    if not can_assign_role(ctx.effective_role, payload.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{ctx.effective_role.value}' cannot invite role '{payload.role.value}'.",
        )

    if (
        ctx.effective_role not in {Role.SUPER_ADMIN, Role.ADMIN}
        and payload.role in INTERNAL_AGENCY_ROLES
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Client administrators cannot invite internal agency roles.",
        )

    # Reject inviting a user who already has membership in this organization.
    existing_member = (
        await db.execute(
            select(Membership)
            .join(User, Membership.user_id == User.id)
            .where(
                Membership.organization_id == ctx.organization.id,
                User.email == payload.email,
            )
        )
    ).scalar_one_or_none()
    if existing_member is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email is already a member of this organization.",
        )

    # Supersede any prior pending invitations for the same email in this org.
    prior_pending = (
        await db.execute(
            select(OrganizationInvitation).where(
                OrganizationInvitation.organization_id == ctx.organization.id,
                OrganizationInvitation.email == payload.email,
                OrganizationInvitation.status == "pending",
            )
        )
    ).scalars().all()
    for prior in prior_pending:
        prior.status = "revoked"

    raw_token = secrets.token_urlsafe(32)
    invitation = OrganizationInvitation(
        organization_id=ctx.organization.id,
        email=payload.email,
        full_name=payload.full_name,
        role=payload.role.value,
        token_hash=_hash_invitation_token(raw_token),
        invited_by_user_id=ctx.principal.user.id,
        status="pending",
        expires_at=datetime.now(UTC) + timedelta(hours=72),
    )
    db.add(invitation)
    await db.flush()
    await db.refresh(invitation)

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="invitation.created",
        entity_type="organization_invitation",
        entity_id=invitation.id,
        metadata={"email": payload.email, "role": payload.role.value},
    )

    settings = get_settings()
    setup_path = (
        f"/accept-invite?token={raw_token}"
        if settings.app_env == "development"
        else None
    )
    return InvitationCreatedOut(
        id=invitation.id,
        organization_id=invitation.organization_id,
        email=invitation.email,
        full_name=invitation.full_name,
        role=invitation.role,
        status=invitation.status,
        expires_at=invitation.expires_at,
        accepted_at=invitation.accepted_at,
        created_at=invitation.created_at,
        dev_setup_path=setup_path,
    )


@router.delete(
    "/{org_id}/invitations/{invitation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def revoke_invitation(
    invitation_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.MEMBERSHIP_MANAGE)),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Revoke a pending organization invitation."""
    _assert_org_active_for_client_mutation(ctx)

    invitation = (
        await db.execute(
            select(OrganizationInvitation).where(
                OrganizationInvitation.id == invitation_id,
                OrganizationInvitation.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if invitation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation not found.",
        )

    invitation.status = "revoked"
    await db.flush()

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="invitation.revoked",
        entity_type="organization_invitation",
        entity_id=invitation.id,
        metadata={"email": invitation.email},
    )


@router.get("/{org_id}/audit-logs", response_model=list[AuditLogOut])
async def list_audit_logs(
    ctx: TenantContext = Depends(require_org_permission(Permission.AUDIT_READ)),
    db: AsyncSession = Depends(get_db),
) -> list[AuditLogOut]:
    """List audit log entries strictly scoped to `ctx.organization.id`."""
    rows = (
        await db.execute(
            select(AuditLog)
            .where(AuditLog.organization_id == ctx.organization.id)
            .order_by(AuditLog.created_at.desc())
        )
    ).scalars().all()
    return [AuditLogOut.model_validate(row) for row in rows]
