"""Tests for client organization management, member lifecycle, onboarding, and audit logs."""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.rbac import Role
from app.core.security import hash_password, token_revocation_store
from app.db.session import get_db, set_rls_bypass
from app.main import create_app
from app.models import (
    AuditLog,
    Membership,
    Organization,
    OrganizationInvitation,
    Project,
    Ticket,
    User,
)


@pytest.fixture
async def org_ctx():
    """Isolated FastAPI test client and DB session factory with strict cleanup."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    org_ids: list[uuid.UUID] = []
    user_ids: list[uuid.UUID] = []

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
            "org_ids": org_ids,
            "user_ids": user_ids,
        }

    token_revocation_store.clear()
    app.dependency_overrides.clear()

    async with session_factory() as cleanup:
        await set_rls_bypass(cleanup, True)
        if org_ids:
            await cleanup.execute(delete(Ticket).where(Ticket.organization_id.in_(org_ids)))
            await cleanup.execute(
                delete(OrganizationInvitation).where(
                    OrganizationInvitation.organization_id.in_(org_ids)
                )
            )
            await cleanup.execute(delete(AuditLog).where(AuditLog.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Project).where(Project.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Membership).where(Membership.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Organization).where(Organization.id.in_(org_ids)))
        if user_ids:
            await cleanup.execute(delete(Membership).where(Membership.user_id.in_(user_ids)))
            await cleanup.execute(delete(User).where(User.id.in_(user_ids)))
        await cleanup.commit()

    await engine.dispose()


async def _seed_agency_admin(ctx: dict, role: Role = Role.ADMIN) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4().hex[:8]
    password = f"AgencyPass!{uid}"
    email = f"agency.{uid}@example.com"
    async with ctx["session_factory"]() as session:
        await set_rls_bypass(session, True)
        org = Organization(name=f"Zyvera HQ {uid}", slug=f"zyvera-hq-{uid}", status="active")
        user = User(
            email=email,
            full_name=f"Agency {role.value}",
            password_hash=hash_password(password),
            is_active=True,
            is_verified=True,
        )
        session.add_all([org, user])
        await session.flush()
        session.add(Membership(organization_id=org.id, user_id=user.id, role=role.value))
        await session.commit()
        ctx["org_ids"].append(org.id)
        ctx["user_ids"].append(user.id)

    login = await ctx["client"].post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200
    return org.id, login.json()["access_token"]


async def _register_client(ctx: dict, prefix: str) -> dict:
    uid = uuid.uuid4().hex[:8]
    password = f"ClientPass!{uid}"
    res = await ctx["client"].post(
        "/api/v1/auth/register",
        json={
            "email": f"{prefix}.{uid}@example.com",
            "full_name": f"{prefix} Owner",
            "password": password,
            "organization_name": f"{prefix} Org {uid}",
            "organization_slug": f"{prefix}-org-{uid}",
        },
    )
    assert res.status_code == 201
    data = res.json()
    ctx["org_ids"].append(uuid.UUID(data["organization"]["id"]))
    ctx["user_ids"].append(uuid.UUID(data["user"]["id"]))
    data["_password"] = password
    return data


async def test_organization_crud_listing_search_and_suspension(org_ctx) -> None:
    """Test org creation, search/status listing, update, activation/suspension, and audit logs."""
    client: AsyncClient = org_ctx["client"]
    _, admin_token = await _seed_agency_admin(org_ctx, Role.ADMIN)

    uid = uuid.uuid4().hex[:8]
    # 1. Create organization
    create_res = await client.post(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"name": f"Nova Logistics {uid}", "slug": f"nova-logistics-{uid}"},
    )
    assert create_res.status_code == 201, create_res.text
    created = create_res.json()
    org_id = uuid.UUID(created["id"])
    org_ctx["org_ids"].append(org_id)
    assert created["status"] == "active"
    assert created["member_count"] == 0
    assert created["project_count"] == 0

    # Duplicate slug -> 409
    dup_res = await client.post(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"name": "Nova Duplicate", "slug": created["slug"]},
    )
    assert dup_res.status_code == 409

    # 2. List with search and status filters
    list_res = await client.get(
        f"/api/v1/organizations?search=nova-logistics-{uid}&status=active",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert list_res.status_code == 200
    assert len(list_res.json()) == 1
    assert list_res.json()[0]["id"] == str(org_id)

    # 3. Update organization
    patch_res = await client.patch(
        f"/api/v1/organizations/{org_id}",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"name": f"Nova Global {uid}"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["name"] == f"Nova Global {uid}"

    # 4. Suspend and re-activate organization
    suspend_res = await client.post(
        f"/api/v1/organizations/{org_id}/suspend",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert suspend_res.status_code == 200
    assert suspend_res.json()["status"] == "suspended"

    suspended_filter = await client.get(
        f"/api/v1/organizations?status=suspended&search={uid}",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert len(suspended_filter.json()) == 1

    activate_res = await client.post(
        f"/api/v1/organizations/{org_id}/activate",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert activate_res.status_code == 200
    assert activate_res.json()["status"] == "active"

    # 5. Verify audit logs recorded every lifecycle action
    audit_res = await client.get(
        f"/api/v1/organizations/{org_id}/audit-logs",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert audit_res.status_code == 200
    actions = {item["action"] for item in audit_res.json()}
    assert {
        "organization.created",
        "organization.updated",
        "organization.suspended",
        "organization.activated",
    }.issubset(actions)


async def test_unauthorized_agency_administration_blocked(org_ctx) -> None:
    """Verify clients cannot list, create, update, or suspend organizations."""
    client: AsyncClient = org_ctx["client"]
    client_data = await _register_client(org_ctx, "nonadmin")
    client_tok = client_data["access_token"]
    client_org_id = client_data["organization"]["id"]

    assert (
        await client.get(
            "/api/v1/organizations",
            headers={"Authorization": f"Bearer {client_tok}"},
        )
    ).status_code == 403

    assert (
        await client.post(
            "/api/v1/organizations",
            headers={"Authorization": f"Bearer {client_tok}"},
            json={"name": "Rogue Org"},
        )
    ).status_code == 403

    assert (
        await client.patch(
            f"/api/v1/organizations/{client_org_id}",
            headers={"Authorization": f"Bearer {client_tok}"},
            json={"name": "Hijacked Name"},
        )
    ).status_code == 403

    assert (
        await client.post(
            f"/api/v1/organizations/{client_org_id}/suspend",
            headers={"Authorization": f"Bearer {client_tok}"},
        )
    ).status_code == 403


async def test_client_onboarding_invitation_member_lifecycle_and_isolation(org_ctx) -> None:
    """Test complete client onboarding flow, member role updates/removal, and isolation."""
    client: AsyncClient = org_ctx["client"]
    _, admin_token = await _seed_agency_admin(org_ctx, Role.ADMIN)
    other_org = await _register_client(org_ctx, "other")
    other_org_id = other_org["organization"]["id"]

    # 1. Agency admin creates new client organization
    uid = uuid.uuid4().hex[:8]
    org_res = await client.post(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"name": f"Onboarded Corp {uid}", "slug": f"onboarded-{uid}"},
    )
    assert org_res.status_code == 201
    org_id = org_res.json()["id"]
    org_ctx["org_ids"].append(uuid.UUID(org_id))

    # 2. Agency admin invites initial CLIENT_ADMIN
    invited_admin_email = f"cadmin.{uid}@example.com"
    inv_res = await client.post(
        f"/api/v1/organizations/{org_id}/invitations",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "email": invited_admin_email,
            "full_name": "Initial Client Admin",
            "role": Role.CLIENT_ADMIN.value,
        },
    )
    assert inv_res.status_code == 201, inv_res.text
    inv_body = inv_res.json()
    setup_path = inv_body["dev_setup_path"]
    assert setup_path and setup_path.startswith("/accept-invite?token=")
    invite_token = setup_path.split("token=")[1]

    # GET /invitations must NEVER expose raw token or token_hash
    inv_list = await client.get(
        f"/api/v1/organizations/{org_id}/invitations",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert inv_list.status_code == 200
    assert "token_hash" not in str(inv_list.json())
    assert invite_token not in str(inv_list.json())

    # 3. Client administrator completes secure onboarding setup
    accept_res = await client.post(
        "/api/v1/auth/accept-invite",
        json={
            "token": invite_token,
            "full_name": "Initial Client Admin",
            "password": f"OnboardPass!{uid}",
        },
    )
    assert accept_res.status_code == 201, accept_res.text
    cadmin_data = accept_res.json()
    cadmin_id = uuid.UUID(cadmin_data["user"]["id"])
    cadmin_token = cadmin_data["access_token"]
    cadmin_mem_id = cadmin_data["memberships"][0]["id"]
    org_ctx["user_ids"].append(cadmin_id)
    assert cadmin_data["memberships"][0]["role"] == Role.CLIENT_ADMIN.value

    # Token cannot be reused
    replay_res = await client.post(
        "/api/v1/auth/accept-invite",
        json={
            "token": invite_token,
            "full_name": "Replay Attacker",
            "password": "ReplayPassword!123",
        },
    )
    assert replay_res.status_code == 400

    # 4. Client admin can access own org, CANNOT access other org or list agency orgs
    assert (
        await client.get(
            f"/api/v1/organizations/{org_id}",
            headers={"Authorization": f"Bearer {cadmin_token}"},
        )
    ).status_code == 200
    assert (
        await client.get(
            f"/api/v1/organizations/{other_org_id}",
            headers={"Authorization": f"Bearer {cadmin_token}"},
        )
    ).status_code == 403
    assert (
        await client.get(
            "/api/v1/organizations",
            headers={"Authorization": f"Bearer {cadmin_token}"},
        )
    ).status_code == 403

    # 5. Client admin cannot modify their own role
    self_role_res = await client.patch(
        f"/api/v1/organizations/{org_id}/memberships/{cadmin_mem_id}",
        headers={"Authorization": f"Bearer {cadmin_token}"},
        json={"role": Role.SUPER_ADMIN.value},
    )
    assert self_role_res.status_code == 403

    # 6. Client admin invites a CLIENT_MEMBER, then accepts invite, updates role, and removes member
    member_email = f"cmember.{uid}@example.com"
    mem_inv = await client.post(
        f"/api/v1/organizations/{org_id}/invitations",
        headers={"Authorization": f"Bearer {cadmin_token}"},
        json={"email": member_email, "role": Role.CLIENT_MEMBER.value},
    )
    assert mem_inv.status_code == 201
    mem_token_raw = mem_inv.json()["dev_setup_path"].split("token=")[1]

    mem_accept = await client.post(
        "/api/v1/auth/accept-invite",
        json={
            "token": mem_token_raw,
            "full_name": "Client Team Member",
            "password": f"MemberPass!{uid}",
        },
    )
    assert mem_accept.status_code == 201
    member_id = uuid.UUID(mem_accept.json()["user"]["id"])
    member_mem_id = mem_accept.json()["memberships"][0]["id"]
    member_jwt = mem_accept.json()["access_token"]
    org_ctx["user_ids"].append(member_id)

    # CLIENT_MEMBER cannot invite or manage memberships
    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/invitations",
            headers={"Authorization": f"Bearer {member_jwt}"},
            json={"email": f"blocked.{uid}@example.com", "role": Role.CLIENT_MEMBER.value},
        )
    ).status_code == 403

    # CLIENT_ADMIN upgrades CLIENT_MEMBER -> CLIENT_ADMIN
    role_patch = await client.patch(
        f"/api/v1/organizations/{org_id}/memberships/{member_mem_id}",
        headers={"Authorization": f"Bearer {cadmin_token}"},
        json={"role": Role.CLIENT_ADMIN.value},
    )
    assert role_patch.status_code == 200
    assert role_patch.json()["role"] == Role.CLIENT_ADMIN.value

    # CLIENT_ADMIN removes the member
    del_res = await client.delete(
        f"/api/v1/organizations/{org_id}/memberships/{member_mem_id}",
        headers={"Authorization": f"Bearer {cadmin_token}"},
    )
    assert del_res.status_code == 204

    # Re-add existing user directly by email
    readd_res = await client.post(
        f"/api/v1/organizations/{org_id}/memberships",
        headers={"Authorization": f"Bearer {cadmin_token}"},
        json={"email": member_email, "role": Role.CLIENT_MEMBER.value},
    )
    assert readd_res.status_code == 201
    assert readd_res.json()["user_email"] == member_email

    # Suspending the organization blocks CLIENT_ADMIN member mutations
    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/suspend",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
    ).status_code == 200
    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/invitations",
            headers={"Authorization": f"Bearer {cadmin_token}"},
            json={"email": f"suspended.{uid}@example.com", "role": Role.CLIENT_MEMBER.value},
        )
    ).status_code == 403

    # Verify audit logs contain onboarding & membership actions and zero secrets
    audits = await client.get(
        f"/api/v1/organizations/{org_id}/audit-logs",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert audits.status_code == 200
    audit_payload = audits.json()
    actions = {a["action"] for a in audit_payload}
    assert {
        "organization.created",
        "invitation.created",
        "invitation.accepted",
        "membership.role_updated",
        "membership.deleted",
        "membership.created",
        "organization.suspended",
    }.issubset(actions)
    assert invite_token not in str(audit_payload)
    assert mem_token_raw not in str(audit_payload)
