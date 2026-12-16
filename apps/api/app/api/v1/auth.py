"""Authentication routes: register, login, logout, and current user."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthenticatedPrincipal, get_current_principal
from app.core.rbac import Role
from app.core.security import (
    create_access_token,
    hash_password,
    persist_revoked_token,
    verify_password,
)
from app.db.session import get_db, set_rls_bypass, set_rls_org_context
from app.models.invitation import OrganizationInvitation
from app.models.membership import Membership
from app.models.organization import Organization
from app.models.user import User
from app.schemas.auth import (
    AcceptInviteRequest,
    LoginRequest,
    LogoutResponse,
    MeResponse,
    MembershipOut,
    OrganizationOut,
    RegisterRequest,
    TokenResponse,
    UserOut,
    slugify_name,
)
from app.services.audit import record_audit_log, security_logger


router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_client_account(
    payload: RegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Register a new client user and organization (always assigned CLIENT_ADMIN)."""
    existing_user = (
        await db.execute(select(User).where(User.email == payload.email))
    ).scalar_one_or_none()
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    slug = payload.organization_slug or slugify_name(payload.organization_name)
    existing_org = (
        await db.execute(select(Organization).where(Organization.slug == slug))
    ).scalar_one_or_none()
    if existing_org is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An organization with this slug already exists.",
        )

    organization = Organization(
        name=payload.organization_name,
        slug=slug,
        status="active",
    )
    user = User(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        is_active=True,
        is_verified=False,
    )
    db.add_all([organization, user])
    await db.flush()
    await set_rls_org_context(db, organization.id)

    membership = Membership(
        organization_id=organization.id,
        user_id=user.id,
        role=Role.CLIENT_ADMIN.value,
    )
    db.add(membership)
    await db.flush()

    await record_audit_log(
        db,
        organization_id=organization.id,
        actor_user_id=user.id,
        action="auth.register",
        entity_type="user",
        entity_id=user.id,
        metadata={"role": Role.CLIENT_ADMIN.value, "organization_slug": slug},
    )

    access_token, _, expires_in = create_access_token(
        user_id=user.id,
        organization_id=organization.id,
    )
    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
        organization=OrganizationOut.model_validate(organization),
        memberships=[MembershipOut.model_validate(membership)],
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Authenticate an existing user and issue a short-lived JWT access token."""
    user = (
        await db.execute(select(User).where(User.email == payload.email))
    ).scalar_one_or_none()

    if user is None:
        security_logger.warning("auth.login_failed", reason="unknown_email")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    await set_rls_bypass(db, True)
    memberships = list(
        (
            await db.execute(
                select(Membership)
                .where(Membership.user_id == user.id)
                .order_by(Membership.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    primary_org_id = memberships[0].organization_id if memberships else None
    if primary_org_id is not None:
        await set_rls_org_context(db, primary_org_id)

    if not verify_password(payload.password, user.password_hash):
        if primary_org_id is not None:
            await record_audit_log(
                db,
                organization_id=primary_org_id,
                actor_user_id=user.id,
                action="auth.login_failed",
                entity_type="user",
                entity_id=user.id,
                metadata={"reason": "invalid_password"},
            )
            await db.commit()
        else:
            security_logger.warning(
                "auth.login_failed",
                user_id=str(user.id),
                reason="invalid_password",
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        if primary_org_id is not None:
            await record_audit_log(
                db,
                organization_id=primary_org_id,
                actor_user_id=user.id,
                action="auth.login_blocked_inactive",
                entity_type="user",
                entity_id=user.id,
                metadata={"reason": "inactive_user"},
            )
            await db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )

    primary_org = None
    if primary_org_id is not None:
        primary_org = (
            await db.execute(select(Organization).where(Organization.id == primary_org_id))
        ).scalar_one_or_none()
        await record_audit_log(
            db,
            organization_id=primary_org_id,
            actor_user_id=user.id,
            action="auth.login_success",
            entity_type="user",
            entity_id=user.id,
            metadata={"membership_count": len(memberships)},
        )

    access_token, _, expires_in = create_access_token(
        user_id=user.id,
        organization_id=primary_org_id,
    )
    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
        organization=OrganizationOut.model_validate(primary_org) if primary_org else None,
        memberships=[MembershipOut.model_validate(m) for m in memberships],
    )


@router.post("/logout", response_model=LogoutResponse)
async def logout(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> LogoutResponse:
    """Revoke the current JWT access token and record a logout audit event."""
    jti = str(principal.token_payload["jti"])
    exp = int(principal.token_payload["exp"])
    await persist_revoked_token(
        db,
        jti=jti,
        user_id=principal.user.id,
        exp_timestamp=exp,
    )

    primary_org_id = (
        principal.memberships[0].organization_id if principal.memberships else None
    )
    if primary_org_id is not None:
        await set_rls_org_context(db, primary_org_id)
        await record_audit_log(
            db,
            organization_id=primary_org_id,
            actor_user_id=principal.user.id,
            action="auth.logout",
            entity_type="user",
            entity_id=principal.user.id,
            metadata={"jti": jti},
        )
    else:
        security_logger.info(
            "auth.logout",
            user_id=str(principal.user.id),
            jti=jti,
        )

    return LogoutResponse(message="Logged out successfully.")


@router.get("/me", response_model=MeResponse)
async def get_me(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> MeResponse:
    """Return the currently authenticated user profile and organization memberships."""
    return MeResponse(
        user=UserOut.model_validate(principal.user),
        memberships=[MembershipOut.model_validate(m) for m in principal.memberships],
    )


@router.post(
    "/accept-invite",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def accept_invitation(
    payload: AcceptInviteRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Complete account setup from a single-use invitation and issue a session token."""
    token_hash = hashlib.sha256(payload.token.strip().encode("utf-8")).hexdigest()
    await set_rls_bypass(db, True)
    invitation = (
        await db.execute(
            select(OrganizationInvitation).where(
                OrganizationInvitation.token_hash == token_hash
            )
        )
    ).scalar_one_or_none()

    if invitation is None or invitation.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invitation is invalid or has already been used.",
        )

    now = datetime.now(UTC)
    if invitation.expires_at <= now:
        invitation.status = "expired"
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Invitation has expired.",
        )

    org = (
        await db.execute(
            select(Organization).where(Organization.id == invitation.organization_id)
        )
    ).scalar_one_or_none()
    if org is None or org.status == "suspended":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Target organization is not active.",
        )

    existing_user = (
        await db.execute(select(User).where(User.email == invitation.email))
    ).scalar_one_or_none()
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Sign in and request direct membership.",
        )

    user = User(
        email=invitation.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        is_active=True,
        is_verified=True,
    )
    db.add(user)
    await db.flush()
    await set_rls_org_context(db, org.id)

    membership = Membership(
        organization_id=org.id,
        user_id=user.id,
        role=invitation.role,
    )
    db.add(membership)
    invitation.status = "accepted"
    invitation.accepted_at = now
    await db.flush()

    await record_audit_log(
        db,
        organization_id=org.id,
        actor_user_id=user.id,
        action="invitation.accepted",
        entity_type="organization_invitation",
        entity_id=invitation.id,
        metadata={"role": invitation.role, "email": invitation.email},
    )

    access_token, _, expires_in = create_access_token(
        user_id=user.id,
        organization_id=org.id,
    )
    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
        organization=OrganizationOut.model_validate(org),
        memberships=[MembershipOut.model_validate(membership)],
    )
