"""Organization-scoped and directory Project endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.api.deps import (
    AuthenticatedPrincipal,
    TenantContext,
    get_current_principal,
    require_org_permission,
    resolve_tenant_context,
)
from app.core.rbac import INTERNAL_AGENCY_ROLES, Permission, Role
from app.core.ticket_workflow import (
    STATIC_TRANSITIONS,
    TICKET_STATUSES,
    WorkflowRules,
    serialize_workflow_rules,
    workflow_rules_from_raw,
)
from app.db.session import get_db, set_rls_bypass
from app.models.membership import Membership
from app.models.organization import Organization
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.user import User
from app.schemas.tenant import (
    ProjectCreateRequest,
    ProjectDetailOut,
    ProjectMemberAssignRequest,
    ProjectMemberOut,
    ProjectOut,
    ProjectUpdateRequest,
    ProjectWorkflowOut,
    ProjectWorkflowUpdateRequest,
    WorkflowTransitionRule,
    derive_project_key,
    validate_repository_url,
)
from app.services.audit import record_audit_log


router = APIRouter(prefix="/organizations/{org_id}/projects", tags=["projects"])
directory_router = APIRouter(prefix="/projects", tags=["projects"])

_INTERNAL_PROJECT_ROLES = frozenset(
    {"project_manager", "developer", "qa_engineer", "security_engineer"}
)


def _assert_org_active_for_project_write(ctx: TenantContext) -> None:
    if ctx.organization.status == "suspended" and ctx.effective_role not in {
        Role.SUPER_ADMIN,
        Role.ADMIN,
    }:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization is currently suspended.",
        )


async def _validate_project_manager(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    manager_id: uuid.UUID | None,
) -> User | None:
    if manager_id is None:
        return None
    membership = (
        await db.execute(
            select(Membership)
            .options(joinedload(Membership.user))
            .where(
                Membership.organization_id == organization_id,
                Membership.user_id == manager_id,
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Assigned project manager must be a member of the target organization.",
        )
    if not membership.user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Assigned project manager account is inactive.",
        )
    return membership.user


def _build_project_out(
    project: Project,
    *,
    member_count: int,
) -> ProjectOut:
    org = project.organization
    mgr = project.project_manager
    return ProjectOut(
        id=project.id,
        organization_id=project.organization_id,
        organization_name=org.name if org else None,
        organization_slug=org.slug if org else None,
        name=project.name,
        project_key=project.project_key,
        description=project.description,
        repository_provider=project.repository_provider,
        repository_url=project.repository_url,
        default_branch=project.default_branch,
        technology_stack=list(project.technology_stack or []),
        project_manager_id=project.project_manager_id,
        project_manager_name=mgr.full_name if mgr else None,
        project_manager_email=mgr.email if mgr else None,
        member_count=member_count,
        status=project.status,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


async def _fetch_project_detail(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    organization_id: uuid.UUID,
) -> ProjectDetailOut:
    project = (
        await db.execute(
            select(Project)
            .options(
                joinedload(Project.organization),
                joinedload(Project.project_manager),
                joinedload(Project.members).joinedload(ProjectMember.user),
            )
            .where(
                Project.id == project_id,
                Project.organization_id == organization_id,
            )
        )
    ).unique().scalar_one_or_none()

    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )

    member_items = [
        ProjectMemberOut(
            id=m.id,
            organization_id=m.organization_id,
            project_id=m.project_id,
            user_id=m.user_id,
            project_role=m.project_role,
            user_email=m.user.email,
            user_full_name=m.user.full_name,
            created_at=m.created_at,
        )
        for m in sorted(project.members, key=lambda item: item.created_at)
    ]

    base = _build_project_out(project, member_count=len(member_items))
    return ProjectDetailOut(**base.model_dump(), members=member_items)


async def _query_projects_list(
    db: AsyncSession,
    *,
    organization_ids: list[uuid.UUID] | None,
    search: str | None,
    status_filter: str | None,
    technology: str | None,
) -> list[ProjectOut]:
    member_counts = (
        select(
            ProjectMember.project_id.label("proj_id"),
            func.count(ProjectMember.id).label("member_count"),
        )
        .group_by(ProjectMember.project_id)
        .subquery()
    )

    stmt = (
        select(
            Project,
            func.coalesce(member_counts.c.member_count, 0).label("member_count"),
        )
        .options(
            joinedload(Project.organization),
            joinedload(Project.project_manager),
        )
        .outerjoin(member_counts, Project.id == member_counts.c.proj_id)
        .order_by(Project.created_at.desc())
    )

    if organization_ids is not None:
        if not organization_ids:
            return []
        stmt = stmt.where(Project.organization_id.in_(organization_ids))

    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Project.name.ilike(term),
                Project.project_key.ilike(term),
                Project.description.ilike(term),
            )
        )

    if status_filter:
        stmt = stmt.where(Project.status == status_filter)

    rows = (await db.execute(stmt)).unique().all()
    results = [_build_project_out(proj, member_count=int(m_count)) for proj, m_count in rows]

    if technology and technology.strip():
        tech_needle = technology.strip().lower()
        results = [
            item
            for item in results
            if any(tech_needle in t.lower() for t in item.technology_stack)
        ]

    return results


@directory_router.get("", response_model=list[ProjectOut])
async def list_authorized_projects(
    organization_id: uuid.UUID | None = Query(default=None),
    search: str | None = Query(default=None, max_length=120),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(active|archived)$"),
    technology: str | None = Query(default=None, max_length=50),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> list[ProjectOut]:
    """List projects across authorized organizations with search and filters."""
    is_agency_admin = principal.has_global_role(Role.SUPER_ADMIN) or principal.has_global_role(Role.ADMIN)

    if organization_id is not None:
        await resolve_tenant_context(
            org_id=organization_id,
            principal=principal,
            db=db,
            required_permission=Permission.PROJECT_READ,
        )
        org_scope: list[uuid.UUID] | None = [organization_id]
    elif is_agency_admin:
        await set_rls_bypass(db, True)
        org_scope = None
    else:
        await set_rls_bypass(db, True)
        org_scope = [m.organization_id for m in principal.memberships]

    return await _query_projects_list(
        db,
        organization_ids=org_scope,
        search=search,
        status_filter=status_filter,
        technology=technology,
    )


@directory_router.get("/{project_id}", response_model=ProjectDetailOut)
async def get_authorized_project_by_id(
    project_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> ProjectDetailOut:
    """Retrieve project detail by ID after enforcing organization tenant authorization."""
    await set_rls_bypass(db, True)
    project_row = (
        await db.execute(select(Project).where(Project.id == project_id))
    ).scalar_one_or_none()
    if project_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )

    await resolve_tenant_context(
        org_id=project_row.organization_id,
        principal=principal,
        db=db,
        required_permission=Permission.PROJECT_READ,
    )
    return await _fetch_project_detail(
        db,
        project_id=project_id,
        organization_id=project_row.organization_id,
    )


@router.post(
    "",
    response_model=ProjectOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_project(
    payload: ProjectCreateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.PROJECT_CREATE)),
    db: AsyncSession = Depends(get_db),
) -> ProjectOut:
    """Create a project strictly within `ctx.organization.id`."""
    _assert_org_active_for_project_write(ctx)

    project_key = payload.project_key or derive_project_key(payload.name)

    existing_name = (
        await db.execute(
            select(Project).where(
                Project.organization_id == ctx.organization.id,
                Project.name == payload.name,
            )
        )
    ).scalar_one_or_none()
    if existing_name is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A project with this name already exists in this organization.",
        )

    existing_key = (
        await db.execute(
            select(Project).where(
                Project.organization_id == ctx.organization.id,
                Project.project_key == project_key,
            )
        )
    ).scalar_one_or_none()
    if existing_key is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A project with this project_key already exists in this organization.",
        )

    await _validate_project_manager(
        db,
        organization_id=ctx.organization.id,
        manager_id=payload.project_manager_id,
    )

    project = Project(
        organization_id=ctx.organization.id,
        name=payload.name,
        project_key=project_key,
        description=payload.description,
        repository_provider=payload.repository_provider,
        repository_url=payload.repository_url,
        default_branch=payload.default_branch,
        technology_stack=payload.technology_stack,
        project_manager_id=payload.project_manager_id,
        status="active",
    )
    db.add(project)
    await db.flush()

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="project.created",
        entity_type="project",
        entity_id=project.id,
        metadata={
            "name": project.name,
            "project_key": project.project_key,
            "repository_provider": project.repository_provider,
        },
    )

    detail = await _fetch_project_detail(
        db,
        project_id=project.id,
        organization_id=ctx.organization.id,
    )
    return ProjectOut(**detail.model_dump(exclude={"members"}))


@router.get("", response_model=list[ProjectOut])
async def list_projects(
    search: str | None = Query(default=None, max_length=120),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(active|archived)$"),
    technology: str | None = Query(default=None, max_length=50),
    ctx: TenantContext = Depends(require_org_permission(Permission.PROJECT_READ)),
    db: AsyncSession = Depends(get_db),
) -> list[ProjectOut]:
    """List projects belonging exclusively to `ctx.organization.id`."""
    return await _query_projects_list(
        db,
        organization_ids=[ctx.organization.id],
        search=search,
        status_filter=status_filter,
        technology=technology,
    )


@router.get("/{project_id}", response_model=ProjectDetailOut)
async def get_project(
    project_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.PROJECT_READ)),
    db: AsyncSession = Depends(get_db),
) -> ProjectDetailOut:
    """Fetch a single project strictly scoped to `ctx.organization.id`."""
    return await _fetch_project_detail(
        db,
        project_id=project_id,
        organization_id=ctx.organization.id,
    )


@router.patch("/{project_id}", response_model=ProjectDetailOut)
async def update_project(
    project_id: uuid.UUID,
    payload: ProjectUpdateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.PROJECT_UPDATE)),
    db: AsyncSession = Depends(get_db),
) -> ProjectDetailOut:
    """Update project fields and repository metadata within `ctx.organization.id`."""
    _assert_org_active_for_project_write(ctx)

    project = (
        await db.execute(
            select(Project).where(
                Project.id == project_id,
                Project.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )

    fields_set = payload.model_fields_set
    updated_fields: list[str] = []

    if "name" in fields_set and payload.name is not None and payload.name != project.name:
        dup_name = (
            await db.execute(
                select(Project).where(
                    Project.organization_id == ctx.organization.id,
                    Project.name == payload.name,
                    Project.id != project.id,
                )
            )
        ).scalar_one_or_none()
        if dup_name is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Another project in this organization already uses this name.",
            )
        project.name = payload.name
        updated_fields.append("name")

    if (
        "project_key" in fields_set
        and payload.project_key is not None
        and payload.project_key != project.project_key
    ):
        dup_key = (
            await db.execute(
                select(Project).where(
                    Project.organization_id == ctx.organization.id,
                    Project.project_key == payload.project_key,
                    Project.id != project.id,
                )
            )
        ).scalar_one_or_none()
        if dup_key is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Another project in this organization already uses this project_key.",
            )
        project.project_key = payload.project_key
        updated_fields.append("project_key")

    if "description" in fields_set:
        project.description = payload.description
        updated_fields.append("description")

    effective_provider = (
        payload.repository_provider
        if "repository_provider" in fields_set and payload.repository_provider is not None
        else project.repository_provider
    )
    effective_url = (
        payload.repository_url
        if "repository_url" in fields_set
        else project.repository_url
    )

    if "repository_provider" in fields_set or "repository_url" in fields_set:
        try:
            validated_url = validate_repository_url(effective_url, effective_provider)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc
        if "repository_provider" in fields_set and payload.repository_provider is not None:
            project.repository_provider = payload.repository_provider
            updated_fields.append("repository_provider")
        if "repository_url" in fields_set:
            project.repository_url = validated_url
            updated_fields.append("repository_url")

    if "default_branch" in fields_set and payload.default_branch is not None:
        project.default_branch = payload.default_branch
        updated_fields.append("default_branch")

    if "technology_stack" in fields_set and payload.technology_stack is not None:
        project.technology_stack = payload.technology_stack
        updated_fields.append("technology_stack")

    if "project_manager_id" in fields_set:
        await _validate_project_manager(
            db,
            organization_id=ctx.organization.id,
            manager_id=payload.project_manager_id,
        )
        project.project_manager_id = payload.project_manager_id
        updated_fields.append("project_manager_id")

    await db.flush()
    await db.refresh(project)

    if updated_fields:
        await record_audit_log(
            db,
            organization_id=ctx.organization.id,
            actor_user_id=ctx.principal.user.id,
            action="project.updated",
            entity_type="project",
            entity_id=project.id,
            metadata={"updated_fields": sorted(set(updated_fields))},
        )

    return await _fetch_project_detail(
        db,
        project_id=project.id,
        organization_id=ctx.organization.id,
    )


@router.post("/{project_id}/archive", response_model=ProjectDetailOut)
async def archive_project(
    project_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.PROJECT_UPDATE)),
    db: AsyncSession = Depends(get_db),
) -> ProjectDetailOut:
    """Archive a project within `ctx.organization.id`."""
    _assert_org_active_for_project_write(ctx)

    project = (
        await db.execute(
            select(Project).where(
                Project.id == project_id,
                Project.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )

    previous_status = project.status
    project.status = "archived"
    await db.flush()

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="project.archived",
        entity_type="project",
        entity_id=project.id,
        metadata={"previous_status": previous_status, "new_status": "archived"},
    )
    return await _fetch_project_detail(
        db,
        project_id=project.id,
        organization_id=ctx.organization.id,
    )


@router.post("/{project_id}/reactivate", response_model=ProjectDetailOut)
async def reactivate_project(
    project_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.PROJECT_UPDATE)),
    db: AsyncSession = Depends(get_db),
) -> ProjectDetailOut:
    """Reactivate an archived project within `ctx.organization.id`."""
    _assert_org_active_for_project_write(ctx)

    project = (
        await db.execute(
            select(Project).where(
                Project.id == project_id,
                Project.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )

    previous_status = project.status
    project.status = "active"
    await db.flush()

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="project.reactivated",
        entity_type="project",
        entity_id=project.id,
        metadata={"previous_status": previous_status, "new_status": "active"},
    )
    return await _fetch_project_detail(
        db,
        project_id=project.id,
        organization_id=ctx.organization.id,
    )


@router.get("/{project_id}/members", response_model=list[ProjectMemberOut])
async def list_project_members(
    project_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.PROJECT_READ)),
    db: AsyncSession = Depends(get_db),
) -> list[ProjectMemberOut]:
    """List assigned team members for a project."""
    detail = await _fetch_project_detail(
        db,
        project_id=project_id,
        organization_id=ctx.organization.id,
    )
    return detail.members


@router.post(
    "/{project_id}/members",
    response_model=ProjectMemberOut,
    status_code=status.HTTP_201_CREATED,
)
async def assign_project_member(
    project_id: uuid.UUID,
    payload: ProjectMemberAssignRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.PROJECT_UPDATE)),
    db: AsyncSession = Depends(get_db),
) -> ProjectMemberOut:
    """Assign an organization member to a project (enforcing tenant and role rules)."""
    _assert_org_active_for_project_write(ctx)

    if (
        ctx.effective_role == Role.CLIENT_ADMIN
        and payload.project_role in _INTERNAL_PROJECT_ROLES
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Client administrators cannot assign internal engineering project roles.",
        )

    project = (
        await db.execute(
            select(Project).where(
                Project.id == project_id,
                Project.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )

    org_membership = (
        await db.execute(
            select(Membership)
            .options(joinedload(Membership.user))
            .where(
                Membership.organization_id == ctx.organization.id,
                Membership.user_id == payload.user_id,
            )
        )
    ).scalar_one_or_none()
    if org_membership is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User must be an active member of this organization before project assignment.",
        )

    existing = (
        await db.execute(
            select(ProjectMember).where(
                ProjectMember.project_id == project.id,
                ProjectMember.user_id == payload.user_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User is already assigned to this project.",
        )

    member = ProjectMember(
        organization_id=ctx.organization.id,
        project_id=project.id,
        user_id=payload.user_id,
        project_role=payload.project_role,
    )
    db.add(member)
    await db.flush()

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="project.member_assigned",
        entity_type="project_member",
        entity_id=member.id,
        metadata={
            "project_id": str(project.id),
            "target_user_id": str(payload.user_id),
            "project_role": payload.project_role,
        },
    )

    return ProjectMemberOut(
        id=member.id,
        organization_id=member.organization_id,
        project_id=member.project_id,
        user_id=member.user_id,
        project_role=member.project_role,
        user_email=org_membership.user.email,
        user_full_name=org_membership.user.full_name,
        created_at=member.created_at,
    )


@router.delete(
    "/{project_id}/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_project_member(
    project_id: uuid.UUID,
    member_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.PROJECT_UPDATE)),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Remove an assigned team member from a project."""
    _assert_org_active_for_project_write(ctx)

    member = (
        await db.execute(
            select(ProjectMember).where(
                ProjectMember.id == member_id,
                ProjectMember.project_id == project_id,
                ProjectMember.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project member assignment not found.",
        )

    removed_user_id = member.user_id
    await db.delete(member)
    await db.flush()

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="project.member_removed",
        entity_type="project_member",
        entity_id=member_id,
        metadata={
            "project_id": str(project_id),
            "target_user_id": str(removed_user_id),
        },
    )


def _workflow_config_out(project: Project) -> ProjectWorkflowOut:
    rules = workflow_rules_from_raw(project.workflow_rules)
    return ProjectWorkflowOut(
        project_id=project.id,
        disabled_transitions=[
            WorkflowTransitionRule(from_status=source, to_status=target)
            for source, target in sorted(rules.disabled_transitions)
        ],
        required_reasons=[
            WorkflowTransitionRule(from_status=source, to_status=target)
            for source, target in sorted(rules.required_reasons)
        ],
        blocking_enabled=rules.blocking_enabled,
        cancellation_enabled=rules.cancellation_enabled,
        statuses=list(TICKET_STATUSES),
        transitions=[
            WorkflowTransitionRule(from_status=source, to_status=target)
            for source in TICKET_STATUSES
            for target in sorted(STATIC_TRANSITIONS.get(source, frozenset()))
        ],
    )


@router.get("/{project_id}/workflow", response_model=ProjectWorkflowOut)
async def get_project_workflow(
    project_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.PROJECT_READ)),
    db: AsyncSession = Depends(get_db),
) -> ProjectWorkflowOut:
    """Return the effective workflow configuration for a project."""
    project = (
        await db.execute(
            select(Project).where(
                Project.id == project_id,
                Project.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    return _workflow_config_out(project)


@router.put("/{project_id}/workflow", response_model=ProjectWorkflowOut)
async def update_project_workflow(
    project_id: uuid.UUID,
    payload: ProjectWorkflowUpdateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.PROJECT_UPDATE)),
    db: AsyncSession = Depends(get_db),
) -> ProjectWorkflowOut:
    """Update project workflow restrictions; transitions can only be narrowed."""
    _assert_org_active_for_project_write(ctx)

    if ctx.effective_role not in INTERNAL_AGENCY_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workflow configuration is managed by agency staff.",
        )

    project = (
        await db.execute(
            select(Project).where(
                Project.id == project_id,
                Project.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )

    previous_rules = workflow_rules_from_raw(project.workflow_rules)
    new_rules = WorkflowRules(
        disabled_transitions=frozenset(
            (rule.from_status, rule.to_status)
            for rule in payload.disabled_transitions
        ),
        required_reasons=frozenset(
            (rule.from_status, rule.to_status)
            for rule in payload.required_reasons
        ),
        blocking_enabled=payload.blocking_enabled,
        cancellation_enabled=payload.cancellation_enabled,
    )
    project.workflow_rules = serialize_workflow_rules(new_rules)
    await db.flush()

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="project.workflow_updated",
        entity_type="project",
        entity_id=project.id,
        metadata={
            "previous": serialize_workflow_rules(previous_rules),
            "new": serialize_workflow_rules(new_rules),
        },
    )

    return _workflow_config_out(project)
