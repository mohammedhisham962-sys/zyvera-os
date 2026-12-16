"""Tests for project management CRUD, filtering, isolation, RBAC, repository validation, and audit logs."""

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
    User,
)


@pytest.fixture
async def proj_ctx():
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
    pw = f"ProjPass!{uid}"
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
    pw = f"MemberPass!{uid}"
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


async def test_project_crud_search_filters_archive_and_audit(proj_ctx) -> None:
    """Test full project CRUD, search/tech/status filtering, archive/reactivate, and audit logs."""
    client: AsyncClient = proj_ctx["client"]
    org_data = await _register_org(proj_ctx, "alpha")
    org_id = uuid.UUID(org_data["organization"]["id"])
    admin_tok = org_data["access_token"]
    owner_id = org_data["user"]["id"]

    # 1. Create two projects
    p1_res = await client.post(
        f"/api/v1/organizations/{org_id}/projects",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "name": "Zyvera Portal",
            "project_key": "ZPORT",
            "description": "Primary web portal",
            "repository_provider": "github",
            "repository_url": "https://github.com/zyvera-digital/zyvera-portal",
            "default_branch": "main",
            "technology_stack": ["Next.js", "TypeScript", "FastAPI"],
            "project_manager_id": owner_id,
        },
    )
    assert p1_res.status_code == 201, p1_res.text
    p1 = p1_res.json()
    assert p1["project_key"] == "ZPORT"
    assert p1["repository_provider"] == "github"
    assert p1["default_branch"] == "main"
    assert p1["technology_stack"] == ["Next.js", "TypeScript", "FastAPI"]
    assert p1["project_manager_id"] == owner_id

    # Duplicate project_key -> 409
    dup_key = await client.post(
        f"/api/v1/organizations/{org_id}/projects",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"name": "Different Name", "project_key": "ZPORT"},
    )
    assert dup_key.status_code == 409

    p2_res = await client.post(
        f"/api/v1/organizations/{org_id}/projects",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "name": "Billing Worker",
            "project_key": "BILL",
            "description": "Async invoice engine",
            "repository_provider": "gitlab",
            "repository_url": "https://gitlab.com/zyvera-digital/billing-worker",
            "default_branch": "develop",
            "technology_stack": ["Python", "PostgreSQL"],
        },
    )
    assert p2_res.status_code == 201
    p2_id = p2_res.json()["id"]

    # 2. Search & technology & status filters via /api/v1/projects
    search_res = await client.get(
        "/api/v1/projects?search=ZPORT",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert search_res.status_code == 200
    assert [p["id"] for p in search_res.json()] == [p1["id"]]

    tech_res = await client.get(
        "/api/v1/projects?technology=fastapi",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert tech_res.status_code == 200
    assert [p["id"] for p in tech_res.json()] == [p1["id"]]

    # 3. Update project metadata
    patch_res = await client.patch(
        f"/api/v1/organizations/{org_id}/projects/{p1['id']}",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "description": "Updated engineering portal scope",
            "default_branch": "release/v1",
            "technology_stack": ["Next.js", "FastAPI", "PostgreSQL"],
        },
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["default_branch"] == "release/v1"
    assert "PostgreSQL" in patch_res.json()["technology_stack"]

    # 4. Archive and reactivate
    arch_res = await client.post(
        f"/api/v1/organizations/{org_id}/projects/{p2_id}/archive",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert arch_res.status_code == 200
    assert arch_res.json()["status"] == "archived"

    archived_only = await client.get(
        "/api/v1/projects?status=archived",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert [p["id"] for p in archived_only.json()] == [p2_id]

    react_res = await client.post(
        f"/api/v1/organizations/{org_id}/projects/{p2_id}/reactivate",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert react_res.status_code == 200
    assert react_res.json()["status"] == "active"

    # 5. Audit logs recorded
    audits = await client.get(
        f"/api/v1/organizations/{org_id}/audit-logs",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    actions = {entry["action"] for entry in audits.json()}
    assert {
        "project.created",
        "project.updated",
        "project.archived",
        "project.reactivated",
    }.issubset(actions)


async def test_repository_and_branch_input_validation(proj_ctx) -> None:
    """Reject unsafe schemes, embedded credentials, SSRF hosts, and invalid branches."""
    client: AsyncClient = proj_ctx["client"]
    org_data = await _register_org(proj_ctx, "repoval")
    org_id = org_data["organization"]["id"]
    tok = org_data["access_token"]

    unsafe_urls = [
        ("github", "http://github.com/org/repo"),
        ("github", "file:///etc/passwd"),
        ("github", "ssh://git@github.com/org/repo.git"),
        ("github", "https://ghp_secret123@github.com/org/repo"),
        ("github", "https://127.0.0.1/org/repo"),
        ("custom", "https://localhost:8080/org/repo"),
        ("custom", "https://169.254.169.254/latest/meta-data"),
        ("custom", "https://192.168.1.10/org/repo"),
        ("github", "https://evil.example.com/org/repo"),
    ]
    for provider, bad_url in unsafe_urls:
        res = await client.post(
            f"/api/v1/organizations/{org_id}/projects",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "name": f"Bad Repo {uuid.uuid4().hex[:6]}",
                "repository_provider": provider,
                "repository_url": bad_url,
            },
        )
        assert res.status_code == 422, f"Expected 422 for {provider}:{bad_url}, got {res.status_code}"

    bad_branch = await client.post(
        f"/api/v1/organizations/{org_id}/projects",
        headers={"Authorization": f"Bearer {tok}"},
        json={
            "name": "Bad Branch Project",
            "default_branch": "../etc/passwd",
        },
    )
    assert bad_branch.status_code == 422


async def test_project_member_assignment_rbac_and_isolation(proj_ctx) -> None:
    """Verify project member assignment, role guards, and strict cross-org isolation."""
    client: AsyncClient = proj_ctx["client"]
    org_a = await _register_org(proj_ctx, "porga")
    org_b = await _register_org(proj_ctx, "porgb")
    org_a_id = uuid.UUID(org_a["organization"]["id"])
    org_b_id = uuid.UUID(org_b["organization"]["id"])

    pm_id, pm_tok = await _add_user(proj_ctx, org_a_id, Role.PROJECT_MANAGER, "pm")
    dev_id, dev_tok = await _add_user(proj_ctx, org_a_id, Role.DEVELOPER, "dev")
    client_mem_id, client_mem_tok = await _add_user(proj_ctx, org_a_id, Role.CLIENT_MEMBER, "cm")

    # Org A CLIENT_ADMIN creates a project
    p_res = await client.post(
        f"/api/v1/organizations/{org_a_id}/projects",
        headers={"Authorization": f"Bearer {org_a['access_token']}"},
        json={"name": "Isolated Service", "project_key": "ISOL"},
    )
    assert p_res.status_code == 201
    proj_id = p_res.json()["id"]

    # CLIENT_MEMBER & DEVELOPER cannot create, update, archive, or assign members
    assert (
        await client.post(
            f"/api/v1/organizations/{org_a_id}/projects",
            headers={"Authorization": f"Bearer {client_mem_tok}"},
            json={"name": "Blocked Create"},
        )
    ).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_a_id}/projects/{proj_id}",
            headers={"Authorization": f"Bearer {dev_tok}"},
            json={"name": "Blocked Dev Rename"},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/organizations/{org_a_id}/projects/{proj_id}/archive",
            headers={"Authorization": f"Bearer {client_mem_tok}"},
        )
    ).status_code == 403

    # CLIENT_ADMIN cannot assign internal engineering role 'developer' (role escalation guard)
    esc_res = await client.post(
        f"/api/v1/organizations/{org_a_id}/projects/{proj_id}/members",
        headers={"Authorization": f"Bearer {org_a['access_token']}"},
        json={"user_id": str(dev_id), "project_role": "developer"},
    )
    assert esc_res.status_code == 403

    # CLIENT_ADMIN can assign 'client_stakeholder'
    stakeholder_res = await client.post(
        f"/api/v1/organizations/{org_a_id}/projects/{proj_id}/members",
        headers={"Authorization": f"Bearer {org_a['access_token']}"},
        json={"user_id": str(client_mem_id), "project_role": "client_stakeholder"},
    )
    assert stakeholder_res.status_code == 201

    # PROJECT_MANAGER assigns DEVELOPER and cannot assign a user from Org B!
    assign_dev = await client.post(
        f"/api/v1/organizations/{org_a_id}/projects/{proj_id}/members",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"user_id": str(dev_id), "project_role": "developer"},
    )
    assert assign_dev.status_code == 201
    dev_member_id = assign_dev.json()["id"]

    cross_user_assign = await client.post(
        f"/api/v1/organizations/{org_a_id}/projects/{proj_id}/members",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"user_id": org_b["user"]["id"], "project_role": "developer"},
    )
    assert cross_user_assign.status_code == 400

    # Cross-org isolation: Org B cannot read Org A's project via /api/v1/projects/{proj_id} or ?organization_id=
    assert (
        await client.get(
            f"/api/v1/projects/{proj_id}",
            headers={"Authorization": f"Bearer {org_b['access_token']}"},
        )
    ).status_code == 403
    assert (
        await client.get(
            f"/api/v1/projects?organization_id={org_a_id}",
            headers={"Authorization": f"Bearer {org_b['access_token']}"},
        )
    ).status_code == 403

    org_b_list = await client.get(
        "/api/v1/projects",
        headers={"Authorization": f"Bearer {org_b['access_token']}"},
    )
    assert org_b_list.status_code == 200
    assert proj_id not in {p["id"] for p in org_b_list.json()}

    # Remove developer member and verify project detail & audit log
    assert (
        await client.delete(
            f"/api/v1/organizations/{org_a_id}/projects/{proj_id}/members/{dev_member_id}",
            headers={"Authorization": f"Bearer {pm_tok}"},
        )
    ).status_code == 204

    detail = await client.get(
        f"/api/v1/projects/{proj_id}",
        headers={"Authorization": f"Bearer {pm_tok}"},
    )
    assert detail.status_code == 200
    assert len(detail.json()["members"]) == 1

    audits = await client.get(
        f"/api/v1/organizations/{org_a_id}/audit-logs",
        headers={"Authorization": f"Bearer {org_a['access_token']}"},
    )
    actions = {a["action"] for a in audits.json()}
    assert {"project.member_assigned", "project.member_removed"}.issubset(actions)
