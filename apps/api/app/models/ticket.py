"""Ticket ORM model for client feature requests, bugs, and maintenance work."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.organization import Organization
    from app.models.project import Project
    from app.models.ticket_attachment import TicketAttachment
    from app.models.ticket_comment import TicketComment
    from app.models.ticket_transition import TicketTransition
    from app.models.user import User


class Ticket(TimestampMixin, Base):
    """Engineering ticket scoped to an organization and project."""

    __tablename__ = "tickets"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "ticket_number",
            name="uq_tickets_org_ticket_number",
        ),
        UniqueConstraint(
            "organization_id",
            "id",
            name="uq_tickets_org_id",
        ),
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_tickets_org_project",
        ),
        Index("ix_tickets_org_status", "organization_id", "status"),
        Index("ix_tickets_project_status", "project_id", "status"),
        Index("ix_tickets_assigned_agent", "assigned_agent"),
        Index("ix_tickets_assignee_id", "assignee_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ticket_number: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    ticket_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="FEATURE",
        server_default=text("'FEATURE'"),
    )
    priority: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="MEDIUM",
        server_default=text("'MEDIUM'"),
    )
    status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="SUBMITTED",
        server_default=text("'SUBMITTED'"),
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    due_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    assigned_agent: Mapped[str | None] = mapped_column(String(64), nullable=True)
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    blocked_from_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    blocked_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    organization: Mapped[Organization] = relationship(
        "Organization",
        back_populates="tickets",
        overlaps="project,tickets",
    )
    project: Mapped[Project] = relationship(
        "Project",
        back_populates="tickets",
        foreign_keys="[Ticket.project_id]",
        overlaps="organization,tickets",
    )
    creator: Mapped[User] = relationship(
        "User",
        back_populates="created_tickets",
        foreign_keys="[Ticket.created_by]",
    )
    assignee: Mapped[User | None] = relationship(
        "User",
        foreign_keys="[Ticket.assignee_id]",
    )
    comments: Mapped[list[TicketComment]] = relationship(
        "TicketComment",
        back_populates="ticket",
        foreign_keys="[TicketComment.ticket_id]",
        overlaps="organization",
        cascade="all, delete-orphan",
    )
    attachments: Mapped[list[TicketAttachment]] = relationship(
        "TicketAttachment",
        back_populates="ticket",
        foreign_keys="[TicketAttachment.ticket_id]",
        overlaps="organization",
        cascade="all, delete-orphan",
    )
    transitions: Mapped[list[TicketTransition]] = relationship(
        "TicketTransition",
        back_populates="ticket",
        foreign_keys="[TicketTransition.ticket_id]",
        overlaps="organization,transitions",
        cascade="all, delete-orphan",
        order_by="TicketTransition.created_at",
    )
