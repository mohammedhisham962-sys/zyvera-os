"""Tests for the centralized ticket workflow engine and Step 12 security rules."""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.rbac import CLIENT_ROLES, Permission, Role
from app.core.security import hash_password, token_revocation_store
from app.core.ticket_workflow import (
    ACTIVE_STATUSES,
    BLOCKED_TRANSITION_ROLES,
    CLIENT_CANCELLABLE_STATUSES,
    DEPLOYMENT_AUTHORIZED_ROLES,
    DEPLOYMENT_GATE_TRANSITIONS,
    STATIC_TRANSITIONS,
    TICKET_STATUSES,
    TRANSITION_ROLE_ALLOWLIST,
    WorkflowRules,
)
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
    TicketTransition,
    User,
)
from app.services.ticket_workflow import allowed_transitions_for, role_can_transition


@pytest.fixture
async def wf_ctx():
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
                delete(TicketTransition).where(
                    TicketTransition.organization_id.in_(org_ids)
                )
            )
            await cleanup.execute(
                delete(TicketAttachment).where(
                    TicketAttachment.organization_id.in_(org_ids)
                )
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
    pw = f"WfPass!{uid}"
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
    assert res.status_code == 201, res.text
    data = res.json()
    ctx["org_ids"].append(uuid.UUID(data["organization"]["id"]))
    ctx["user_ids"].append(uuid.UUID(data["user"]["id"]))
    return data


async def _add_user(ctx: dict, org_id: uuid.UUID, role: Role, prefix: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4().hex[:8]
    pw = f"WfStaff!{uid}"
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


async def _create_project(client: AsyncClient, org_id: str, token: str, key: str) -> str:
    res = await client.post(
        f"/api/v1/organizations/{org_id}/projects",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": f"Workflow {key}", "project_key": key},
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


async def _create_ticket(
    client: AsyncClient, org_id: str, project_id: str, token: str, title: str
) -> dict:
    res = await client.post(
        f"/api/v1/organizations/{org_id}/tickets",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "project_id": project_id,
            "title": title,
            "description": "Workflow coverage ticket with enough description length.",
            "ticket_type": "FEATURE",
            "priority": "MEDIUM",
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


async def _transition(
    client: AsyncClient,
    org_id: str,
    ticket_id: str,
    token: str,
    target: str,
    **extra: object,
):
    return await client.patch(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/status",
        headers={"Authorization": f"Bearer {token}"},
        json={"status": target, **extra},
    )


async def _assert_transition(
    client: AsyncClient,
    org_id: str,
    ticket_id: str,
    token: str,
    target: str,
    *,
    expected: int = 200,
    **extra: object,
) -> dict:
    res = await _transition(
        client, org_id, ticket_id, token, target, **extra
    )
    assert res.status_code == expected, res.text
    return res.json() if res.content else {}


async def _to_triage(client, org_id, ticket_id, pm_tok) -> None:
    await _assert_transition(client, org_id, ticket_id, pm_tok, "TRIAGE")


async def _to_planned(client, org_id, ticket_id, pm_tok) -> None:
    await _to_triage(client, org_id, ticket_id, pm_tok)
    await _assert_transition(client, org_id, ticket_id, pm_tok, "PLANNED")


async def _to_approved_for_dev(client, org_id, ticket_id, pm_tok) -> None:
    await _to_planned(client, org_id, ticket_id, pm_tok)
    await _assert_transition(
        client, org_id, ticket_id, pm_tok, "APPROVED_FOR_DEVELOPMENT"
    )


async def _to_in_progress(client, org_id, ticket_id, pm_tok, dev_tok) -> None:
    await _to_approved_for_dev(client, org_id, ticket_id, pm_tok)
    await _assert_transition(client, org_id, ticket_id, dev_tok, "IN_PROGRESS")


async def _to_code_review(client, org_id, ticket_id, pm_tok, dev_tok) -> None:
    await _to_in_progress(client, org_id, ticket_id, pm_tok, dev_tok)
    await _assert_transition(client, org_id, ticket_id, dev_tok, "CODE_REVIEW")


async def _to_testing(client, org_id, ticket_id, pm_tok, dev_tok, qa_tok) -> None:
    await _to_code_review(client, org_id, ticket_id, pm_tok, dev_tok)
    await _assert_transition(client, org_id, ticket_id, qa_tok, "TESTING")


async def _to_security_review(
    client, org_id, ticket_id, pm_tok, dev_tok, qa_tok
) -> None:
    await _to_testing(client, org_id, ticket_id, pm_tok, dev_tok, qa_tok)
    await _assert_transition(
        client, org_id, ticket_id, qa_tok, "SECURITY_REVIEW"
    )


async def _to_client_review(
    client, org_id, ticket_id, pm_tok, dev_tok, qa_tok, sec_tok: str | None = None
) -> None:
    await _to_security_review(client, org_id, ticket_id, pm_tok, dev_tok, qa_tok)
    await _assert_transition(
        client, org_id, ticket_id, sec_tok or pm_tok, "CLIENT_REVIEW"
    )


async def _to_ready_to_deploy(
    client, org_id, ticket_id, pm_tok, dev_tok, qa_tok, client_tok
) -> None:
    await _to_client_review(client, org_id, ticket_id, pm_tok, dev_tok, qa_tok)
    await _assert_transition(
        client, org_id, ticket_id, client_tok, "READY_TO_DEPLOY"
    )


async def test_full_workflow_activity_and_audit(wf_ctx) -> None:
    """Walk the complete canonical workflow and verify history and audit records."""
    client: AsyncClient = wf_ctx["client"]
    org = await _register_org(wf_ctx, "wffull")
    org_id = org["organization"]["id"]
    cadmin_tok = org["access_token"]
    org_uuid = uuid.UUID(org_id)

    _, admin_tok = await _add_user(wf_ctx, org_uuid, Role.ADMIN, "adm")
    _, pm_tok = await _add_user(wf_ctx, org_uuid, Role.PROJECT_MANAGER, "pm")
    dev_id, dev_tok = await _add_user(wf_ctx, org_uuid, Role.DEVELOPER, "dev")
    _, qa_tok = await _add_user(wf_ctx, org_uuid, Role.QA_ENGINEER, "qa")
    _, sec_tok = await _add_user(wf_ctx, org_uuid, Role.SECURITY_ENGINEER, "sec")
    _, member_tok = await _add_user(wf_ctx, org_uuid, Role.CLIENT_MEMBER, "mem")

    project_id = await _create_project(client, org_id, cadmin_tok, "FULL")
    ticket = await _create_ticket(
        client, org_id, project_id, member_tok, "Full workflow coverage"
    )
    ticket_id = ticket["id"]
    assert ticket["status"] == "SUBMITTED"
    assert ticket["version"] == 1

    await _assert_transition(client, org_id, ticket_id, pm_tok, "TRIAGE")
    await _assert_transition(client, org_id, ticket_id, pm_tok, "PLANNED")
    await _assert_transition(
        client, org_id, ticket_id, cadmin_tok, "APPROVED_FOR_DEVELOPMENT"
    )
    await _assert_transition(client, org_id, ticket_id, dev_tok, "IN_PROGRESS")
    await _assert_transition(client, org_id, ticket_id, dev_tok, "CODE_REVIEW")
    await _assert_transition(client, org_id, ticket_id, qa_tok, "TESTING")
    await _assert_transition(client, org_id, ticket_id, qa_tok, "SECURITY_REVIEW")
    await _assert_transition(client, org_id, ticket_id, sec_tok, "CLIENT_REVIEW")
    await _assert_transition(
        client, org_id, ticket_id, member_tok, "AWAITING_DEPLOYMENT_APPROVAL"
    )
    await _assert_transition(client, org_id, ticket_id, admin_tok, "READY_TO_DEPLOY")
    await _assert_transition(client, org_id, ticket_id, admin_tok, "DEPLOYED")
    final = await _assert_transition(
        client, org_id, ticket_id, pm_tok, "COMPLETED"
    )
    assert final["status"] == "COMPLETED"
    assert final["version"] == 13
    assert final["allowed_transitions"] == []

    # Full activity timeline for agency staff.
    staff_activity = await client.get(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/activity",
        headers={"Authorization": f"Bearer {pm_tok}"},
    )
    assert staff_activity.status_code == 200
    staff_events = staff_activity.json()
    transitions = [e for e in staff_events if e["kind"] == "status_transition"]
    assert len(transitions) == 12
    assert [(e["from_status"], e["to_status"]) for e in transitions] == [
        ("SUBMITTED", "TRIAGE"),
        ("TRIAGE", "PLANNED"),
        ("PLANNED", "APPROVED_FOR_DEVELOPMENT"),
        ("APPROVED_FOR_DEVELOPMENT", "IN_PROGRESS"),
        ("IN_PROGRESS", "CODE_REVIEW"),
        ("CODE_REVIEW", "TESTING"),
        ("TESTING", "SECURITY_REVIEW"),
        ("SECURITY_REVIEW", "CLIENT_REVIEW"),
        ("CLIENT_REVIEW", "AWAITING_DEPLOYMENT_APPROVAL"),
        ("AWAITING_DEPLOYMENT_APPROVAL", "READY_TO_DEPLOY"),
        ("READY_TO_DEPLOY", "DEPLOYED"),
        ("DEPLOYED", "COMPLETED"),
    ]
    assert all(e["actor_name"] for e in transitions)

    # Client view hides internal staff identity but keeps visible transitions.
    client_activity = await client.get(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/activity",
        headers={"Authorization": f"Bearer {member_tok}"},
    )
    assert client_activity.status_code == 200
    client_events = client_activity.json()
    client_transitions = [
        e for e in client_events if e["kind"] == "status_transition"
    ]
    assert len(client_transitions) == 12
    internal_actors = [
        e
        for e in client_transitions
        if e["to_status"] not in {"APPROVED_FOR_DEVELOPMENT", "AWAITING_DEPLOYMENT_APPROVAL"}
    ]
    assert all(e["actor_name"] == "Zyvera Team" for e in internal_actors)
    assert all(e["actor_email"] is None for e in internal_actors)
    assert all(e["actor_id"] is None for e in internal_actors)

    # Audit trail includes every transition.
    audits = await client.get(
        f"/api/v1/organizations/{org_id}/audit-logs",
        headers={"Authorization": f"Bearer {cadmin_tok}"},
    )
    assert audits.status_code == 200
    transition_audits = [
        a for a in audits.json() if a["action"] == "ticket.status_transitioned"
    ]
    assert len(transition_audits) == 12
    assert all(
        a["metadata"].get("previous_status") and a["metadata"].get("new_status")
        for a in transition_audits
    )

    # Immutable transition rows are persisted with actors.
    async with wf_ctx["session_factory"]() as session:
        await set_rls_bypass(session, True)
        rows = (
            (
                await session.execute(
                    select(TicketTransition)
                    .where(TicketTransition.ticket_id == uuid.UUID(ticket_id))
                    .order_by(TicketTransition.created_at)
                )
            )
            .scalars()
            .all()
        )
    assert len(rows) == 12
    assert rows[3].actor_user_id == dev_id
    assert rows[-1].to_status == "COMPLETED"


async def test_forbidden_transitions_and_role_limits(wf_ctx) -> None:
    """Verify the workflow graph and role matrix reject unauthorized changes."""
    client: AsyncClient = wf_ctx["client"]
    org = await _register_org(wf_ctx, "wfrules")
    org_id = org["organization"]["id"]
    cadmin_tok = org["access_token"]
    org_uuid = uuid.UUID(org_id)

    _, admin_tok = await _add_user(wf_ctx, org_uuid, Role.ADMIN, "adm")
    _, pm_tok = await _add_user(wf_ctx, org_uuid, Role.PROJECT_MANAGER, "pm")
    _, dev_tok = await _add_user(wf_ctx, org_uuid, Role.DEVELOPER, "dev")
    _, qa_tok = await _add_user(wf_ctx, org_uuid, Role.QA_ENGINEER, "qa")
    _, sec_tok = await _add_user(wf_ctx, org_uuid, Role.SECURITY_ENGINEER, "sec")
    _, member_tok = await _add_user(wf_ctx, org_uuid, Role.CLIENT_MEMBER, "mem")

    project_id = await _create_project(client, org_id, cadmin_tok, "RULES")
    ticket_id = (
        await _create_ticket(client, org_id, project_id, member_tok, "Role matrix")
    )["id"]

    # Only managers may triage.
    await _assert_transition(
        client, org_id, ticket_id, dev_tok, "TRIAGE", expected=403
    )
    await _assert_transition(
        client, org_id, ticket_id, qa_tok, "TRIAGE", expected=403
    )
    await _assert_transition(
        client, org_id, ticket_id, member_tok, "TRIAGE", expected=403
    )
    await _assert_transition(
        client, org_id, ticket_id, cadmin_tok, "TRIAGE", expected=403
    )
    # Arbitrary jumps are rejected even for managers.
    await _assert_transition(
        client, org_id, ticket_id, pm_tok, "COMPLETED", expected=400
    )
    await _assert_transition(client, org_id, ticket_id, pm_tok, "TRIAGE")

    # Triage can only split to clarification, planning, or rejection.
    await _assert_transition(
        client, org_id, ticket_id, pm_tok, "IN_PROGRESS", expected=400
    )
    await _assert_transition(
        client, org_id, ticket_id, pm_tok, "CLIENT_REVIEW", expected=400
    )
    await _assert_transition(client, org_id, ticket_id, pm_tok, "PLANNED")
    await _assert_transition(
        client, org_id, ticket_id, member_tok, "APPROVED_FOR_DEVELOPMENT", expected=403
    )
    await _assert_transition(
        client, org_id, ticket_id, cadmin_tok, "APPROVED_FOR_DEVELOPMENT"
    )

    # Clients and QA cannot start engineering work.
    await _assert_transition(
        client, org_id, ticket_id, member_tok, "IN_PROGRESS", expected=403
    )
    await _assert_transition(
        client, org_id, ticket_id, qa_tok, "IN_PROGRESS", expected=403
    )
    await _assert_transition(client, org_id, ticket_id, dev_tok, "IN_PROGRESS")
    await _assert_transition(
        client, org_id, ticket_id, dev_tok, "TESTING", expected=400
    )
    await _assert_transition(client, org_id, ticket_id, dev_tok, "CODE_REVIEW")

    # Developers cannot approve their own code; QA/security can.
    await _assert_transition(
        client, org_id, ticket_id, dev_tok, "TESTING", expected=403
    )
    await _assert_transition(client, org_id, ticket_id, sec_tok, "TESTING")
    await _assert_transition(
        client, org_id, ticket_id, dev_tok, "IN_PROGRESS", expected=403
    )
    await _assert_transition(client, org_id, ticket_id, qa_tok, "IN_PROGRESS")
    await _assert_transition(
        client, org_id, ticket_id, qa_tok, "CODE_REVIEW", expected=403
    )
    await _assert_transition(client, org_id, ticket_id, dev_tok, "CODE_REVIEW")
    await _assert_transition(client, org_id, ticket_id, qa_tok, "TESTING")
    await _assert_transition(client, org_id, ticket_id, qa_tok, "SECURITY_REVIEW")
    await _assert_transition(
        client, org_id, ticket_id, qa_tok, "CLIENT_REVIEW", expected=403
    )
    await _assert_transition(client, org_id, ticket_id, sec_tok, "CLIENT_REVIEW")

    # Client review approves to AWAITING_DEPLOYMENT_APPROVAL, never directly READY_TO_DEPLOY.
    await _assert_transition(
        client, org_id, ticket_id, dev_tok, "AWAITING_DEPLOYMENT_APPROVAL", expected=403
    )
    await _assert_transition(
        client, org_id, ticket_id, member_tok, "READY_TO_DEPLOY", expected=400
    )
    await _assert_transition(
        client, org_id, ticket_id, member_tok, "AWAITING_DEPLOYMENT_APPROVAL"
    )
    # Deployment authorization is restricted to ADMIN/SUPER_ADMIN (PM and client blocked).
    await _assert_transition(
        client, org_id, ticket_id, pm_tok, "READY_TO_DEPLOY", expected=403
    )
    await _assert_transition(
        client, org_id, ticket_id, cadmin_tok, "READY_TO_DEPLOY", expected=403
    )
    await _assert_transition(client, org_id, ticket_id, admin_tok, "READY_TO_DEPLOY")
    await _assert_transition(
        client, org_id, ticket_id, pm_tok, "DEPLOYED", expected=403
    )
    await _assert_transition(client, org_id, ticket_id, admin_tok, "DEPLOYED")
    await _assert_transition(client, org_id, ticket_id, pm_tok, "COMPLETED")


async def test_client_member_ownership_and_cancellation(wf_ctx) -> None:
    """CLIENT_MEMBER actions are limited to their own tickets; admins cover the org."""
    client: AsyncClient = wf_ctx["client"]
    org = await _register_org(wf_ctx, "wfown")
    org_id = org["organization"]["id"]
    cadmin_tok = org["access_token"]
    org_uuid = uuid.UUID(org_id)

    _, pm_tok = await _add_user(wf_ctx, org_uuid, Role.PROJECT_MANAGER, "pm")
    _, dev_tok = await _add_user(wf_ctx, org_uuid, Role.DEVELOPER, "dev")
    _, qa_tok = await _add_user(wf_ctx, org_uuid, Role.QA_ENGINEER, "qa")
    _, member_a_tok = await _add_user(wf_ctx, org_uuid, Role.CLIENT_MEMBER, "mema")
    _, member_b_tok = await _add_user(wf_ctx, org_uuid, Role.CLIENT_MEMBER, "memb")

    project_id = await _create_project(client, org_id, cadmin_tok, "OWN")
    ticket_a = await _create_ticket(
        client, org_id, project_id, member_a_tok, "Owned by member A"
    )
    ticket_b = await _create_ticket(
        client, org_id, project_id, member_b_tok, "Owned by member B"
    )

    await _to_client_review(
        client, org_id, ticket_a["id"], pm_tok, dev_tok, qa_tok
    )
    # Member B cannot decide on member A's ticket.
    await _assert_transition(
        client, org_id, ticket_a["id"], member_b_tok, "AWAITING_DEPLOYMENT_APPROVAL", expected=403
    )
    await _assert_transition(
        client, org_id, ticket_a["id"], member_a_tok, "AWAITING_DEPLOYMENT_APPROVAL"
    )

    # CLIENT_ADMIN can act on any ticket in the organization.
    await _to_client_review(
        client, org_id, ticket_b["id"], pm_tok, dev_tok, qa_tok
    )
    await _assert_transition(
        client, org_id, ticket_b["id"], cadmin_tok, "AWAITING_DEPLOYMENT_APPROVAL"
    )

    # Client cancellation is limited to pre-engineering statuses and ownership.
    ticket_c = await _create_ticket(
        client, org_id, project_id, member_b_tok, "Cancel me"
    )
    await _assert_transition(
        client, org_id, ticket_c["id"], member_a_tok, "CANCELLED", expected=403
    )
    await _assert_transition(
        client, org_id, ticket_c["id"], member_b_tok, "CANCELLED",
        reason="No longer needed",
    )


async def test_blocked_and_unblocked_workflow(wf_ctx) -> None:
    """Blocking records a reason and unblocking restores the previous status."""
    client: AsyncClient = wf_ctx["client"]
    org = await _register_org(wf_ctx, "wfblock")
    org_id = org["organization"]["id"]
    cadmin_tok = org["access_token"]
    org_uuid = uuid.UUID(org_id)

    _, pm_tok = await _add_user(wf_ctx, org_uuid, Role.PROJECT_MANAGER, "pm")
    _, dev_tok = await _add_user(wf_ctx, org_uuid, Role.DEVELOPER, "dev")
    _, qa_tok = await _add_user(wf_ctx, org_uuid, Role.QA_ENGINEER, "qa")
    _, member_tok = await _add_user(wf_ctx, org_uuid, Role.CLIENT_MEMBER, "mem")

    project_id = await _create_project(client, org_id, cadmin_tok, "BLK")
    ticket_id = (
        await _create_ticket(client, org_id, project_id, member_tok, "Blocked work")
    )["id"]
    await _to_in_progress(client, org_id, ticket_id, pm_tok, dev_tok)

    # Blocking requires a reason and an internal engineering role.
    await _assert_transition(
        client, org_id, ticket_id, dev_tok, "BLOCKED", expected=400
    )
    await _assert_transition(
        client, org_id, ticket_id, member_tok, "BLOCKED",
        expected=403,
        reason="Client cannot block",
    )
    blocked = await _assert_transition(
        client,
        org_id,
        ticket_id,
        dev_tok,
        "BLOCKED",
        reason="Waiting on vendor API credentials",
    )
    assert blocked["status"] == "BLOCKED"
    assert blocked["blocked_from_status"] == "IN_PROGRESS"
    assert blocked["blocked_reason"] == "Waiting on vendor API credentials"
    assert blocked["allowed_transitions"] == ["IN_PROGRESS"]

    # Only the recorded previous status may be restored.
    await _assert_transition(
        client, org_id, ticket_id, dev_tok, "CODE_REVIEW", expected=400
    )
    await _assert_transition(
        client, org_id, ticket_id, dev_tok, "IN_PROGRESS",
        expected=400,
    )
    unblocked = await _assert_transition(
        client,
        org_id,
        ticket_id,
        qa_tok,
        "IN_PROGRESS",
        reason="Vendor credentials delivered",
    )
    assert unblocked["status"] == "IN_PROGRESS"
    assert unblocked["blocked_from_status"] is None
    assert unblocked["blocked_reason"] is None

    activity = await client.get(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/activity",
        headers={"Authorization": f"Bearer {pm_tok}"},
    )
    assert activity.status_code == 200
    block_events = [
        event
        for event in activity.json()
        if event["kind"] == "status_transition"
        and "BLOCKED" in {event["from_status"], event["to_status"]}
    ]
    assert len(block_events) == 2
    assert block_events[0]["reason"] == "Waiting on vendor API credentials"
    assert block_events[1]["reason"] == "Vendor credentials delivered"

    audits = await client.get(
        f"/api/v1/organizations/{org_id}/audit-logs",
        headers={"Authorization": f"Bearer {cadmin_tok}"},
    )
    assert audits.status_code == 200
    actions = {entry["action"] for entry in audits.json()}
    assert {"ticket.blocked", "ticket.unblocked"}.issubset(actions)


async def test_internal_notes_privacy(wf_ctx) -> None:
    """Internal notes are agency-only and never leak to client responses."""
    client: AsyncClient = wf_ctx["client"]
    org = await _register_org(wf_ctx, "wfnotes")
    org_id = org["organization"]["id"]
    cadmin_tok = org["access_token"]
    org_uuid = uuid.UUID(org_id)

    pm_id, pm_tok = await _add_user(wf_ctx, org_uuid, Role.PROJECT_MANAGER, "pm")
    _, member_tok = await _add_user(wf_ctx, org_uuid, Role.CLIENT_MEMBER, "mem")

    project_id = await _create_project(client, org_id, cadmin_tok, "NOTE")
    ticket_id = (
        await _create_ticket(client, org_id, project_id, member_tok, "Private notes")
    )["id"]

    assigned = await client.patch(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/assign",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"assignee_id": str(pm_id)},
    )
    assert assigned.status_code == 200, assigned.text

    note = await client.post(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/notes",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"body": "Internal context: escalate to platform lead."},
    )
    assert note.status_code == 201
    assert note.json()["visibility"] == "internal"
    assert note.json()["comment_type"] == "INTERNAL_NOTE"

    public = await client.post(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/comments",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"body": "We are investigating this issue."},
    )
    assert public.status_code == 201

    # Client cannot read or create internal notes.
    assert (
        await client.get(
            f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/notes",
            headers={"Authorization": f"Bearer {member_tok}"},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/notes",
            headers={"Authorization": f"Bearer {member_tok}"},
            json={"body": "Trying to write an internal note."},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/comments",
            headers={"Authorization": f"Bearer {member_tok}"},
            json={"body": "Sneaky internal", "visibility": "internal"},
        )
    ).status_code == 403

    client_detail = await client.get(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {member_tok}"},
    )
    assert client_detail.status_code == 200
    comments = client_detail.json()["comments"]
    assert len(comments) == 1
    assert comments[0]["visibility"] == "public"
    assert comments[0]["body"] == "We are investigating this issue."
    assert comments[0]["author_name"] == "Zyvera Team"
    assert comments[0]["author_email"] is None
    assert comments[0]["author_id"] is None
    assert client_detail.json()["assignee_name"] == "Zyvera Team"
    assert client_detail.json()["assignee_email"] is None
    assert client_detail.json()["assignee_id"] is None

    staff_detail = await client.get(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {pm_tok}"},
    )
    assert staff_detail.status_code == 200
    assert len(staff_detail.json()["comments"]) == 2

    staff_notes = await client.get(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/notes",
        headers={"Authorization": f"Bearer {pm_tok}"},
    )
    assert staff_notes.status_code == 200
    assert [n["body"] for n in staff_notes.json()] == [
        "Internal context: escalate to platform lead."
    ]

    client_activity = await client.get(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/activity",
        headers={"Authorization": f"Bearer {member_tok}"},
    )
    assert client_activity.status_code == 200
    client_kinds = {event["kind"] for event in client_activity.json()}
    assert "internal_note" not in client_kinds
    assert all(
        "Internal context" not in (event.get("body") or "")
        for event in client_activity.json()
    )

    staff_activity = await client.get(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/activity",
        headers={"Authorization": f"Bearer {pm_tok}"},
    )
    assert staff_activity.status_code == 200
    staff_kinds = {event["kind"] for event in staff_activity.json()}
    assert "internal_note" in staff_kinds

    audits = await client.get(
        f"/api/v1/organizations/{org_id}/audit-logs",
        headers={"Authorization": f"Bearer {cadmin_tok}"},
    )
    assert audits.status_code == 200
    assert "ticket.internal_note_added" in {
        entry["action"] for entry in audits.json()
    }


async def test_clarification_workflow(wf_ctx) -> None:
    """Agency clarification requests and client responses move the ticket correctly."""
    client: AsyncClient = wf_ctx["client"]
    org = await _register_org(wf_ctx, "wfclar")
    org_id = org["organization"]["id"]
    cadmin_tok = org["access_token"]
    org_uuid = uuid.UUID(org_id)

    _, pm_tok = await _add_user(wf_ctx, org_uuid, Role.PROJECT_MANAGER, "pm")
    _, member_a_tok = await _add_user(wf_ctx, org_uuid, Role.CLIENT_MEMBER, "mema")
    _, member_b_tok = await _add_user(wf_ctx, org_uuid, Role.CLIENT_MEMBER, "memb")

    project_id = await _create_project(client, org_id, cadmin_tok, "CLAR")
    ticket_id = (
        await _create_ticket(
            client, org_id, project_id, member_a_tok, "Needs clarification"
        )
    )["id"]
    await _to_triage(client, org_id, ticket_id, pm_tok)

    # Clients cannot request clarification; only TRIAGE allows it.
    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/clarifications",
            headers={"Authorization": f"Bearer {member_a_tok}"},
            json={"question": "Can a client ask this?"},
        )
    ).status_code == 403

    requested = await client.post(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/clarifications",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={"question": "Which SSO providers must be supported?"},
    )
    assert requested.status_code == 201, requested.text
    requested_body = requested.json()
    assert requested_body["status"] == "AWAITING_CLARIFICATION"
    assert requested_body["version"] == 3
    clarification = requested_body["comments"][-1]
    assert clarification["comment_type"] == "CLARIFICATION_REQUEST"
    assert clarification["visibility"] == "public"
    assert clarification["body"] == "Which SSO providers must be supported?"

    # Second request while already awaiting clarification is rejected.
    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/clarifications",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json={"question": "Duplicate question?"},
        )
    ).status_code == 400

    # Only the owning client member may respond.
    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/clarifications/respond",
            headers={"Authorization": f"Bearer {member_b_tok}"},
            json={"response": "Not my ticket."},
        )
    ).status_code == 403

    responded = await client.post(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/clarifications/respond",
        headers={"Authorization": f"Bearer {member_a_tok}"},
        json={
            "response": "Okta and Azure AD.",
            "clarification_id": clarification["id"],
        },
    )
    assert responded.status_code == 201, responded.text
    responded_body = responded.json()
    assert responded_body["status"] == "TRIAGE"
    assert responded_body["version"] == 4
    response_comment = responded_body["comments"][-1]
    assert response_comment["comment_type"] == "CLARIFICATION_RESPONSE"
    assert response_comment["body"] == "Okta and Azure AD."

    # Responding when not awaiting clarification fails cleanly.
    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/clarifications/respond",
            headers={"Authorization": f"Bearer {member_a_tok}"},
            json={"response": "Again."},
        )
    ).status_code == 400

    # Invalid clarification id is rejected.
    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/clarifications",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json={"question": "Follow-up question?"},
        )
    ).status_code == 201
    assert (
        await client.post(
            f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/clarifications/respond",
            headers={"Authorization": f"Bearer {member_a_tok}"},
            json={
                "response": "Answering the wrong request.",
                "clarification_id": str(uuid.uuid4()),
            },
        )
    ).status_code == 404

    activity = await client.get(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}/activity",
        headers={"Authorization": f"Bearer {member_a_tok}"},
    )
    assert activity.status_code == 200
    kinds = [event["kind"] for event in activity.json()]
    assert kinds.count("clarification_request") == 2
    assert kinds.count("clarification_response") == 1

    audits = await client.get(
        f"/api/v1/organizations/{org_id}/audit-logs",
        headers={"Authorization": f"Bearer {cadmin_tok}"},
    )
    assert audits.status_code == 200
    actions = {entry["action"] for entry in audits.json()}
    assert {
        "ticket.clarification_requested",
        "ticket.clarification_responded",
    }.issubset(actions)


async def test_optimistic_concurrency_guards(wf_ctx) -> None:
    """Stale expected_version values are rejected with HTTP 409."""
    client: AsyncClient = wf_ctx["client"]
    org = await _register_org(wf_ctx, "wfcon")
    org_id = org["organization"]["id"]
    cadmin_tok = org["access_token"]
    org_uuid = uuid.UUID(org_id)

    _, pm_tok = await _add_user(wf_ctx, org_uuid, Role.PROJECT_MANAGER, "pm")
    _, member_tok = await _add_user(wf_ctx, org_uuid, Role.CLIENT_MEMBER, "mem")

    project_id = await _create_project(client, org_id, cadmin_tok, "CON")
    ticket_id = (
        await _create_ticket(client, org_id, project_id, member_tok, "Concurrency")
    )["id"]

    first = await _assert_transition(
        client, org_id, ticket_id, pm_tok, "TRIAGE", expected_version=1
    )
    assert first["version"] == 2

    stale = await _transition(
        client, org_id, ticket_id, pm_tok, "PLANNED", expected_version=1
    )
    assert stale.status_code == 409
    assert "changed since you loaded it" in stale.json()["detail"]

    current = await client.get(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {pm_tok}"},
    )
    assert current.json()["status"] == "TRIAGE"
    assert current.json()["version"] == 2

    second = await _assert_transition(
        client, org_id, ticket_id, pm_tok, "PLANNED", expected_version=2
    )
    assert second["version"] == 3

    assert (
        await _transition(
            client, org_id, ticket_id, pm_tok, "IN_PROGRESS", expected_version=999
        )
    ).status_code == 409

    async with wf_ctx["session_factory"]() as session:
        await set_rls_bypass(session, True)
        rows = (
            (
                await session.execute(
                    select(TicketTransition)
                    .where(TicketTransition.ticket_id == uuid.UUID(ticket_id))
                    .order_by(TicketTransition.created_at)
                )
            )
            .scalars()
            .all()
        )
    assert len(rows) == 2
    assert [(row.from_status, row.to_status) for row in rows] == [
        ("SUBMITTED", "TRIAGE"),
        ("TRIAGE", "PLANNED"),
    ]


async def test_project_workflow_configuration_restrictions(wf_ctx) -> None:
    """Project rules can narrow transitions but never add unsafe ones."""
    client: AsyncClient = wf_ctx["client"]
    org = await _register_org(wf_ctx, "wfcfg")
    org_id = org["organization"]["id"]
    cadmin_tok = org["access_token"]
    org_uuid = uuid.UUID(org_id)

    _, pm_tok = await _add_user(wf_ctx, org_uuid, Role.PROJECT_MANAGER, "pm")
    _, member_tok = await _add_user(wf_ctx, org_uuid, Role.CLIENT_MEMBER, "mem")

    project_id = await _create_project(client, org_id, cadmin_tok, "CFG")
    ticket_id = (
        await _create_ticket(client, org_id, project_id, member_tok, "Configured flow")
    )["id"]
    await _to_triage(client, org_id, ticket_id, pm_tok)

    base = await client.get(
        f"/api/v1/organizations/{org_id}/projects/{project_id}/workflow",
        headers={"Authorization": f"Bearer {cadmin_tok}"},
    )
    assert base.status_code == 200
    base_body = base.json()
    assert base_body["blocking_enabled"] is True
    assert base_body["cancellation_enabled"] is True
    assert {"from": "TRIAGE", "to": "PLANNED"} in base_body["transitions"]
    assert "BLOCKED" in base_body["statuses"]

    # Clients cannot change workflow policy.
    assert (
        await client.put(
            f"/api/v1/organizations/{org_id}/projects/{project_id}/workflow",
            headers={"Authorization": f"Bearer {cadmin_tok}"},
            json={"disabled_transitions": [{"from": "TRIAGE", "to": "PLANNED"}]},
        )
    ).status_code == 403

    # Unsafe or unknown transitions are rejected at validation time.
    for invalid_payload in (
        {"disabled_transitions": [{"from": "SUBMITTED", "to": "COMPLETED"}]},
        {"disabled_transitions": [{"from": "BLOCKED", "to": "TRIAGE"}]},
        {
            "disabled_transitions": [{"from": "TRIAGE", "to": "PLANNED"}],
            "required_reasons": [{"from": "TRIAGE", "to": "PLANNED"}],
        },
        {"disabled_transitions": [{"from": "TRIAGE", "to": "PLANNED"}] * 2},
    ):
        response = await client.put(
            f"/api/v1/organizations/{org_id}/projects/{project_id}/workflow",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json=invalid_payload,
        )
        assert response.status_code == 422, response.text

    updated = await client.put(
        f"/api/v1/organizations/{org_id}/projects/{project_id}/workflow",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={
            "disabled_transitions": [{"from": "TRIAGE", "to": "PLANNED"}],
            "required_reasons": [],
            "blocking_enabled": True,
            "cancellation_enabled": True,
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["disabled_transitions"] == [
        {"from": "TRIAGE", "to": "PLANNED"}
    ]

    detail = await client.get(
        f"/api/v1/organizations/{org_id}/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {pm_tok}"},
    )
    assert "PLANNED" not in detail.json()["allowed_transitions"]
    assert (
        await _transition(client, org_id, ticket_id, pm_tok, "PLANNED")
    ).status_code == 400

    # required_reasons makes a normally optional transition require a reason.
    await client.put(
        f"/api/v1/organizations/{org_id}/projects/{project_id}/workflow",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={
            "disabled_transitions": [],
            "required_reasons": [{"from": "TRIAGE", "to": "PLANNED"}],
            "blocking_enabled": True,
            "cancellation_enabled": True,
        },
    )
    assert (
        await _transition(client, org_id, ticket_id, pm_tok, "PLANNED")
    ).status_code == 400
    assert (
        await _transition(
            client,
            org_id,
            ticket_id,
            pm_tok,
            "PLANNED",
            reason="Approved in planning review",
        )
    ).status_code == 200

    # Disabling blocking and cancellation is enforced.
    await client.put(
        f"/api/v1/organizations/{org_id}/projects/{project_id}/workflow",
        headers={"Authorization": f"Bearer {pm_tok}"},
        json={
            "disabled_transitions": [],
            "required_reasons": [],
            "blocking_enabled": False,
            "cancellation_enabled": False,
        },
    )
    assert (
        await _transition(
            client, org_id, ticket_id, pm_tok, "BLOCKED", reason="Blocked"
        )
    ).status_code == 400
    assert (
        await _transition(
            client, org_id, ticket_id, pm_tok, "CANCELLED", reason="Cancel"
        )
    ).status_code == 400


async def test_workflow_tenant_isolation(wf_ctx) -> None:
    """Workflow endpoints enforce strict organization isolation."""
    client: AsyncClient = wf_ctx["client"]
    org_a = await _register_org(wf_ctx, "wfisoa")
    org_b = await _register_org(wf_ctx, "wfisob")
    org_a_id = org_a["organization"]["id"]
    org_b_id = org_b["organization"]["id"]
    tok_a = org_a["access_token"]
    tok_b = org_b["access_token"]
    org_a_uuid = uuid.UUID(org_a_id)

    _, pm_tok = await _add_user(wf_ctx, org_a_uuid, Role.PROJECT_MANAGER, "pm")

    project_id = await _create_project(client, org_a_id, tok_a, "ISOA")
    ticket_id = (
        await _create_ticket(
            client, org_a_id, project_id, tok_a, "Org A private workflow"
        )
    )["id"]

    # Org B cannot touch any workflow surface for Org A.
    assert (
        await client.get(
            f"/api/v1/organizations/{org_a_id}/tickets/{ticket_id}/activity",
            headers={"Authorization": f"Bearer {tok_b}"},
        )
    ).status_code == 403
    assert (
        await client.get(
            f"/api/v1/organizations/{org_a_id}/tickets/{ticket_id}/notes",
            headers={"Authorization": f"Bearer {tok_b}"},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/organizations/{org_a_id}/tickets/{ticket_id}/notes",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"body": "Cross-tenant note"},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/organizations/{org_a_id}/tickets/{ticket_id}/clarifications",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"question": "Cross-tenant question?"},
        )
    ).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_a_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"status": "TRIAGE"},
        )
    ).status_code == 403
    assert (
        await client.put(
            f"/api/v1/organizations/{org_a_id}/projects/{project_id}/workflow",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"disabled_transitions": []},
        )
    ).status_code == 403

    # Org B listing/filtering cannot see Org A tickets.
    listing = await client.get(
        f"/api/v1/tickets?organization_id={org_a_id}",
        headers={"Authorization": f"Bearer {tok_b}"},
    )
    assert listing.status_code == 403

    # Internal staff with Org A membership can still operate.
    assert (
        await client.patch(
            f"/api/v1/organizations/{org_a_id}/tickets/{ticket_id}/status",
            headers={"Authorization": f"Bearer {pm_tok}"},
            json={"status": "TRIAGE"},
        )
    ).status_code == 200
    assert org_b_id != org_a_id


def _matrix_ticket(
    status: str,
    *,
    created_by: uuid.UUID,
    blocked_from: str | None = None,
) -> Ticket:
    """Build an in-memory ticket for pure workflow matrix assertions."""
    return Ticket(
        id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        ticket_number="MATRIX-1",
        title="Matrix ticket",
        description="In-memory workflow matrix ticket.",
        ticket_type="FEATURE",
        priority="MEDIUM",
        status=status,
        created_by=created_by,
        version=1,
        blocked_from_status=blocked_from,
    )


def test_every_canonical_transition_and_role_rule() -> None:
    """Exercise every source/target pair, role allow-list, block, and cancel rule."""
    actor_id = uuid.uuid4()
    manager_permissions = frozenset({Permission.TICKET_MANAGE})
    no_permissions: frozenset[Permission] = frozenset()

    # Every manager transition must match the canonical graph plus dynamic
    # BLOCKED/CANCELLED transitions from active statuses (except deployment gates).
    for source in TICKET_STATUSES:
        ticket = _matrix_ticket(source, created_by=actor_id)
        expected = {
            t
            for t in STATIC_TRANSITIONS.get(source, frozenset())
            if (source, t) not in DEPLOYMENT_GATE_TRANSITIONS
        }
        if source in ACTIVE_STATUSES:
            expected.update({"BLOCKED", "CANCELLED"})

        actual = {
            target
            for target in TICKET_STATUSES
            if role_can_transition(
                role=Role.PROJECT_MANAGER,
                permissions=manager_permissions,
                actor_user_id=actor_id,
                ticket=ticket,
                rules=WorkflowRules(),
                target_status=target,
            )
        }
        assert actual == expected, source

        for target in set(TICKET_STATUSES) - expected:
            assert not role_can_transition(
                role=Role.PROJECT_MANAGER,
                permissions=manager_permissions,
                actor_user_id=actor_id,
                ticket=ticket,
                rules=WorkflowRules(),
                target_status=target,
            ), (source, target)

        assert allowed_transitions_for(
            role=Role.PROJECT_MANAGER,
            permissions=manager_permissions,
            actor_user_id=actor_id,
            ticket=ticket,
            project=None,
        ) == [target for target in TICKET_STATUSES if target in expected]

        # Platform/Agency ADMIN additionally controls deployment gates.
        admin_expected = set(STATIC_TRANSITIONS.get(source, frozenset()))
        if source in ACTIVE_STATUSES:
            admin_expected.update({"BLOCKED", "CANCELLED"})
        admin_actual = {
            target
            for target in TICKET_STATUSES
            if role_can_transition(
                role=Role.ADMIN,
                permissions=manager_permissions,
                actor_user_id=actor_id,
                ticket=ticket,
                rules=WorkflowRules(),
                target_status=target,
            )
        }
        assert admin_actual == admin_expected, source

    # Non-manager roles only get the explicitly allow-listed static pairs.
    for (source, target), allowed_roles in TRANSITION_ROLE_ALLOWLIST.items():
        ticket = _matrix_ticket(source, created_by=actor_id)
        for role in Role:
            assert role_can_transition(
                role=role,
                permissions=no_permissions,
                actor_user_id=actor_id,
                ticket=ticket,
                rules=WorkflowRules(),
                target_status=target,
            ) is (role in allowed_roles), (source, target, role)

    # Blocking is restricted to engineering roles unless the manager permission is held.
    for source in ACTIVE_STATUSES:
        ticket = _matrix_ticket(source, created_by=actor_id)
        for role in Role:
            assert role_can_transition(
                role=role,
                permissions=no_permissions,
                actor_user_id=actor_id,
                ticket=ticket,
                rules=WorkflowRules(),
                target_status="BLOCKED",
            ) is (role in BLOCKED_TRANSITION_ROLES), (source, role)

    # Unblocking restores exactly the recorded status and follows the same roles.
    for restore in ACTIVE_STATUSES:
        ticket = _matrix_ticket(
            "BLOCKED", created_by=actor_id, blocked_from=restore
        )
        for role in Role:
            expected = role in BLOCKED_TRANSITION_ROLES
            assert role_can_transition(
                role=role,
                permissions=no_permissions,
                actor_user_id=actor_id,
                ticket=ticket,
                rules=WorkflowRules(),
                target_status=restore,
            ) is expected, (restore, role)
            for wrong in ACTIVE_STATUSES - {restore}:
                assert not role_can_transition(
                    role=role,
                    permissions=no_permissions,
                    actor_user_id=actor_id,
                    ticket=ticket,
                    rules=WorkflowRules(),
                    target_status=wrong,
                ), (restore, wrong, role)

    # Client cancellation is limited to early statuses and ticket ownership.
    for source in ACTIVE_STATUSES:
        ticket = _matrix_ticket(source, created_by=actor_id)
        other_ticket = _matrix_ticket(source, created_by=uuid.uuid4())
        for role in Role:
            expected = (
                role in CLIENT_ROLES
                and source in CLIENT_CANCELLABLE_STATUSES
            )
            assert role_can_transition(
                role=role,
                permissions=no_permissions,
                actor_user_id=actor_id,
                ticket=ticket,
                rules=WorkflowRules(),
                target_status="CANCELLED",
            ) is expected, (source, role)
            if role == Role.CLIENT_MEMBER:
                assert not role_can_transition(
                    role=role,
                    permissions=no_permissions,
                    actor_user_id=actor_id,
                    ticket=other_ticket,
                    rules=WorkflowRules(),
                    target_status="CANCELLED",
                ), source

    # Blocking and cancellation switches narrow dynamic transitions.
    disabled_rules = WorkflowRules(
        blocking_enabled=False, cancellation_enabled=False
    )
    for source in ACTIVE_STATUSES:
        ticket = _matrix_ticket(source, created_by=actor_id)
        for target in ("BLOCKED", "CANCELLED"):
            assert not role_can_transition(
                role=Role.ADMIN,
                permissions=manager_permissions,
                actor_user_id=actor_id,
                ticket=ticket,
                rules=disabled_rules,
                target_status=target,
            ), (source, target)

    # A blocked ticket can always unblock even when blocking is disabled.
    ticket = _matrix_ticket(
        "BLOCKED", created_by=actor_id, blocked_from="IN_PROGRESS"
    )
    assert role_can_transition(
        role=Role.DEVELOPER,
        permissions=no_permissions,
        actor_user_id=actor_id,
        ticket=ticket,
        rules=disabled_rules,
        target_status="IN_PROGRESS",
    )
