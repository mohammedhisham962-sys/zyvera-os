"""Tests for ticket management CRUD, filtering, transitions, comments, attachments, and isolation."""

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
    Organization,
    OrganizationInvitation,
    Project,
    ProjectMember,
    Ticket,
    TicketAttachment,
    TicketComment,
    User,
)


@pytest.fixture
async def tkt_ctx():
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
            await cleanup.execute(
                delete(TicketAttachment).where(TicketAttachment.organization_id.in_(org_ids))
            )
            await cleanup.execute(
                delete(TicketComment).where(TicketComment.organization_id.in_(org_ids))
            )
            await cleanup.execute(delete(Ticket).where(Ticket.organization_id.in_(org_ids)))
            await cleanup.execute(
                delete(ProjectMember).where(ProjectMember.organization_id.in_(org_ids))
            )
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


async def _register_org(ctx: dict, prefix: str) -> dict:
    uid = uuid.uuid4().hex[:8]
    pw = f"TktPass!{uid}"
    res = await ctx["client"].post(
        "/api/v1/auth/register",
        json={
            "email": f"{prefix}.{uid}@example.com",
            "full_name": f"{prefix} Admin",
            "password": pw,
            "organization_name": f"{prefix} Org {uid}",
            "organization_slug": f"{prefix}-{uid}",
        },
    )
    assert res.status_code == 201
    data = res.json()
    ctx["org_ids"].append(uuid.UUID(data["organization"]["id"]))
    ctx["user_ids"].append(uuid.UUID(data["user"]["id"]))
    return data


async def _add_user(ctx: dict, org_id: uuid.UUID, role: Role, prefix: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4().hex[:8]
    pw = f"StaffPass!{uid}"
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


async def _create_project(client: AsyncClient, org_id: str, token: str, name: str, key: str) -> str:
    res = await client.post(
        f"/api/v1/organizations/{org_id}/projects",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": name, "project_key": key},
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


async def test_ticket_crud_search_filters_comments_attachments_and_audit(tkt_ctx) -> None:
    """Test ticket creation, search/filters, priority, updates, comments, attachments, and audit."""
    client: AsyncClient = tkt_ctx["client"]
    org = await _register_org(tkt_ctx, "tkt")
    org_id = org["organization"]["id"]
    admin_tok = org["access_token"]

    proj_a = await _create_project(client, org_id, admin_tok, "Core Web", "CORE")
    proj_b = await _create_project(client, org_id, admin_tok, "Mobile API", "MOB")

    # 1. Auto-generated ticket number & explicit ticket number
    t1_res = await client.post(
        f"/api/v1/organizations/{org_id}/tickets",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "project_id": proj_a,
            "title": "Implement webhook retry queue",
            "description": "Add exponential backoff for webhook delivery failures.",
            "ticket_type": "FEATURE",
            "priority": "HIGH",
        },
    )
    assert t1_res.status_code == 201, t1_res.text
    t1 = t1_res.json()
    assert t1["ticket_number"] == "CORE-1"
    assert t1["status"] == "SUBMITTED"

    t2_res = await client.post(
        f"/api/v1/organizations/{org_id}/tickets",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "project_id": proj_b,
            "ticket_number": "MOB-99",
            "title": "Fix iOS token refresh crash",
            "description": "App crashes on 401 refresh race condition.",
            "ticket_type": "BUG",
            "priority": "CRITICAL",
        },
    )
    assert t2_res.status_code == 201
    t2_id = t2_res.json()["id"]

    # 2. Search & filters via /api/v1/tickets
    assert len((await client.get("/api/v1/tickets?search=MOB-99", headers={"Authorization": f"Bearer {admin_tok}"})).json()) == 1
    assert [t["id"] for t in (await client.get(f"/api/v1/tickets?project_id={proj_a}", headers={"Authorization": f"Bearer {admin_tok}"})).json()] == [t1["id"]]
    assert [t["id"] for t in (await client.get("/api/v1/tickets?ticket_type=BUG&priority=CRITICAL", headers={"Authorization": f"Bearer {admin_tok}"})).json()] == [t2_id]
    assert len((await client.get("/api/v1/tickets?status=SUBMITTED", headers={"Authorization": f"Bearer {admin_tok}"})).json()) == 2

    # 3. Update ticket title & priority
    upd = await client.patch(
        f"/api/v1/organizations/{org_id}/tickets/{t1['id']}",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"title": "Implement dead-letter webhook queue", "ticket_type": "MAINTENANCE"},
    )
    assert upd.status_code == 200
    assert upd.json()["ticket_type"] == "MAINTENANCE"

    prio = await client.patch(
        f"/api/v1/organizations/{org_id}/tickets/{t1['id']}/priority",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"priority": "CRITICAL"},
    )
    assert prio.status_code == 200
    assert prio.json()["priority"] == "CRITICAL"

    # 4. Comments & Attachment Metadata
    c_res = await client.post(
        f"/api/v1/organizations/{org_id}/tickets/{t1['id']}/comments",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"body": "Confirmed reproduction steps in staging logs."},
    )
    assert c_res.status_code == 201

    att_res = await client.post(
        f"/api/v1/organizations/{org_id}/tickets/{t1['id']}/attachments",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "filename": "trace-log.txt",
            "content_type": "text/plain",
            "size_bytes": 4096,
            "storage_key": "tickets/core-1/trace-log.txt",
        },
    )
    assert att_res.status_code == 201

    detail = await client.get(
        f"/api/v1/tickets/{t1['id']}",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert detail.status_code == 200
    assert len(detail.json()["comments"]) == 1
    assert len(detail.json()["attachments"]) == 1

    # 5. Audit log verification
    audits = await client.get(
        f"/api/v1/organizations/{org_id}/audit-logs",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    actions = {a["action"] for a in audits.json()}
    assert {
        "ticket.created",
        "ticket.updated",
        "ticket.priority_updated",
        "ticket.comment_added",
        "ticket.attachment_added",
    }.issubset(actions)


async def test_ticket_status_transitions_assignment_and_invalid_inputs(tkt_ctx) -> None:
    """Verify state machine transitions, assignment RBAC, and input sanitization."""
    client: AsyncClient = tkt_ctx["client"]
    org = await _register_org(tkt_ctx, "wf")
    org_id = uuid.UUID(org["organization"]["id"])
    cadmin_tok = org["access_token"]

    pm_id, pm_tok = await _add_user(tkt_ctx, org_id, Role.PROJECT_MANAGER, "pm")
    dev_id, dev_tok = await _add_user(tkt_ctx, org_id, Role.DEVELOPER, "dev")
    member_id, member_tok = await _add_user(tkt_ctx, org_id, Role.CLIENT_MEMBER, "mem")

    proj_id = await _create_project(client, str(org_id), cadmin_tok, "Workflow App", "WF")

    tkt = (
        await client.post(
            f"/api/v1/organizations/{org_id}/tickets",
            headers={"Authorization": f"Bearer {member_tok}"},
            json={
                "project_id": proj_id,
                "title": "Support dark mode contrast tokens",
                "description": "Ensure WCAG AA contrast on modal dialogs.",
            },
        )
    ).json()
    tkt_id = tkt["id"]

    # Invalid transition: SUBMITTED -> COMPLETED must fail (400) even for PROJECT_MANAGER
    bad_jump = await client.patch(
        f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/status",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"status": "COMPLETED"},
    )
    assert bad_jump.status_code == 400

    # Valid workflow: SUBMITTED -> TRIAGE -> PLANNED -> APPROVED_FOR_DEVELOPMENT -> IN_PROGRESS
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/status",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json={"status": "TRIAGE"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/status",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json={"status": "PLANNED"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/status",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json={"status": "APPROVED_FOR_DEVELOPMENT"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/status",
            headers={"Authorization": f"Bearer {dev_tok}"},
            json={"status": "IN_PROGRESS"},
        )
    ).status_code == 200

    # Assignment security: CLIENT_ADMIN CANNOT assign internal agency roles (DEVELOPER / PM)
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/assign",
            headers={"Authorization": f"Bearer {cadmin_tok}"},
            json={"assignee_id": str(dev_id)},
        )
    ).status_code == 403

    # CLIENT_ADMIN CAN assign CLIENT_MEMBER; PROJECT_MANAGER CAN assign DEVELOPER
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/assign",
            headers={"Authorization": f"Bearer {cadmin_tok}"},
            json={"assignee_id": str(member_id)},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/assign",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json={"assignee_id": str(dev_id)},
        )
    ).status_code == 200

    # CLIENT_MEMBER cannot change priority or assign tickets
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/priority",
            headers={"Authorization": f"Bearer {member_tok}"},
            json={"priority": "CRITICAL"},
        )
    ).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/assign",
            headers={"Authorization": f"Bearer {member_tok}"},
            json={"assignee_id": str(member_id)},
        )
    ).status_code == 403

    # Input validation & XSS / path traversal rejection
    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/comments",
            headers={"Authorization": f"Bearer {member_tok}"},
            json={"body": "<script>alert(1)</script>"},
        )
    ).status_code == 422

    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/attachments",
            headers={"Authorization": f"Bearer {member_tok}"},
            json={
                "filename": "../../etc/passwd",
                "content_type": "text/plain",
                "size_bytes": 100,
            },
        )
    ).status_code == 422

    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/tickets/{tkt_id}/attachments",
            headers={"Authorization": f"Bearer {member_tok}"},
            json={
                "filename": "payload.exe",
                "content_type": "application/x-msdownload",
                "size_bytes": 100,
            },
        )
    ).status_code == 422


async def test_ticket_organization_and_project_isolation(tkt_ctx) -> None:
    """Enforce strict organization and project boundaries across tickets."""
    client: AsyncClient = tkt_ctx["client"]
    org_a = await _register_org(tkt_ctx, "torga")
    org_b = await _register_org(tkt_ctx, "torgb")
    org_a_id = org_a["organization"]["id"]
    org_b_id = org_b["organization"]["id"]
    tok_a = org_a["access_token"]
    tok_b = org_b["access_token"]

    proj_a = await _create_project(client, org_a_id, tok_a, "Org A App", "ORGA")
    proj_archived = await _create_project(client, org_a_id, tok_a, "Old App", "OLD")
    assert (
        await client.post(
            f"/api/v1/organizations/{org_a_id}/projects/{proj_archived}/archive",
            headers={"Authorization": f"Bearer {tok_a}"},
        )
    ).status_code == 200

    # Archived project rejects new tickets (400)
    assert (
        await client.post(
            f"/api/v1/organizations/{org_a_id}/tickets",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={
                "project_id": proj_archived,
                "title": "Blocked on archived project",
                "description": "Should not allow creation on archived project.",
            },
        )
    ).status_code == 400

    tkt_a = (
        await client.post(
            f"/api/v1/organizations/{org_a_id}/tickets",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={
                "project_id": proj_a,
                "title": "Confidential Org A Ticket",
                "description": "Must remain isolated to Org A.",
            },
        )
    ).json()
    tkt_a_id = tkt_a["id"]

    # Org B cannot read, list, comment, assign, or update Org A's ticket or filter by Org A's project
    assert (await client.get(f"/api/v1/tickets/{tkt_a_id}", headers={"Authorization": f"Bearer {tok_b}"})).status_code == 403
    assert (await client.get(f"/api/v1/tickets?project_id={proj_a}", headers={"Authorization": f"Bearer {tok_b}"})).status_code == 403
    assert (await client.get(f"/api/v1/tickets?organization_id={org_a_id}", headers={"Authorization": f"Bearer {tok_b}"})).status_code == 403
    assert (
        await client.post(
            f"/api/v1/organizations/{org_b_id}/tickets",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={
                "project_id": proj_a,
                "title": "Cross-org project attach",
                "description": "Must be rejected cleanly.",
            },
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/organizations/{org_a_id}/tickets/{tkt_a_id}/comments",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"body": "Cross-org comment probe"},
        )
    ).status_code == 403
