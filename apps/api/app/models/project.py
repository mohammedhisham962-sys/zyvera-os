"""Project ORM model scoped to an organization."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.organization import Organization
    from app.models.project_member import ProjectMember
    from app.models.ticket import Ticket
    from app.models.user import User


class Project(TimestampMixin, Base):
    """Client software project managed within an organization."""

    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_projects_org_name"),
        UniqueConstraint("organization_id", "project_key", name="uq_projects_org_key"),
        UniqueConstraint("organization_id", "id", name="uq_projects_org_id"),
        Index("ix_projects_org_status", "organization_id", "status"),
        Index("ix_projects_manager", "project_manager_id"),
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
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    project_key: Mapped[str] = mapped_column(String(24), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    repository_provider: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        default="github",
        server_default=text("'github'"),
    )
    repository_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    default_branch: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
        default="main",
        server_default=text("'main'"),
    )
    technology_stack: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    workflow_rules: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    project_manager_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )

    organization: Mapped[Organization] = relationship(
        "Organization",
        back_populates="projects",
    )
    project_manager: Mapped[User | None] = relationship(
        "User",
        foreign_keys="[Project.project_manager_id]",
    )
    members: Mapped[list[ProjectMember]] = relationship(
        "ProjectMember",
        back_populates="project",
        foreign_keys="[ProjectMember.project_id]",
        overlaps="organization",
        cascade="all, delete-orphan",
    )
    tickets: Mapped[list[Ticket]] = relationship(
        "Ticket",
        back_populates="project",
        foreign_keys="[Ticket.project_id]",
        overlaps="organization,tickets",
        cascade="all, delete-orphan",
    )
