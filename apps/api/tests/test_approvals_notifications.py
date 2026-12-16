"""Tests for version-pinned TicketApproval gates and preference-aware Notifications."""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.rbac import Role
from app.core.security import hash_password, token_revocation_store
from app.db.session import get_db, set_rls_bypass
from app.main import create_app
from app.models import (
    AuditLog,
    Membership,
    Notification,
    NotificationPreference,
    Organization,
    OrganizationInvitation,
    Project,
    ProjectMember,
    Ticket,
    TicketApproval,
    TicketTransition,
    User,
)


@pytest.fixture
async def app_ctx():
    """Isolated FastAPI test client and DB session factory with cleanup."""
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

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        yield {"client": client, "session_factory": session_factory, "org_ids": org_ids, "user_ids": user_ids}

    token_revocation_store.clear()
    app.dependency_overrides.clear()

    async with session_factory() as cleanup:
        await set_rls_bypass(cleanup, True)
        if org_ids:
            await cleanup.execute(delete(Notification).where(Notification.organization_id.in_(org_ids)))
            await cleanup.execute(delete(TicketApproval).where(TicketApproval.organization_id.in_(org_ids)))
            await cleanup.execute(delete(TicketTransition).where(TicketTransition.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Ticket).where(Ticket.organization_id.in_(org_ids)))
            await cleanup.execute(delete(ProjectMember).where(ProjectMember.organization_id.in_(org_ids)))
            await cleanup.execute(delete(OrganizationInvitation).where(OrganizationInvitation.organization_id.in_(org_ids)))
            await cleanup.execute(delete(AuditLog).where(AuditLog.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Project).where(Project.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Membership).where(Membership.organization_id.in_(org_ids)))
            await cleanup.execute(delete(Organization).where(Organization.id.in_(org_ids)))
        if user_ids:
            await cleanup.execute(delete(NotificationPreference).where(NotificationPreference.user_id.in_(user_ids)))
            await cleanup.execute(delete(Membership).where(Membership.user_id.in_(user_ids)))
            await cleanup.execute(delete(User).where(User.id.in_(user_ids)))
        await cleanup.commit()

    await engine.dispose()


async def _add_user(ctx: dict, org_id: uuid.UUID, role: Role, prefix: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4().hex[:8]
    pw = f"GatePass!{uid}"
    email = f"{prefix}.{uid}@example.com"
    async with ctx["session_factory"]() as session:
        await set_rls_bypass(session, True)
        user = User(
            email=email,
            full_name=f"{prefix} User",
            password_hash=hash_password(pw),
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()
        session.add(Membership(organization_id=org_id, user_id=user.id, role=role.value))
        await session.commit()
        ctx["user_ids"].append(user.id)
    login = await ctx["client"].post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200
    return user.id, login.json()["access_token"]


async def test_version_pinned_approvals_and_notifications(app_ctx) -> None:
    """Verify approval role gates, version pinning, notifications, and preferences."""
    client: AsyncClient = app_ctx["client"]
    uid = uuid.uuid4().hex[:8]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"owner.{uid}@example.com",
            "full_name": "Client Owner",
            "password": f"OwnerPass!{uid}",
            "organization_name": f"Gate Org {uid}",
            "organization_slug": f"gate-org-{uid}",
        },
    )
    assert reg.status_code == 201
    org_id = reg.json()["organization"]["id"]
    client_tok = reg.json()["access_token"]
    app_ctx["org_ids"].append(uuid.UUID(org_id))
    app_ctx["user_ids"].append(uuid.UUID(reg.json()["user"]["id"]))

    _, admin_tok = await _add_user(app_ctx, uuid.UUID(org_id), Role.ADMIN, "adm")
    _, pm_tok = await _add_user(app_ctx, uuid.UUID(org_id), Role.PROJECT_MANAGER, "pm")

    proj = await client.post(
        f"/api/v1/organizations/{org_id}/projects",
        headers={"Authorization": f"Bearer {client_tok}"},
        json={"name": "Release Gate App", "project_key": "GATE"},
    )
    assert proj.status_code == 201
    proj_id = proj.json()["id"]

    tkt = await client.post(
        f"/api/v1/organizations/{org_id}/tickets",
        headers={"Authorization": f"Bearer {client_tok}"},
        json={
            "project_id": proj_id,
            "title": "Deploy billing update",
            "description": "Needs client review and explicit admin deployment signoff.",
        },
    )
    assert tkt.status_code == 201
    tkt_id = tkt.json()["id"]

    # Create a CLIENT_REVIEW approval pinned to version 1
    cr = await client.post(
        f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/approvals",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"approval_type": "CLIENT_REVIEW", "summary": "Verify staging build"},
    )
    assert cr.status_code == 201, cr.text
    cr_id = cr.json()["id"]

    # Client owner should have received an in-app notification
    notifs = await client.get("/api/v1/notifications", headers={"Authorization": f"Bearer {client_tok}"})
    assert notifs.status_code == 200
    assert len(notifs.json()) >= 1
    nid = notifs.json()[0]["id"]
    assert (await client.post(f"/api/v1/notifications/{nid}/read", headers={"Authorization": f"Bearer {client_tok}"})).json()["is_read"] is True

    # Stale expected_deliverable_version must fail with 409
    stale = await client.post(
        f"/api/v1/organizations/{org_id}/approvals/{cr_id}/decide",
        headers={"Authorization": f"Bearer {client_tok}"},
        json={"decision": "approved", "expected_deliverable_version": 99},
    )
    assert stale.status_code == 409

    # Valid client approval
    approved_cr = await client.post(
        f"/api/v1/organizations/{org_id}/approvals/{cr_id}/decide",
        headers={"Authorization": f"Bearer {client_tok}"},
        json={"decision": "approved", "expected_deliverable_version": 1, "comment": "Looks great"},
    )
    assert approved_cr.status_code == 200
    assert approved_cr.json()["status"] == "approved"

    # Request DEPLOYMENT_APPROVAL: client and PM are forbidden; ADMIN succeeds
    dep = await client.post(
        f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/approvals",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"approval_type": "DEPLOYMENT_APPROVAL", "deliverable_ref": "sha256:abc123"},
    )
    assert dep.status_code == 201
    dep_id = dep.json()["id"]

    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/approvals/{dep_id}/decide",
            headers={"Authorization": f"Bearer {client_tok}"},
            json={"decision": "approved", "expected_deliverable_version": 1},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/approvals/{dep_id}/decide",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json={"decision": "approved", "expected_deliverable_version": 1},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/approvals/{dep_id}/decide",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"decision": "approved", "expected_deliverable_version": 1, "comment": "Authorized for deploy"},
        )
    ).status_code == 200

    # Directory listing shows both approvals
    dir_res = await client.get("/api/v1/approvals", headers={"Authorization": f"Bearer {client_tok}"})
    assert dir_res.status_code == 200
    assert len(dir_res.json()) == 2

    # Notification preferences update
    pref_res = await client.put(
        "/api/v1/notifications/preferences",
        headers={"Authorization": f"Bearer {client_tok}"},
        json={"in_app_enabled": True, "email_enabled": True, "muted_events": ["approval_decided"]},
    )
    assert pref_res.status_code == 200
    assert pref_res.json()["email_enabled"] is True
