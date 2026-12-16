"""Database connectivity, schema, and migration verification tests."""

from __future__ import annotations

import pytest
from sqlalchemy import func, inspect, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db.session import check_database_health, set_rls_bypass, set_rls_org_context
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


EXPECTED_TABLES = {
    "organizations",
    "users",
    "memberships",
    "organization_invitations",
    "projects",
    "project_members",
    "tickets",
    "ticket_comments",
    "ticket_attachments",
    "audit_logs",
}


async def test_database_health_check() -> None:
    """Verify PostgreSQL connectivity via the application role."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    try:
        health = await check_database_health(engine)
        assert health == {
            "status": "ok",
            "database": "zyvera_os",
            "role": "zyvera_app",
        }
    finally:
        await engine.dispose()


async def test_all_core_tables_foreign_keys_and_indexes_exist() -> None:
    """Verify all six core tables, FKs, unique constraints, and indexes exist."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    try:
        async with engine.connect() as conn:
            def _inspect_schema(sync_conn):
                inspector = inspect(sync_conn)
                tables = set(inspector.get_table_names(schema="public"))
                fks = {t: inspector.get_foreign_keys(t, schema="public") for t in EXPECTED_TABLES}
                uqs = {t: inspector.get_unique_constraints(t, schema="public") for t in EXPECTED_TABLES}
                idxs = {t: inspector.get_indexes(t, schema="public") for t in EXPECTED_TABLES}
                return tables, fks, uqs, idxs

            tables, fks, uqs, idxs = await conn.run_sync(_inspect_schema)

        assert EXPECTED_TABLES.issubset(tables)
        assert "alembic_version" in tables

        # Verify critical foreign keys
        assert any(fk["referred_table"] == "organizations" for fk in fks["memberships"])
        assert any(fk["referred_table"] == "users" for fk in fks["memberships"])
        assert any(fk["referred_table"] == "organizations" for fk in fks["projects"])
        assert any(fk["referred_table"] == "projects" for fk in fks["tickets"])
        assert any(fk["referred_table"] == "users" for fk in fks["tickets"])
        assert any(fk["referred_table"] == "organizations" for fk in fks["audit_logs"])

        # Verify organization-scoped uniqueness
        assert any(set(uq["column_names"]) == {"organization_id", "user_id"} for uq in uqs["memberships"])
        assert any(set(uq["column_names"]) == {"organization_id", "name"} for uq in uqs["projects"])
        assert any(set(uq["column_names"]) == {"organization_id", "ticket_number"} for uq in uqs["tickets"])

        # Verify indexes exist on tenant-scoped and lookup columns
        assert any(idx["name"] == "ix_organizations_slug" and idx["unique"] for idx in idxs["organizations"])
        assert any(idx["name"] == "ix_users_email" and idx["unique"] for idx in idxs["users"])
        assert any(idx["name"] == "ix_tickets_org_status" for idx in idxs["tickets"])
        assert any(idx["name"] == "ix_audit_logs_org_created_at" for idx in idxs["audit_logs"])
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    "model",
    [
        Organization,
        User,
        Membership,
        OrganizationInvitation,
        Project,
        ProjectMember,
        Ticket,
        TicketComment,
        TicketAttachment,
        AuditLog,
    ],
)
async def test_orm_models_queryable(model: type) -> None:
    """Verify SQLAlchemy ORM queries execute cleanly against each table."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with session_factory() as session:
            await set_rls_bypass(session, True)
            count = (await session.execute(select(func.count()).select_from(model))).scalar_one()
            assert count >= 0
            rls_enabled = (
                await session.execute(
                    text("SELECT count(*) FROM pg_policies WHERE schemaname = 'public'")
                )
            ).scalar_one()
            assert rls_enabled >= 19
    finally:
        await engine.dispose()


async def test_postgresql_rls_fail_closed_and_org_scoped() -> None:
    """Verify FORCE ROW LEVEL SECURITY denies cross-tenant reads without org context."""
    import uuid

    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    org_a_id = uuid.uuid4()
    org_b_id = uuid.uuid4()
    proj_a_id = uuid.uuid4()
    proj_b_id = uuid.uuid4()
    try:
        async with session_factory() as session:
            await set_rls_bypass(session, True)
            session.add_all(
                [
                    Organization(id=org_a_id, name=f"RLS Org A {org_a_id.hex[:6]}", slug=f"rls-a-{org_a_id.hex[:8]}", status="active"),
                    Organization(id=org_b_id, name=f"RLS Org B {org_b_id.hex[:6]}", slug=f"rls-b-{org_b_id.hex[:8]}", status="active"),
                    Project(id=proj_a_id, organization_id=org_a_id, name="RLS Project A", project_key="RLSA"),
                    Project(id=proj_b_id, organization_id=org_b_id, name="RLS Project B", project_key="RLSB"),
                ]
            )
            await session.commit()

        # Without any RLS context, fail-closed returns 0 rows.
        async with session_factory() as raw_session:
            raw_count = (
                await raw_session.execute(
                    select(func.count()).select_from(Project).where(Project.id.in_([proj_a_id, proj_b_id]))
                )
            ).scalar_one()
            assert raw_count == 0

        # With Org A context, only Org A's project is visible.
        async with session_factory() as org_a_session:
            await set_rls_org_context(org_a_session, org_a_id)
            visible_ids = list(
                (
                    await org_a_session.execute(
                        select(Project.id).where(Project.id.in_([proj_a_id, proj_b_id]))
                    )
                )
                .scalars()
                .all()
            )
            assert visible_ids == [proj_a_id]
    finally:
        async with session_factory() as cleanup:
            await set_rls_bypass(cleanup, True)
            await cleanup.execute(text("DELETE FROM projects WHERE id = ANY(:ids)"), {"ids": [proj_a_id, proj_b_id]})
            await cleanup.execute(text("DELETE FROM organizations WHERE id = ANY(:ids)"), {"ids": [org_a_id, org_b_id]})
            await cleanup.commit()
        await engine.dispose()
