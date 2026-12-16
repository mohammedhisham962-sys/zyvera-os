"""Organization-scoped and directory Ticket endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.api.deps import (
    AuthenticatedPrincipal,
    TenantContext,
    get_current_principal,
    require_org_permission,
    resolve_tenant_context,
)
from app.core.rbac import (
    CLIENT_ROLES,
    INTERNAL_AGENCY_ROLES,
    Permission,
    Role,
    parse_role,
)
from app.db.session import get_db, set_rls_bypass
from app.models.membership import Membership
from app.models.project import Project
from app.models.ticket import Ticket
from app.models.ticket_attachment import TicketAttachment
from app.models.ticket_comment import TicketComment
from app.models.ticket_transition import TicketTransition
from app.schemas.tenant import (
    TicketActivityOut,
    TicketAssignRequest,
    TicketAttachmentCreateRequest,
    TicketAttachmentOut,
    TicketClarificationCreateRequest,
    TicketClarificationResponseCreateRequest,
    TicketCommentCreateRequest,
    TicketCommentOut,
    TicketCreateRequest,
    TicketDetailOut,
    TicketInternalNoteCreateRequest,
    TicketOut,
    TicketPriorityUpdateRequest,
    TicketStatusUpdateRequest,
    TicketUpdateRequest,
)
from app.services.audit import record_audit_log
from app.services.ticket_workflow import (
    allowed_transitions_for,
    apply_transition,
)


router = APIRouter(prefix="/organizations/{org_id}/tickets", tags=["tickets"])
directory_router = APIRouter(prefix="/tickets", tags=["tickets"])

_INTERNAL_ROLE_VALUES = frozenset(role.value for role in INTERNAL_AGENCY_ROLES)


def _principal_role_for_org(
    principal: AuthenticatedPrincipal, organization_id: uuid.UUID
) -> Role | None:
    membership = principal.membership_for_org(organization_id)
    if membership is not None:
        return parse_role(membership.role)
    if principal.has_global_role(Role.SUPER_ADMIN):
        return Role.SUPER_ADMIN
    if principal.has_global_role(Role.ADMIN):
        return Role.ADMIN
    return None


def _assert_org_active_for_ticket_write(ctx: TenantContext) -> None:
    if ctx.organization.status == "suspended" and ctx.effective_role not in {
        Role.SUPER_ADMIN,
        Role.ADMIN,
    }:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization is currently suspended.",
        )


async def _next_ticket_number(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    project: Project,
    min_seq: int = 1,
) -> str:
    prefix = project.project_key or "ZYV"
    existing_numbers = (
        await db.execute(
            select(Ticket.ticket_number).where(
                Ticket.organization_id == organization_id,
                Ticket.ticket_number.like(f"{prefix}-%"),
            )
        )
    ).scalars().all()
    max_seq = 0
    prefix_dash = f"{prefix}-"
    for num in existing_numbers:
        if num.startswith(prefix_dash):
            suffix = num[len(prefix_dash) :]
            if suffix.isdigit():
                max_seq = max(max_seq, int(suffix))
    seq = max(max_seq + 1, min_seq)
    while True:
        candidate = f"{prefix}-{seq}"
        collision = (
            await db.execute(
                select(Ticket.id).where(
                    Ticket.organization_id == organization_id,
                    Ticket.ticket_number == candidate,
                )
            )
        ).scalar_one_or_none()
        if collision is None:
            return candidate
        seq += 1


async def _membership_roles_by_user(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    user_ids: set[uuid.UUID],
) -> dict[uuid.UUID, str]:
    if not user_ids:
        return {}
    rows = (
        await db.execute(
            select(Membership.user_id, Membership.role).where(
                Membership.organization_id == organization_id,
                Membership.user_id.in_(user_ids),
            )
        )
    ).all()
    return {user_id: role for user_id, role in rows}


def _is_internal_actor(
    actor_id: uuid.UUID | None,
    role_map: dict[uuid.UUID, str],
) -> bool:
    """Treat unknown authors in a client org as agency staff (fail closed)."""
    if actor_id is None:
        return True
    role = role_map.get(actor_id)
    return role is None or role in _INTERNAL_ROLE_VALUES


async def _membership_roles_by_org_user(
    db: AsyncSession,
    *,
    pairs: set[tuple[uuid.UUID, uuid.UUID]],
) -> dict[tuple[uuid.UUID, uuid.UUID], str]:
    """Resolve roles for (organization_id, user_id) pairs in one query."""
    if not pairs:
        return {}
    organization_ids = {organization_id for organization_id, _ in pairs}
    user_ids = {user_id for _, user_id in pairs}
    rows = (
        await db.execute(
            select(
                Membership.organization_id,
                Membership.user_id,
                Membership.role,
            ).where(
                Membership.organization_id.in_(organization_ids),
                Membership.user_id.in_(user_ids),
            )
        )
    ).all()
    return {
        (organization_id, user_id): role
        for organization_id, user_id, role in rows
    }


def _comment_out(
    comment: TicketComment,
    *,
    viewer_is_client: bool,
    author_roles: dict[uuid.UUID, str],
) -> TicketCommentOut:
    hide_author = viewer_is_client and _is_internal_actor(
        comment.author_id, author_roles
    )
    return TicketCommentOut(
        id=comment.id,
        organization_id=comment.organization_id,
        ticket_id=comment.ticket_id,
        author_id=None if hide_author else comment.author_id,
        author_name="Zyvera Team" if hide_author else comment.author.full_name,
        author_email=None if hide_author else comment.author.email,
        body=comment.body,
        visibility=comment.visibility,
        comment_type=comment.comment_type,
        created_at=comment.created_at,
        updated_at=comment.updated_at,
    )


def _build_ticket_out(
    ticket: Ticket,
    *,
    comment_count: int = 0,
    attachment_count: int = 0,
    viewer_is_client: bool = False,
    creator_is_internal: bool = False,
) -> TicketOut:
    return TicketOut(
        id=ticket.id,
        organization_id=ticket.organization_id,
        organization_name=ticket.organization.name if ticket.organization else None,
        project_id=ticket.project_id,
        project_name=ticket.project.name if ticket.project else None,
        project_key=ticket.project.project_key if ticket.project else None,
        ticket_number=ticket.ticket_number,
        title=ticket.title,
        description=ticket.description,
        ticket_type=ticket.ticket_type,
        priority=ticket.priority,
        status=ticket.status,
        created_by=ticket.created_by,
        creator_name=(
            "Zyvera Team"
            if creator_is_internal
            else (ticket.creator.full_name if ticket.creator else None)
        ),
        assignee_id=(
            None if viewer_is_client and ticket.assignee_id is not None
            else ticket.assignee_id
        ),
        assignee_name=(
            "Zyvera Team"
            if viewer_is_client and ticket.assignee is not None
            else (ticket.assignee.full_name if ticket.assignee else None)
        ),
        assignee_email=(
            None if viewer_is_client or ticket.assignee is None
            else ticket.assignee.email
        ),
        due_date=ticket.due_date,
        assigned_agent=None if viewer_is_client else ticket.assigned_agent,
        version=ticket.version,
        blocked_from_status=ticket.blocked_from_status,
        blocked_reason=ticket.blocked_reason,
        comment_count=comment_count,
        attachment_count=attachment_count,
        created_at=ticket.created_at,
        updated_at=ticket.updated_at,
    )


async def _fetch_ticket_detail(
    db: AsyncSession,
    *,
    ticket_id: uuid.UUID,
    organization_id: uuid.UUID,
    role: Role,
    permissions: frozenset[Permission],
    actor_user_id: uuid.UUID,
) -> TicketDetailOut:
    ticket = (
        await db.execute(
            select(Ticket)
            .options(
                joinedload(Ticket.organization),
                joinedload(Ticket.project),
                joinedload(Ticket.creator),
                joinedload(Ticket.assignee),
                joinedload(Ticket.comments).joinedload(TicketComment.author),
                joinedload(Ticket.attachments).joinedload(TicketAttachment.uploader),
            )
            .where(
                Ticket.id == ticket_id,
                Ticket.organization_id == organization_id,
            )
        )
    ).unique().scalar_one_or_none()

    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not found.",
        )

    viewer_is_client = role in CLIENT_ROLES
    visible_comments = sorted(
        (
            comment
            for comment in ticket.comments
            if not viewer_is_client or comment.visibility == "public"
        ),
        key=lambda item: item.created_at,
    )
    author_ids = {comment.author_id for comment in visible_comments}
    author_ids.add(ticket.created_by)
    author_ids.update(
        attachment.uploaded_by
        for attachment in ticket.attachments
        if attachment.uploaded_by is not None
    )
    author_roles = await _membership_roles_by_user(
        db,
        organization_id=organization_id,
        user_ids=author_ids,
    )

    comments_out = [
        _comment_out(
            comment,
            viewer_is_client=viewer_is_client,
            author_roles=author_roles,
        )
        for comment in visible_comments
    ]

    attachments_out = [
        TicketAttachmentOut(
            id=a.id,
            organization_id=a.organization_id,
            ticket_id=a.ticket_id,
            uploaded_by=(
                None
                if viewer_is_client
                and _is_internal_actor(a.uploaded_by, author_roles)
                else a.uploaded_by
            ),
            uploader_name=(
                "Zyvera Team"
                if viewer_is_client
                and a.uploaded_by is not None
                and _is_internal_actor(a.uploaded_by, author_roles)
                else (a.uploader.full_name if a.uploader else None)
            ),
            filename=a.filename,
            content_type=a.content_type,
            size_bytes=a.size_bytes,
            storage_key=a.storage_key,
            created_at=a.created_at,
        )
        for a in sorted(ticket.attachments, key=lambda item: item.created_at)
    ]

    summary = _build_ticket_out(
        ticket,
        comment_count=len(comments_out),
        attachment_count=len(attachments_out),
        viewer_is_client=viewer_is_client,
        creator_is_internal=(
            viewer_is_client
            and _is_internal_actor(ticket.created_by, author_roles)
        ),
    )
    return TicketDetailOut(
        **summary.model_dump(),
        comments=comments_out,
        attachments=attachments_out,
        allowed_transitions=allowed_transitions_for(
            role=role,
            permissions=permissions,
            actor_user_id=actor_user_id,
            ticket=ticket,
            project=ticket.project,
        ),
    )


async def _query_tickets_list(
    db: AsyncSession,
    *,
    principal: AuthenticatedPrincipal,
    organization_ids: list[uuid.UUID] | None,
    project_id: uuid.UUID | None,
    search: str | None,
    status_filter: str | None,
    priority_filter: str | None,
    ticket_type_filter: str | None,
    role: Role | None = None,
) -> list[TicketOut]:
    comment_counts = (
        select(
            TicketComment.ticket_id.label("t_id"),
            func.count(TicketComment.id).label("c_count"),
        )
        .group_by(TicketComment.ticket_id)
        .subquery()
    )
    attachment_counts = (
        select(
            TicketAttachment.ticket_id.label("t_id"),
            func.count(TicketAttachment.id).label("a_count"),
        )
        .group_by(TicketAttachment.ticket_id)
        .subquery()
    )

    stmt = (
        select(
            Ticket,
            func.coalesce(comment_counts.c.c_count, 0).label("c_count"),
            func.coalesce(attachment_counts.c.a_count, 0).label("a_count"),
        )
        .options(
            joinedload(Ticket.organization),
            joinedload(Ticket.project),
            joinedload(Ticket.creator),
            joinedload(Ticket.assignee),
        )
        .outerjoin(comment_counts, Ticket.id == comment_counts.c.t_id)
        .outerjoin(attachment_counts, Ticket.id == attachment_counts.c.t_id)
        .order_by(Ticket.created_at.desc())
    )

    if organization_ids is not None:
        if not organization_ids:
            return []
        stmt = stmt.where(Ticket.organization_id.in_(organization_ids))

    if project_id is not None:
        stmt = stmt.where(Ticket.project_id == project_id)

    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Ticket.ticket_number.ilike(term),
                Ticket.title.ilike(term),
                Ticket.description.ilike(term),
            )
        )

    if status_filter:
        stmt = stmt.where(Ticket.status == status_filter)
    if priority_filter:
        stmt = stmt.where(Ticket.priority == priority_filter)
    if ticket_type_filter:
        stmt = stmt.where(Ticket.ticket_type == ticket_type_filter)

    rows = (await db.execute(stmt)).unique().all()
    resolved: list[tuple[Ticket, int, int, Role | None]] = []
    creator_pairs: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for ticket, c_count, a_count in rows:
        ticket_role = role or _principal_role_for_org(
            principal, ticket.organization_id
        )
        resolved.append((ticket, int(c_count), int(a_count), ticket_role))
        if ticket_role in CLIENT_ROLES:
            creator_pairs.add((ticket.organization_id, ticket.created_by))

    creator_roles = await _membership_roles_by_org_user(db, pairs=creator_pairs)
    results: list[TicketOut] = []
    for ticket, c_count, a_count, ticket_role in resolved:
        viewer_is_client = ticket_role in CLIENT_ROLES
        creator_role = creator_roles.get(
            (ticket.organization_id, ticket.created_by)
        )
        results.append(
            _build_ticket_out(
                ticket,
                comment_count=c_count,
                attachment_count=a_count,
                viewer_is_client=viewer_is_client,
                creator_is_internal=(
                    viewer_is_client
                    and (
                        creator_role is None
                        or creator_role in _INTERNAL_ROLE_VALUES
                    )
                ),
            )
        )
    return results


@directory_router.get("", response_model=list[TicketOut])
async def list_authorized_tickets(
    organization_id: uuid.UUID | None = Query(default=None),
    project_id: uuid.UUID | None = Query(default=None),
    search: str | None = Query(default=None, max_length=120),
    status_filter: str | None = Query(default=None, alias="status"),
    priority: str | None = Query(default=None),
    ticket_type: str | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> list[TicketOut]:
    """List tickets across authorized organizations with search and filters."""
    is_agency_admin = principal.has_global_role(Role.SUPER_ADMIN) or principal.has_global_role(Role.ADMIN)

    if project_id is not None:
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
            required_permission=Permission.TICKET_READ,
        )
        if organization_id is not None and organization_id != project_row.organization_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Project not found in the requested organization.",
            )
        org_scope: list[uuid.UUID] | None = [project_row.organization_id]
    elif organization_id is not None:
        await resolve_tenant_context(
            org_id=organization_id,
            principal=principal,
            db=db,
            required_permission=Permission.TICKET_READ,
        )
        org_scope = [organization_id]
    elif is_agency_admin:
        await set_rls_bypass(db, True)
        org_scope = None
    else:
        await set_rls_bypass(db, True)
        org_scope = [m.organization_id for m in principal.memberships]

    return await _query_tickets_list(
        db,
        principal=principal,
        organization_ids=org_scope,
        project_id=project_id,
        search=search,
        status_filter=status_filter,
        priority_filter=priority,
        ticket_type_filter=ticket_type,
    )


@directory_router.get("/{ticket_id}", response_model=TicketDetailOut)
async def get_authorized_ticket_by_id(
    ticket_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> TicketDetailOut:
    """Retrieve ticket detail by ID after enforcing organization tenant authorization."""
    await set_rls_bypass(db, True)
    ticket_row = (
        await db.execute(select(Ticket).where(Ticket.id == ticket_id))
    ).scalar_one_or_none()
    if ticket_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not found.",
        )

    ctx = await resolve_tenant_context(
        org_id=ticket_row.organization_id,
        principal=principal,
        db=db,
        required_permission=Permission.TICKET_READ,
    )
    return await _fetch_ticket_detail(
        db,
        ticket_id=ticket_id,
        organization_id=ctx.organization.id,
        role=ctx.effective_role,
        permissions=ctx.permissions,
        actor_user_id=ctx.principal.user.id,
    )


@router.post(
    "",
    response_model=TicketOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_ticket(
    payload: TicketCreateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_CREATE)),
    db: AsyncSession = Depends(get_db),
) -> TicketOut:
    """Submit a ticket inside an authorized active organization project."""
    _assert_org_active_for_ticket_write(ctx)

    project = (
        await db.execute(
            select(Project).where(
                Project.id == payload.project_id,
                Project.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found in this organization.",
        )
    if project.status != "active":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot submit tickets to an archived project.",
        )

    if payload.ticket_number:
        existing_ticket = (
            await db.execute(
                select(Ticket).where(
                    Ticket.organization_id == ctx.organization.id,
                    Ticket.ticket_number == payload.ticket_number,
                )
            )
        ).scalar_one_or_none()
        if existing_ticket is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A ticket with this ticket_number already exists in this organization.",
            )
        ticket = Ticket(
            organization_id=ctx.organization.id,
            project_id=project.id,
            ticket_number=payload.ticket_number,
            title=payload.title,
            description=payload.description,
            ticket_type=payload.ticket_type,
            priority=payload.priority,
            status="SUBMITTED",
            created_by=ctx.principal.user.id,
            due_date=payload.due_date,
        )
        try:
            async with db.begin_nested():
                db.add(ticket)
                await db.flush()
        except IntegrityError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A ticket with this ticket_number already exists in this organization.",
            ) from exc
    else:
        ticket: Ticket | None = None
        min_seq = 1
        for attempt in range(5):
            ticket_number = await _next_ticket_number(
                db,
                organization_id=ctx.organization.id,
                project=project,
                min_seq=min_seq,
            )
            candidate = Ticket(
                organization_id=ctx.organization.id,
                project_id=project.id,
                ticket_number=ticket_number,
                title=payload.title,
                description=payload.description,
                ticket_type=payload.ticket_type,
                priority=payload.priority,
                status="SUBMITTED",
                created_by=ctx.principal.user.id,
                due_date=payload.due_date,
            )
            try:
                async with db.begin_nested():
                    db.add(candidate)
                    await db.flush()
                ticket = candidate
                break
            except IntegrityError:
                if attempt == 4:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Concurrent ticket number conflict. Please retry.",
                    )
                suffix = ticket_number.rsplit("-", 1)[-1]
                min_seq = (int(suffix) + 1) if suffix.isdigit() else min_seq + 1
        assert ticket is not None

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="ticket.created",
        entity_type="ticket",
        entity_id=ticket.id,
        metadata={
            "ticket_number": ticket.ticket_number,
            "project_id": str(project.id),
            "ticket_type": ticket.ticket_type,
            "priority": ticket.priority,
        },
    )

    detail = await _fetch_ticket_detail(
        db,
        ticket_id=ticket.id,
        organization_id=ctx.organization.id,
        role=ctx.effective_role,
        permissions=ctx.permissions,
        actor_user_id=ctx.principal.user.id,
    )
    return TicketOut(**detail.model_dump(exclude={"comments", "attachments", "allowed_transitions"}))


@router.get("", response_model=list[TicketOut])
async def list_tickets(
    project_id: uuid.UUID | None = Query(default=None),
    search: str | None = Query(default=None, max_length=120),
    status_filter: str | None = Query(default=None, alias="status"),
    priority: str | None = Query(default=None),
    ticket_type: str | None = Query(default=None),
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> list[TicketOut]:
    """List tickets belonging exclusively to `ctx.organization.id`."""
    if project_id is not None:
        proj = (
            await db.execute(
                select(Project.id).where(
                    Project.id == project_id,
                    Project.organization_id == ctx.organization.id,
                )
            )
        ).scalar_one_or_none()
        if proj is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Project not found in this organization.",
            )

    return await _query_tickets_list(
        db,
        principal=ctx.principal,
        organization_ids=[ctx.organization.id],
        project_id=project_id,
        search=search,
        status_filter=status_filter,
        priority_filter=priority,
        ticket_type_filter=ticket_type,
        role=ctx.effective_role,
    )


@router.get("/{ticket_id}", response_model=TicketDetailOut)
async def get_ticket(
    ticket_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> TicketDetailOut:
    """Fetch a single ticket strictly scoped to `ctx.organization.id`."""
    return await _fetch_ticket_detail(
        db,
        ticket_id=ticket_id,
        organization_id=ctx.organization.id,
        role=ctx.effective_role,
        permissions=ctx.permissions,
        actor_user_id=ctx.principal.user.id,
    )


@router.patch("/{ticket_id}", response_model=TicketDetailOut)
async def update_ticket(
    ticket_id: uuid.UUID,
    payload: TicketUpdateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> TicketDetailOut:
    """Update ticket metadata enforcing manager/client-intake permissions."""
    _assert_org_active_for_ticket_write(ctx)

    ticket = (
        await db.execute(
            select(Ticket).where(
                Ticket.id == ticket_id,
                Ticket.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not found.",
        )

    can_edit = Permission.TICKET_MANAGE in ctx.permissions or (
        ctx.effective_role in {Role.CLIENT_ADMIN, Role.CLIENT_MEMBER}
        and (ctx.effective_role == Role.CLIENT_ADMIN or ticket.created_by == ctx.principal.user.id)
        and ticket.status in {"SUBMITTED", "AWAITING_CLARIFICATION"}
    )
    if not can_edit:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to edit this ticket.",
        )

    fields_set = payload.model_fields_set
    updated_fields: list[str] = []
    if "title" in fields_set and payload.title is not None:
        ticket.title = payload.title
        updated_fields.append("title")
    if "description" in fields_set and payload.description is not None:
        ticket.description = payload.description
        updated_fields.append("description")
    if "ticket_type" in fields_set and payload.ticket_type is not None:
        ticket.ticket_type = payload.ticket_type
        updated_fields.append("ticket_type")
    if "due_date" in fields_set:
        ticket.due_date = payload.due_date
        updated_fields.append("due_date")

    await db.flush()
    await db.refresh(ticket)

    if updated_fields:
        await record_audit_log(
            db,
            organization_id=ctx.organization.id,
            actor_user_id=ctx.principal.user.id,
            action="ticket.updated",
            entity_type="ticket",
            entity_id=ticket.id,
            metadata={"updated_fields": sorted(updated_fields)},
        )

    return await _fetch_ticket_detail(
        db,
        ticket_id=ticket.id,
        organization_id=ctx.organization.id,
        role=ctx.effective_role,
        permissions=ctx.permissions,
        actor_user_id=ctx.principal.user.id,
    )


@router.patch("/{ticket_id}/priority", response_model=TicketDetailOut)
async def update_ticket_priority(
    ticket_id: uuid.UUID,
    payload: TicketPriorityUpdateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> TicketDetailOut:
    """Change ticket priority (authorized agency managers or CLIENT_ADMIN)."""
    _assert_org_active_for_ticket_write(ctx)

    if (
        Permission.TICKET_MANAGE not in ctx.permissions
        and ctx.effective_role != Role.CLIENT_ADMIN
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to change ticket priority.",
        )

    ticket = (
        await db.execute(
            select(Ticket).where(
                Ticket.id == ticket_id,
                Ticket.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not found.",
        )

    previous_priority = ticket.priority
    ticket.priority = payload.priority
    await db.flush()
    await db.refresh(ticket)

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="ticket.priority_updated",
        entity_type="ticket",
        entity_id=ticket.id,
        metadata={"previous_priority": previous_priority, "new_priority": payload.priority},
    )

    return await _fetch_ticket_detail(
        db,
        ticket_id=ticket.id,
        organization_id=ctx.organization.id,
        role=ctx.effective_role,
        permissions=ctx.permissions,
        actor_user_id=ctx.principal.user.id,
    )


@router.patch("/{ticket_id}/status", response_model=TicketDetailOut)
async def update_ticket_status(
    ticket_id: uuid.UUID,
    payload: TicketStatusUpdateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> TicketDetailOut:
    """Transition a ticket through the centralized workflow engine."""
    _assert_org_active_for_ticket_write(ctx)

    ticket = (
        await db.execute(
            select(Ticket)
            .where(
                Ticket.id == ticket_id,
                Ticket.organization_id == ctx.organization.id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not found.",
        )

    project = (
        await db.execute(
            select(Project).where(
                Project.id == ticket.project_id,
                Project.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()

    await apply_transition(
        db,
        ticket=ticket,
        project=project,
        actor_user_id=ctx.principal.user.id,
        role=ctx.effective_role,
        permissions=ctx.permissions,
        target_status=payload.status,
        reason=payload.reason,
        expected_version=payload.expected_version,
    )

    return await _fetch_ticket_detail(
        db,
        ticket_id=ticket.id,
        organization_id=ctx.organization.id,
        role=ctx.effective_role,
        permissions=ctx.permissions,
        actor_user_id=ctx.principal.user.id,
    )


@router.patch("/{ticket_id}/assign", response_model=TicketDetailOut)
async def assign_ticket(
    ticket_id: uuid.UUID,
    payload: TicketAssignRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> TicketDetailOut:
    """Assign or unassign a ticket owner with strict tenant and role safeguards."""
    _assert_org_active_for_ticket_write(ctx)

    if (
        Permission.TICKET_MANAGE not in ctx.permissions
        and ctx.effective_role != Role.CLIENT_ADMIN
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to assign tickets.",
        )

    ticket = (
        await db.execute(
            select(Ticket).where(
                Ticket.id == ticket_id,
                Ticket.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not found.",
        )

    if payload.assignee_id is not None:
        membership = (
            await db.execute(
                select(Membership)
                .options(joinedload(Membership.user))
                .where(
                    Membership.organization_id == ctx.organization.id,
                    Membership.user_id == payload.assignee_id,
                )
            )
        ).scalar_one_or_none()
        if membership is None or not membership.user.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Assignee must be an active member of this organization.",
            )

        target_role = parse_role(membership.role)
        if (
            ctx.effective_role == Role.CLIENT_ADMIN
            and target_role in INTERNAL_AGENCY_ROLES
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Client administrators cannot assign internal agency roles.",
            )

    previous_assignee = ticket.assignee_id
    ticket.assignee_id = payload.assignee_id
    await db.flush()
    await db.refresh(ticket)

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="ticket.assigned",
        entity_type="ticket",
        entity_id=ticket.id,
        metadata={
            "previous_assignee_id": str(previous_assignee) if previous_assignee else None,
            "new_assignee_id": str(payload.assignee_id) if payload.assignee_id else None,
        },
    )

    return await _fetch_ticket_detail(
        db,
        ticket_id=ticket.id,
        organization_id=ctx.organization.id,
        role=ctx.effective_role,
        permissions=ctx.permissions,
        actor_user_id=ctx.principal.user.id,
    )


@router.get("/{ticket_id}/comments", response_model=list[TicketCommentOut])
async def list_ticket_comments(
    ticket_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> list[TicketCommentOut]:
    """List comments on a ticket scoped to `ctx.organization.id`."""
    detail = await _fetch_ticket_detail(
        db,
        ticket_id=ticket_id,
        organization_id=ctx.organization.id,
        role=ctx.effective_role,
        permissions=ctx.permissions,
        actor_user_id=ctx.principal.user.id,
    )
    return detail.comments


@router.post(
    "/{ticket_id}/comments",
    response_model=TicketCommentOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_ticket_comment(
    ticket_id: uuid.UUID,
    payload: TicketCommentCreateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> TicketCommentOut:
    """Add a sanitized comment; internal notes are restricted to agency staff."""
    _assert_org_active_for_ticket_write(ctx)

    is_internal = ctx.effective_role in INTERNAL_AGENCY_ROLES
    if payload.visibility == "internal" and not is_internal:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Client roles cannot create internal notes.",
        )

    ticket = (
        await db.execute(
            select(Ticket).where(
                Ticket.id == ticket_id,
                Ticket.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not found.",
        )

    visibility = payload.visibility if is_internal else "public"
    comment = TicketComment(
        organization_id=ctx.organization.id,
        ticket_id=ticket.id,
        author_id=ctx.principal.user.id,
        body=payload.body,
        visibility=visibility,
        comment_type="INTERNAL_NOTE" if visibility == "internal" else "COMMENT",
    )
    db.add(comment)
    await db.flush()
    await db.refresh(comment)

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action=(
            "ticket.internal_note_added"
            if visibility == "internal"
            else "ticket.comment_added"
        ),
        entity_type="ticket_comment",
        entity_id=comment.id,
        metadata={"ticket_id": str(ticket.id), "visibility": visibility},
    )

    return TicketCommentOut(
        id=comment.id,
        organization_id=comment.organization_id,
        ticket_id=comment.ticket_id,
        author_id=comment.author_id,
        author_name=ctx.principal.user.full_name,
        author_email=ctx.principal.user.email,
        body=comment.body,
        visibility=comment.visibility,
        comment_type=comment.comment_type,
        created_at=comment.created_at,
        updated_at=comment.updated_at,
    )


async def _load_ticket_for_workflow(
    db: AsyncSession,
    *,
    ticket_id: uuid.UUID,
    organization_id: uuid.UUID,
    lock: bool = False,
) -> tuple[Ticket, Project | None]:
    stmt = select(Ticket).where(
        Ticket.id == ticket_id,
        Ticket.organization_id == organization_id,
    )
    if lock:
        stmt = stmt.with_for_update()
    ticket = (await db.execute(stmt)).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not found.",
        )
    project = (
        await db.execute(
            select(Project).where(
                Project.id == ticket.project_id,
                Project.organization_id == organization_id,
            )
        )
    ).scalar_one_or_none()
    return ticket, project


@router.post(
    "/{ticket_id}/clarifications",
    response_model=TicketDetailOut,
    status_code=status.HTTP_201_CREATED,
)
async def request_ticket_clarification(
    ticket_id: uuid.UUID,
    payload: TicketClarificationCreateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> TicketDetailOut:
    """Ask the client a clarification question and move TRIAGE to clarification."""
    _assert_org_active_for_ticket_write(ctx)

    if ctx.effective_role not in INTERNAL_AGENCY_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only agency staff can request ticket clarification.",
        )

    ticket, project = await _load_ticket_for_workflow(
        db,
        ticket_id=ticket_id,
        organization_id=ctx.organization.id,
        lock=True,
    )
    if ticket.status != "TRIAGE":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Clarification can only be requested while the ticket is in TRIAGE.",
        )

    await apply_transition(
        db,
        ticket=ticket,
        project=project,
        actor_user_id=ctx.principal.user.id,
        role=ctx.effective_role,
        permissions=ctx.permissions,
        target_status="AWAITING_CLARIFICATION",
        reason=payload.question,
        expected_version=payload.expected_version,
    )

    comment = TicketComment(
        organization_id=ctx.organization.id,
        ticket_id=ticket.id,
        author_id=ctx.principal.user.id,
        body=payload.question,
        visibility="public",
        comment_type="CLARIFICATION_REQUEST",
    )
    db.add(comment)
    await db.flush()
    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="ticket.clarification_requested",
        entity_type="ticket",
        entity_id=ticket.id,
        metadata={
            "clarification_comment_id": str(comment.id),
            "question": payload.question,
        },
    )

    return await _fetch_ticket_detail(
        db,
        ticket_id=ticket.id,
        organization_id=ctx.organization.id,
        role=ctx.effective_role,
        permissions=ctx.permissions,
        actor_user_id=ctx.principal.user.id,
    )


@router.post(
    "/{ticket_id}/clarifications/respond",
    response_model=TicketDetailOut,
    status_code=status.HTTP_201_CREATED,
)
async def respond_to_ticket_clarification(
    ticket_id: uuid.UUID,
    payload: TicketClarificationResponseCreateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> TicketDetailOut:
    """Client response to a clarification request; returns the ticket to TRIAGE."""
    _assert_org_active_for_ticket_write(ctx)

    if ctx.effective_role not in CLIENT_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only client roles can respond to clarifications.",
        )

    ticket, project = await _load_ticket_for_workflow(
        db,
        ticket_id=ticket_id,
        organization_id=ctx.organization.id,
        lock=True,
    )
    if ticket.status != "AWAITING_CLARIFICATION":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This ticket is not awaiting clarification.",
        )
    if (
        ctx.effective_role == Role.CLIENT_MEMBER
        and ticket.created_by != ctx.principal.user.id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Client members can only respond to their own tickets.",
        )

    if payload.clarification_id is not None:
        clarification_id = (
            await db.execute(
                select(TicketComment.id).where(
                    TicketComment.id == payload.clarification_id,
                    TicketComment.organization_id == ctx.organization.id,
                    TicketComment.ticket_id == ticket.id,
                    TicketComment.comment_type == "CLARIFICATION_REQUEST",
                )
            )
        ).scalar_one_or_none()
        if clarification_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Clarification request not found on this ticket.",
            )

    await apply_transition(
        db,
        ticket=ticket,
        project=project,
        actor_user_id=ctx.principal.user.id,
        role=ctx.effective_role,
        permissions=ctx.permissions,
        target_status="TRIAGE",
        reason=payload.response,
        expected_version=payload.expected_version,
    )

    comment = TicketComment(
        organization_id=ctx.organization.id,
        ticket_id=ticket.id,
        author_id=ctx.principal.user.id,
        body=payload.response,
        visibility="public",
        comment_type="CLARIFICATION_RESPONSE",
    )
    db.add(comment)
    await db.flush()
    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="ticket.clarification_responded",
        entity_type="ticket",
        entity_id=ticket.id,
        metadata={
            "clarification_comment_id": str(comment.id),
            "clarification_request_id": (
                str(payload.clarification_id)
                if payload.clarification_id is not None
                else None
            ),
        },
    )

    return await _fetch_ticket_detail(
        db,
        ticket_id=ticket.id,
        organization_id=ctx.organization.id,
        role=ctx.effective_role,
        permissions=ctx.permissions,
        actor_user_id=ctx.principal.user.id,
    )


@router.get("/{ticket_id}/notes", response_model=list[TicketCommentOut])
async def list_internal_notes(
    ticket_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> list[TicketCommentOut]:
    """List internal agency-only notes. Never available to client roles."""
    if ctx.effective_role not in INTERNAL_AGENCY_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Internal notes are restricted to agency staff.",
        )

    ticket = (
        await db.execute(
            select(Ticket.id).where(
                Ticket.id == ticket_id,
                Ticket.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not found.",
        )

    notes = (
        (
            await db.execute(
                select(TicketComment)
                .options(joinedload(TicketComment.author))
                .where(
                    TicketComment.organization_id == ctx.organization.id,
                    TicketComment.ticket_id == ticket_id,
                    TicketComment.visibility == "internal",
                )
                .order_by(TicketComment.created_at)
            )
        )
        .scalars()
        .all()
    )
    return [
        _comment_out(note, viewer_is_client=False, author_roles={})
        for note in notes
    ]


@router.post(
    "/{ticket_id}/notes",
    response_model=TicketCommentOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_internal_note(
    ticket_id: uuid.UUID,
    payload: TicketInternalNoteCreateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> TicketCommentOut:
    """Create an agency-only internal note hidden from client responses."""
    _assert_org_active_for_ticket_write(ctx)

    if ctx.effective_role not in INTERNAL_AGENCY_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Internal notes are restricted to agency staff.",
        )

    ticket = (
        await db.execute(
            select(Ticket.id).where(
                Ticket.id == ticket_id,
                Ticket.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not found.",
        )

    note = TicketComment(
        organization_id=ctx.organization.id,
        ticket_id=ticket_id,
        author_id=ctx.principal.user.id,
        body=payload.body,
        visibility="internal",
        comment_type="INTERNAL_NOTE",
    )
    db.add(note)
    await db.flush()
    await db.refresh(note)

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="ticket.internal_note_added",
        entity_type="ticket_comment",
        entity_id=note.id,
        metadata={"ticket_id": str(ticket_id), "visibility": "internal"},
    )

    return TicketCommentOut(
        id=note.id,
        organization_id=note.organization_id,
        ticket_id=note.ticket_id,
        author_id=note.author_id,
        author_name=ctx.principal.user.full_name,
        author_email=ctx.principal.user.email,
        body=note.body,
        visibility=note.visibility,
        comment_type=note.comment_type,
        created_at=note.created_at,
        updated_at=note.updated_at,
    )


@router.get("/{ticket_id}/activity", response_model=list[TicketActivityOut])
async def get_ticket_activity(
    ticket_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> list[TicketActivityOut]:
    """Return a unified activity timeline, filtered for client visibility."""
    ticket = (
        await db.execute(
            select(Ticket)
            .options(
                joinedload(Ticket.comments).joinedload(TicketComment.author),
                joinedload(Ticket.attachments).joinedload(TicketAttachment.uploader),
            )
            .where(
                Ticket.id == ticket_id,
                Ticket.organization_id == ctx.organization.id,
            )
        )
    ).unique().scalar_one_or_none()
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not found.",
        )

    viewer_is_client = ctx.effective_role in CLIENT_ROLES
    transitions = (
        (
            await db.execute(
                select(TicketTransition)
                .options(joinedload(TicketTransition.actor))
                .where(
                    TicketTransition.organization_id == ctx.organization.id,
                    TicketTransition.ticket_id == ticket.id,
                )
                .order_by(TicketTransition.created_at)
            )
        )
        .scalars()
        .all()
    )

    visible_comments = [
        comment
        for comment in ticket.comments
        if not viewer_is_client or comment.visibility == "public"
    ]
    actor_ids = {comment.author_id for comment in visible_comments}
    actor_ids.update(
        transition.actor_user_id
        for transition in transitions
        if transition.actor_user_id is not None
    )
    actor_ids.update(
        attachment.uploaded_by
        for attachment in ticket.attachments
        if attachment.uploaded_by is not None
    )
    actor_roles = await _membership_roles_by_user(
        db,
        organization_id=ctx.organization.id,
        user_ids=actor_ids,
    )

    events: list[TicketActivityOut] = []
    for transition in transitions:
        hide_actor = viewer_is_client and _is_internal_actor(
            transition.actor_user_id, actor_roles
        )
        events.append(
            TicketActivityOut(
                id=transition.id,
                kind="status_transition",
                created_at=transition.created_at,
                actor_id=None if hide_actor else transition.actor_user_id,
                actor_name=(
                    "Zyvera Team"
                    if hide_actor
                    else (transition.actor.full_name if transition.actor else None)
                ),
                actor_email=(
                    None
                    if hide_actor or transition.actor is None
                    else transition.actor.email
                ),
                from_status=transition.from_status,
                to_status=transition.to_status,
                reason=transition.reason,
            )
        )

    for comment in visible_comments:
        hide_actor = viewer_is_client and _is_internal_actor(
            comment.author_id, actor_roles
        )
        kind: str = {
            "CLARIFICATION_REQUEST": "clarification_request",
            "CLARIFICATION_RESPONSE": "clarification_response",
            "INTERNAL_NOTE": "internal_note",
        }.get(comment.comment_type, "comment")
        events.append(
            TicketActivityOut(
                id=comment.id,
                kind=kind,  # type: ignore[arg-type]
                created_at=comment.created_at,
                actor_id=None if hide_actor else comment.author_id,
                actor_name=(
                    "Zyvera Team" if hide_actor else comment.author.full_name
                ),
                actor_email=(
                    None if hide_actor else comment.author.email
                ),
                body=comment.body,
                visibility=comment.visibility,
            )
        )

    for attachment in ticket.attachments:
        hide_actor = viewer_is_client and _is_internal_actor(
            attachment.uploaded_by, actor_roles
        )
        events.append(
            TicketActivityOut(
                id=attachment.id,
                kind="attachment",
                created_at=attachment.created_at,
                actor_id=None if hide_actor else attachment.uploaded_by,
                actor_name=(
                    "Zyvera Team"
                    if hide_actor
                    else (
                        attachment.uploader.full_name
                        if attachment.uploader
                        else None
                    )
                ),
                actor_email=(
                    None
                    if hide_actor
                    else (
                        attachment.uploader.email
                        if attachment.uploader
                        else None
                    )
                ),
                filename=attachment.filename,
                content_type=attachment.content_type,
                size_bytes=attachment.size_bytes,
            )
        )

    events.sort(key=lambda event: event.created_at)
    return events


@router.get("/{ticket_id}/attachments", response_model=list[TicketAttachmentOut])
async def list_ticket_attachments(
    ticket_id: uuid.UUID,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> list[TicketAttachmentOut]:
    """List validated attachment metadata for a ticket."""
    detail = await _fetch_ticket_detail(
        db,
        ticket_id=ticket_id,
        organization_id=ctx.organization.id,
        role=ctx.effective_role,
        permissions=ctx.permissions,
        actor_user_id=ctx.principal.user.id,
    )
    return detail.attachments


@router.post(
    "/{ticket_id}/attachments",
    response_model=TicketAttachmentOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_ticket_attachment_metadata(
    ticket_id: uuid.UUID,
    payload: TicketAttachmentCreateRequest,
    ctx: TenantContext = Depends(require_org_permission(Permission.TICKET_READ)),
    db: AsyncSession = Depends(get_db),
) -> TicketAttachmentOut:
    """Attach validated file metadata to a ticket (no binary upload)."""
    _assert_org_active_for_ticket_write(ctx)

    ticket = (
        await db.execute(
            select(Ticket).where(
                Ticket.id == ticket_id,
                Ticket.organization_id == ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not found.",
        )

    attachment = TicketAttachment(
        organization_id=ctx.organization.id,
        ticket_id=ticket.id,
        uploaded_by=ctx.principal.user.id,
        filename=payload.filename,
        content_type=payload.content_type,
        size_bytes=payload.size_bytes,
        storage_key=payload.storage_key,
    )
    db.add(attachment)
    await db.flush()
    await db.refresh(attachment)

    await record_audit_log(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.principal.user.id,
        action="ticket.attachment_added",
        entity_type="ticket_attachment",
        entity_id=attachment.id,
        metadata={
            "ticket_id": str(ticket.id),
            "filename": attachment.filename,
            "content_type": attachment.content_type,
            "size_bytes": attachment.size_bytes,
        },
    )

    return TicketAttachmentOut(
        id=attachment.id,
        organization_id=attachment.organization_id,
        ticket_id=attachment.ticket_id,
        uploaded_by=attachment.uploaded_by,
        uploader_name=ctx.principal.user.full_name,
        filename=attachment.filename,
        content_type=attachment.content_type,
        size_bytes=attachment.size_bytes,
        storage_key=attachment.storage_key,
        created_at=attachment.created_at,
    )
