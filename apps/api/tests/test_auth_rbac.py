"""Automated tests for authentication, RBAC, audit logging, and multi-tenant isolation."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.rbac import Role
from app.core.security import create_access_token, hash_password, token_revocation_store
from app.db.session import get_db, set_rls_bypass
from app.main import create_app
from app.models import AuditLog, Membership, Organization, Project, RevokedToken, Ticket, User


@pytest.fixture
async def test_ctx():
    """Provide an isolated FastAPI client, DB session factory, and strict cleanup."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    created_org_ids: list[uuid.UUID] = []
    created_user_ids: list[uuid.UUID] = []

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

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        yield {
            "client": client,
            "session_factory": session_factory,
            "org_ids": created_org_ids,
            "user_ids": created_user_ids,
        }

    token_revocation_store.clear()
    app.dependency_overrides.clear()

    # Clean up in strict foreign-key dependency order.
    async with session_factory() as cleanup_session:
        await set_rls_bypass(cleanup_session, True)
        if created_org_ids:
            await cleanup_session.execute(
                delete(Ticket).where(Ticket.organization_id.in_(created_org_ids))
            )
            await cleanup_session.execute(
                delete(AuditLog).where(AuditLog.organization_id.in_(created_org_ids))
            )
            await cleanup_session.execute(
                delete(Project).where(Project.organization_id.in_(created_org_ids))
            )
            await cleanup_session.execute(
                delete(Membership).where(Membership.organization_id.in_(created_org_ids))
            )
            await cleanup_session.execute(
                delete(Organization).where(Organization.id.in_(created_org_ids))
            )
        if created_user_ids:
            await cleanup_session.execute(
                delete(RevokedToken).where(RevokedToken.user_id.in_(created_user_ids))
            )
            await cleanup_session.execute(
                delete(Membership).where(Membership.user_id.in_(created_user_ids))
            )
            await cleanup_session.execute(
                delete(User).where(User.id.in_(created_user_ids))
            )
        await cleanup_session.commit()

    await engine.dispose()


async def _register_org(ctx: dict, prefix: str) -> dict:
    """Register a unique organization + CLIENT_ADMIN user and track IDs for cleanup."""
    uid = uuid.uuid4().hex[:8]
    email = f"  {prefix}.{uid}@Example.COM  "
    password = f"StrongPass!{uid}"
    resp = await ctx["client"].post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": f"{prefix} Admin",
            "password": password,
            "organization_name": f"{prefix} Corp {uid}",
            "organization_slug": f"{prefix}-{uid}",
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    ctx["org_ids"].append(uuid.UUID(data["organization"]["id"]))
    ctx["user_ids"].append(uuid.UUID(data["user"]["id"]))
    data["_password"] = password
    return data


async def _create_user_with_membership(
    ctx: dict,
    *,
    org_id: uuid.UUID,
    role: Role,
    prefix: str,
    is_active: bool = True,
) -> tuple[User, str]:
    """Insert a test user and membership directly for RBAC/isolation testing."""
    uid = uuid.uuid4().hex[:8]
    password = f"StaffPass!{uid}"
    async with ctx["session_factory"]() as session:
        await set_rls_bypass(session, True)
        user = User(
            email=f"{prefix}.{uid}@example.com",
            full_name=f"{prefix} {uid}",
            password_hash=hash_password(password),
            is_active=is_active,
            is_verified=True,
        )
        session.add(user)
        await session.flush()
        membership = Membership(
            organization_id=org_id,
            user_id=user.id,
            role=role.value,
        )
        session.add(membership)
        await session.commit()
        ctx["user_ids"].append(user.id)
        return user, password


async def test_registration_normalization_and_no_privilege_escalation(test_ctx) -> None:
    """Verify registration normalizes email, hides password_hash, and blocks role injection."""
    client: AsyncClient = test_ctx["client"]
    uid = uuid.uuid4().hex[:8]

    # Attempt to inject SUPER_ADMIN during public registration must fail (extra="forbid").
    bad_resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"attacker.{uid}@example.com",
            "full_name": "Attacker",
            "password": f"StrongPass!{uid}",
            "organization_name": f"Attack {uid}",
            "role": "SUPER_ADMIN",
        },
    )
    assert bad_resp.status_code == 422

    reg = await _register_org(test_ctx, "alpha")
    assert reg["user"]["email"].endswith("@example.com")
    assert reg["user"]["email"] == reg["user"]["email"].lower()
    assert "password_hash" not in reg["user"]
    assert reg["memberships"][0]["role"] == Role.CLIENT_ADMIN.value

    # Verify audit log recorded registration without secrets.
    audit_resp = await client.get(
        f"/api/v1/organizations/{reg['organization']['id']}/audit-logs",
        headers={"Authorization": f"Bearer {reg['access_token']}"},
    )
    assert audit_resp.status_code == 200
    logs = audit_resp.json()
    assert any(entry["action"] == "auth.register" for entry in logs)
    assert "password" not in str(logs).lower()


async def test_duplicate_email_rejected(test_ctx) -> None:
    """Verify duplicate email registration returns 409 Conflict even with different casing."""
    reg = await _register_org(test_ctx, "dup")
    resp = await test_ctx["client"].post(
        "/api/v1/auth/register",
        json={
            "email": reg["user"]["email"].upper(),
            "full_name": "Duplicate User",
            "password": "AnotherStrongPassword!123",
            "organization_name": f"Another Org {uuid.uuid4().hex[:6]}",
        },
    )
    assert resp.status_code == 409


async def test_login_logout_and_incorrect_password_audit(test_ctx) -> None:
    """Verify login, /me, logout revocation, and incorrect password audit logging."""
    client: AsyncClient = test_ctx["client"]
    reg = await _register_org(test_ctx, "authflow")
    email = reg["user"]["email"]
    org_id = reg["organization"]["id"]

    # Wrong password -> 401 and audit log recorded.
    bad_login = await client.post(
        "/api/v1/auth/login",
        json={"email": email.upper(), "password": "WrongPassword999!"},
    )
    assert bad_login.status_code == 401

    # Valid login with uppercase + whitespace email.
    ok_login = await client.post(
        "/api/v1/auth/login",
        json={"email": f"  {email.upper()}  ", "password": reg["_password"]},
    )
    assert ok_login.status_code == 200
    login_data = ok_login.json()
    token = login_data["access_token"]
    assert "password_hash" not in login_data["user"]

    # /me works with valid token.
    me_resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["user"]["email"] == email

    # Logout revokes the token.
    logout_resp = await client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert logout_resp.status_code == 200

    me_after_logout = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_after_logout.status_code == 401

    # Verify audit trail using original registration token.
    audit_resp = await client.get(
        f"/api/v1/organizations/{org_id}/audit-logs",
        headers={"Authorization": f"Bearer {reg['access_token']}"},
    )
    actions = {entry["action"] for entry in audit_resp.json()}
    assert {"auth.register", "auth.login_failed", "auth.login_success", "auth.logout"}.issubset(actions)


async def test_expired_and_invalid_jwt_rejected(test_ctx) -> None:
    """Verify expired and tampered JWT tokens are rejected with 401 Unauthorized."""
    client: AsyncClient = test_ctx["client"]
    reg = await _register_org(test_ctx, "jwt")
    user_id = uuid.UUID(reg["user"]["id"])
    org_id = uuid.UUID(reg["organization"]["id"])

    expired_token, _, _ = create_access_token(
        user_id=user_id,
        organization_id=org_id,
        expires_delta=timedelta(seconds=-10),
    )
    expired_resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert expired_resp.status_code == 401
    assert "expired" in expired_resp.json()["detail"].lower()

    tampered_token = reg["access_token"][:-4] + "XXXX"
    tampered_resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tampered_token}"},
    )
    assert tampered_resp.status_code == 401

    malformed_resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer not.a.valid.jwt"},
    )
    assert malformed_resp.status_code == 401


async def test_inactive_user_blocked_at_login_and_api(test_ctx) -> None:
    """Verify inactive users cannot log in or use previously issued tokens."""
    client: AsyncClient = test_ctx["client"]
    reg = await _register_org(test_ctx, "inactive")
    org_id = uuid.UUID(reg["organization"]["id"])

    inactive_user, inactive_pw = await _create_user_with_membership(
        test_ctx,
        org_id=org_id,
        role=Role.CLIENT_MEMBER,
        prefix="disabled",
        is_active=False,
    )
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": inactive_user.email, "password": inactive_pw},
    )
    assert login_resp.status_code == 403

    token, _, _ = create_access_token(user_id=inactive_user.id, organization_id=org_id)
    me_resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_resp.status_code == 403


async def test_rbac_role_permissions_and_escalation_guards(test_ctx) -> None:
    """Verify all 8 RBAC roles and privilege-escalation protections."""
    client: AsyncClient = test_ctx["client"]

    # Create Agency org (for SUPER_ADMIN & ADMIN) and Client org.
    agency = await _register_org(test_ctx, "agency")
    agency_org_id = uuid.UUID(agency["organization"]["id"])
    client_org = await _register_org(test_ctx, "client")
    client_org_id = uuid.UUID(client_org["organization"]["id"])

    super_admin, sa_pw = await _create_user_with_membership(
        test_ctx, org_id=agency_org_id, role=Role.SUPER_ADMIN, prefix="sa"
    )
    admin_user, admin_pw = await _create_user_with_membership(
        test_ctx, org_id=agency_org_id, role=Role.ADMIN, prefix="adm"
    )
    pm_user, pm_pw = await _create_user_with_membership(
        test_ctx, org_id=client_org_id, role=Role.PROJECT_MANAGER, prefix="pm"
    )
    dev_user, dev_pw = await _create_user_with_membership(
        test_ctx, org_id=client_org_id, role=Role.DEVELOPER, prefix="dev"
    )
    qa_user, qa_pw = await _create_user_with_membership(
        test_ctx, org_id=client_org_id, role=Role.QA_ENGINEER, prefix="qa"
    )
    sec_user, sec_pw = await _create_user_with_membership(
        test_ctx, org_id=client_org_id, role=Role.SECURITY_ENGINEER, prefix="sec"
    )
    member_user, member_pw = await _create_user_with_membership(
        test_ctx, org_id=client_org_id, role=Role.CLIENT_MEMBER, prefix="mem"
    )

    async def _token_for(email: str, pw: str) -> str:
        r = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert r.status_code == 200
        return r.json()["access_token"]

    sa_tok = await _token_for(super_admin.email, sa_pw)
    admin_tok = await _token_for(admin_user.email, admin_pw)
    pm_tok = await _token_for(pm_user.email, pm_pw)
    dev_tok = await _token_for(dev_user.email, dev_pw)
    qa_tok = await _token_for(qa_user.email, qa_pw)
    sec_tok = await _token_for(sec_user.email, sec_pw)
    mem_tok = await _token_for(member_user.email, member_pw)
    client_admin_tok = client_org["access_token"]

    # CLIENT_ADMIN cannot assign SUPER_ADMIN, ADMIN, or DEVELOPER.
    for forbidden_role in (Role.SUPER_ADMIN, Role.ADMIN, Role.DEVELOPER):
        r = await client.post(
            f"/api/v1/organizations/{client_org_id}/memberships",
            headers={"Authorization": f"Bearer {client_admin_tok}"},
            json={"user_id": str(super_admin.id), "role": forbidden_role.value},
        )
        assert r.status_code == 403

    # ADMIN cannot assign SUPER_ADMIN.
    adm_sa_attempt = await client.post(
        f"/api/v1/organizations/{client_org_id}/memberships",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"user_id": str(admin_user.id), "role": Role.SUPER_ADMIN.value},
    )
    assert adm_sa_attempt.status_code == 403

    # SUPER_ADMIN can assign ADMIN on agency org (create standalone user without membership first).
    extra_user, _ = await _create_user_with_membership(
        test_ctx, org_id=agency_org_id, role=Role.CLIENT_MEMBER, prefix="promote"
    )
    # Find extra_user's membership id and promote via SUPER_ADMIN.
    mems_resp = await client.get(
        f"/api/v1/organizations/{agency_org_id}/memberships",
        headers={"Authorization": f"Bearer {sa_tok}"},
    )
    assert mems_resp.status_code == 200
    target_mem = next(m for m in mems_resp.json() if m["user_id"] == str(extra_user.id))
    promote_resp = await client.patch(
        f"/api/v1/organizations/{agency_org_id}/memberships/{target_mem['id']}",
        headers={"Authorization": f"Bearer {sa_tok}"},
        json={"role": Role.ADMIN.value},
    )
    assert promote_resp.status_code == 200
    assert promote_resp.json()["role"] == Role.ADMIN.value

    # CLIENT_MEMBER cannot create projects or read audit logs.
    proj_denied = await client.post(
        f"/api/v1/organizations/{client_org_id}/projects",
        headers={"Authorization": f"Bearer {mem_tok}"},
        json={"name": "Unauthorized Project"},
    )
    assert proj_denied.status_code == 403
    audit_denied = await client.get(
        f"/api/v1/organizations/{client_org_id}/audit-logs",
        headers={"Authorization": f"Bearer {mem_tok}"},
    )
    assert audit_denied.status_code == 403

    # PROJECT_MANAGER creates project, CLIENT_MEMBER creates ticket.
    proj_resp = await client.post(
        f"/api/v1/organizations/{client_org_id}/projects",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"name": "Portal Core"},
    )
    assert proj_resp.status_code == 201
    project_id = proj_resp.json()["id"]

    tkt_resp = await client.post(
        f"/api/v1/organizations/{client_org_id}/tickets",
        headers={"Authorization": f"Bearer {mem_tok}"},
        json={
            "project_id": project_id,
            "ticket_number": "ZYV-1",
            "title": "Add OAuth support",
            "description": "Support SSO login flow.",
            "ticket_type": "FEATURE",
            "priority": "HIGH",
        },
    )
    assert tkt_resp.status_code == 201
    ticket_id = tkt_resp.json()["id"]

    # CLIENT_MEMBER cannot change engineering status.
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {mem_tok}"},
            json={"status": "TRIAGE"},
        )
    ).status_code == 403

    # PROJECT_MANAGER moves SUBMITTED -> TRIAGE -> PLANNED -> APPROVED_FOR_DEVELOPMENT.
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json={"status": "TRIAGE"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json={"status": "PLANNED"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json={"status": "APPROVED_FOR_DEVELOPMENT"},
        )
    ).status_code == 200

    # DEVELOPER moves APPROVED_FOR_DEVELOPMENT -> IN_PROGRESS -> CODE_REVIEW, not TESTING.
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {dev_tok}"},
            json={"status": "IN_PROGRESS"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {dev_tok}"},
            json={"status": "CODE_REVIEW"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {dev_tok}"},
            json={"status": "TESTING"},
        )
    ).status_code == 403

    # QA_ENGINEER moves CODE_REVIEW -> TESTING, not COMPLETED.
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {qa_tok}"},
            json={"status": "TESTING"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {qa_tok}"},
            json={"status": "COMPLETED"},
        )
    ).status_code in {400, 403}

    # QA can send TESTING back to IN_PROGRESS; DEVELOPER reopens CODE_REVIEW.
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {qa_tok}"},
            json={"status": "IN_PROGRESS"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {dev_tok}"},
            json={"status": "CODE_REVIEW"},
        )
    ).status_code == 200

    # SECURITY_ENGINEER moves CODE_REVIEW -> TESTING and reads audit logs,
    # but cannot approve READY_TO_DEPLOY.
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {sec_tok}"},
            json={"status": "TESTING"},
        )
    ).status_code == 200
    assert (
        await client.get(
            f"/api/v1/organizations/{client_org_id}/audit-logs",
            headers={"Authorization": f"Bearer {sec_tok}"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {sec_tok}"},
            json={"status": "READY_TO_DEPLOY"},
        )
    ).status_code in {400, 403}

    # QA_ENGINEER moves TESTING -> SECURITY_REVIEW; SECURITY_ENGINEER moves SECURITY_REVIEW -> CLIENT_REVIEW;
    # CLIENT_MEMBER cannot authorize READY_TO_DEPLOY directly, only AWAITING_DEPLOYMENT_APPROVAL;
    # ADMIN authorizes READY_TO_DEPLOY -> DEPLOYED -> COMPLETED.
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {qa_tok}"},
            json={"status": "SECURITY_REVIEW"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {sec_tok}"},
            json={"status": "CLIENT_REVIEW"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {mem_tok}"},
            json={"status": "AWAITING_DEPLOYMENT_APPROVAL"},
        )
    ).status_code == 200
    # PROJECT_MANAGER cannot bypass admin deployment gate.
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json={"status": "READY_TO_DEPLOY"},
        )
    ).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"status": "READY_TO_DEPLOY"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"status": "DEPLOYED"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json={"status": "COMPLETED"},
        )
    ).status_code == 200


async def test_cross_organization_project_and_ticket_isolation(test_ctx) -> None:
    """Verify strict multi-tenant isolation across organizations, projects, tickets, and staff."""
    client: AsyncClient = test_ctx["client"]
    org_a = await _register_org(test_ctx, "orga")
    org_b = await _register_org(test_ctx, "orgb")

    org_a_id = org_a["organization"]["id"]
    org_b_id = org_b["organization"]["id"]
    tok_a = org_a["access_token"]
    tok_b = org_b["access_token"]

    # Org A creates a project and ticket.
    proj_a = await client.post(
        f"/api/v1/organizations/{org_a_id}/projects",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"name": "Org A Secret App"},
    )
    assert proj_a.status_code == 201
    proj_a_id = proj_a.json()["id"]

    tkt_a = await client.post(
        f"/api/v1/organizations/{org_a_id}/tickets",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={
            "project_id": proj_a_id,
            "ticket_number": "A-100",
            "title": "Fix Org A payment webhook",
            "description": "Confidential Org A issue",
        },
    )
    assert tkt_a.status_code == 201
    tkt_a_id = tkt_a.json()["id"]

    # Org B admin/member cannot access Org A organization, projects, tickets, or audit logs.
    assert (await client.get(f"/api/v1/organizations/{org_a_id}", headers={"Authorization": f"Bearer {tok_b}"})).status_code == 403
    assert (await client.get(f"/api/v1/organizations/{org_a_id}/projects", headers={"Authorization": f"Bearer {tok_b}"})).status_code == 403
    assert (await client.get(f"/api/v1/organizations/{org_a_id}/projects/{proj_a_id}", headers={"Authorization": f"Bearer {tok_b}"})).status_code == 403
    assert (await client.get(f"/api/v1/organizations/{org_a_id}/tickets", headers={"Authorization": f"Bearer {tok_b}"})).status_code == 403
    assert (await client.get(f"/api/v1/organizations/{org_a_id}/tickets/{tkt_a_id}", headers={"Authorization": f"Bearer {tok_b}"})).status_code == 403
    assert (await client.get(f"/api/v1/organizations/{org_a_id}/audit-logs", headers={"Authorization": f"Bearer {tok_b}"})).status_code == 403

    # Org B cannot fetch Org A's project/ticket under Org B's route OR attach a ticket to Org A's project_id.
    assert (await client.get(f"/api/v1/organizations/{org_b_id}/projects/{proj_a_id}", headers={"Authorization": f"Bearer {tok_b}"})).status_code == 404
    assert (await client.get(f"/api/v1/organizations/{org_b_id}/tickets/{tkt_a_id}", headers={"Authorization": f"Bearer {tok_b}"})).status_code == 404
    cross_tkt = await client.post(
        f"/api/v1/organizations/{org_b_id}/tickets",
        headers={"Authorization": f"Bearer {tok_b}"},
        json={
            "project_id": proj_a_id,
            "ticket_number": "B-999",
            "title": "Cross-tenant attach attempt",
            "description": "Must be rejected",
        },
    )
    assert cross_tkt.status_code == 404

    # Internal agency developer assigned ONLY to Org A cannot access Org B without explicit membership.
    dev_a, dev_a_pw = await _create_user_with_membership(
        test_ctx, org_id=uuid.UUID(org_a_id), role=Role.DEVELOPER, prefix="deva"
    )
    dev_login = await client.post("/api/v1/auth/login", json={"email": dev_a.email, "password": dev_a_pw})
    dev_tok = dev_login.json()["access_token"]
    assert (await client.get(f"/api/v1/organizations/{org_a_id}/tickets", headers={"Authorization": f"Bearer {dev_tok}"})).status_code == 200
    assert (await client.get(f"/api/v1/organizations/{org_b_id}/tickets", headers={"Authorization": f"Bearer {dev_tok}"})).status_code == 403


def test_wildcard_cors_prohibited() -> None:
    """Verify Settings explicitly rejects wildcard CORS origins."""
    base = get_settings()
    with pytest.raises(ValueError, match="Wildcard"):
        Settings(
            database_url=base.database_url,
            database_sync_url=base.database_sync_url,
            jwt_secret_key=base.jwt_secret_key,
            cors_origins="*",
        )


async def test_cors_allows_configured_origin_and_blocks_unlisted_origin(test_ctx) -> None:
    """Verify FastAPI CORSMiddleware allows configured origins and denies unknown ones."""
    client: AsyncClient = test_ctx["client"]
    allowed_origin = get_settings().cors_origin_list[0]

    ok_preflight = await client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": allowed_origin,
            "Access-Control-Request-Method": "POST",
        },
    )
    assert ok_preflight.headers.get("access-control-allow-origin") == allowed_origin
    assert ok_preflight.headers.get("access-control-allow-credentials") == "true"

    blocked_preflight = await client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert blocked_preflight.headers.get("access-control-allow-origin") is None


async def test_persistent_jwt_revocation_survives_memory_clear(test_ctx) -> None:
    """Verify logout revocation persists in PostgreSQL even after clearing the in-memory store."""
    client: AsyncClient = test_ctx["client"]
    reg = await _register_org(test_ctx, "revpersist")
    token = reg["access_token"]

    logout_res = await client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert logout_res.status_code == 200

    # Simulate worker restart by wiping the in-memory store.
    token_revocation_store.clear()

    me_res = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_res.status_code == 401
    assert "revoked" in me_res.json()["detail"].lower()


async def test_platform_super_admin_keeps_ticket_manage_even_with_client_admin_membership(
    test_ctx,
) -> None:
    """Verify platform_role=SUPER_ADMIN overrides lower org membership in resolve_tenant_context."""
    client: AsyncClient = test_ctx["client"]
    reg = await _register_org(test_ctx, "dualrole")
    org_id = reg["organization"]["id"]
    user_id = uuid.UUID(reg["user"]["id"])
    token = reg["access_token"]

    proj_res = await client.post(
        f"/api/v1/organizations/{org_id}/projects",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": "Dual Role Project"},
    )
    assert proj_res.status_code == 201
    project_id = proj_res.json()["id"]

    tkt_res = await client.post(
        f"/api/v1/organizations/{org_id}/tickets",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "project_id": project_id,
            "title": "Test Dual Role Ticket",
            "description": "Verify SUPER_ADMIN can manage tickets inside own client org.",
            "ticket_type": "FEATURE",
            "priority": "MEDIUM",
        },
    )
    assert tkt_res.status_code == 201
    ticket_id = tkt_res.json()["id"]

    # Ordinary CLIENT_ADMIN (platform_role=None) cannot start orchestration (requires ticket:manage)
    denied = await client.post(
        f"/api/v1/organizations/{org_id}/orchestration/tickets/{ticket_id}/run",
        headers={"Authorization": f"Bearer {token}"},
        json={"auto_approve_plan": True},
    )
    assert denied.status_code == 403
    assert "ticket:manage" in denied.json()["detail"]

    # Promote user to platform SUPER_ADMIN while keeping CLIENT_ADMIN org membership
    async with test_ctx["session_factory"]() as session:
        user_row = (await session.execute(select(User).where(User.id == user_id))).scalar_one()
        user_row.platform_role = Role.SUPER_ADMIN.value
        await session.commit()

    allowed_run = await client.post(
        f"/api/v1/organizations/{org_id}/orchestration/tickets/{ticket_id}/run",
        headers={"Authorization": f"Bearer {token}"},
        json={"auto_approve_plan": True},
    )
    assert allowed_run.status_code == 201
