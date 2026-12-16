"""extend_tickets_comments_attachments

Revision ID: 6004ecf39d0a
Revises: 4516bb559e23
Create Date: 2026-12-10 21:24:53.492047

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6004ecf39d0a'
down_revision: Union[str, Sequence[str], None] = '4516bb559e23'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('tickets', sa.Column('assignee_id', sa.UUID(), nullable=True))
    op.add_column('tickets', sa.Column('due_date', sa.DateTime(timezone=True), nullable=True))
    op.alter_column(
        'tickets',
        'ticket_type',
        existing_type=sa.VARCHAR(length=32),
        server_default=sa.text("'FEATURE'"),
        existing_nullable=False,
    )
    op.alter_column(
        'tickets',
        'priority',
        existing_type=sa.VARCHAR(length=32),
        server_default=sa.text("'MEDIUM'"),
        existing_nullable=False,
    )
    op.alter_column(
        'tickets',
        'status',
        existing_type=sa.VARCHAR(length=40),
        server_default=sa.text("'SUBMITTED'"),
        existing_nullable=False,
    )
    op.create_index('ix_tickets_assignee_id', 'tickets', ['assignee_id'], unique=False)
    op.create_unique_constraint('uq_tickets_org_id', 'tickets', ['organization_id', 'id'])
    op.create_foreign_key(
        op.f('fk_tickets_assignee_id_users'),
        'tickets',
        'users',
        ['assignee_id'],
        ['id'],
        ondelete='SET NULL',
    )

    op.create_table(
        'ticket_attachments',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('ticket_id', sa.UUID(), nullable=False),
        sa.Column('uploaded_by', sa.UUID(), nullable=True),
        sa.Column('filename', sa.String(length=255), nullable=False),
        sa.Column('content_type', sa.String(length=120), nullable=False),
        sa.Column('size_bytes', sa.BigInteger(), nullable=False),
        sa.Column('storage_key', sa.String(length=512), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['organization_id', 'ticket_id'],
            ['tickets.organization_id', 'tickets.id'],
            name='fk_ticket_attachments_org_ticket',
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['organization_id'],
            ['organizations.id'],
            name=op.f('fk_ticket_attachments_organization_id_organizations'),
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['ticket_id'],
            ['tickets.id'],
            name=op.f('fk_ticket_attachments_ticket_id_tickets'),
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['uploaded_by'],
            ['users.id'],
            name=op.f('fk_ticket_attachments_uploaded_by_users'),
            ondelete='SET NULL',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_ticket_attachments')),
    )
    op.create_index(op.f('ix_ticket_attachments_organization_id'), 'ticket_attachments', ['organization_id'], unique=False)
    op.create_index('ix_ticket_attachments_ticket_created', 'ticket_attachments', ['ticket_id', 'created_at'], unique=False)
    op.create_index(op.f('ix_ticket_attachments_ticket_id'), 'ticket_attachments', ['ticket_id'], unique=False)
    op.create_index(op.f('ix_ticket_attachments_uploaded_by'), 'ticket_attachments', ['uploaded_by'], unique=False)

    op.create_table(
        'ticket_comments',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('ticket_id', sa.UUID(), nullable=False),
        sa.Column('author_id', sa.UUID(), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['author_id'],
            ['users.id'],
            name=op.f('fk_ticket_comments_author_id_users'),
            ondelete='RESTRICT',
        ),
        sa.ForeignKeyConstraint(
            ['organization_id', 'ticket_id'],
            ['tickets.organization_id', 'tickets.id'],
            name='fk_ticket_comments_org_ticket',
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['organization_id'],
            ['organizations.id'],
            name=op.f('fk_ticket_comments_organization_id_organizations'),
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['ticket_id'],
            ['tickets.id'],
            name=op.f('fk_ticket_comments_ticket_id_tickets'),
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_ticket_comments')),
    )
    op.create_index(op.f('ix_ticket_comments_author_id'), 'ticket_comments', ['author_id'], unique=False)
    op.create_index(op.f('ix_ticket_comments_organization_id'), 'ticket_comments', ['organization_id'], unique=False)
    op.create_index('ix_ticket_comments_ticket_created', 'ticket_comments', ['ticket_id', 'created_at'], unique=False)
    op.create_index(op.f('ix_ticket_comments_ticket_id'), 'ticket_comments', ['ticket_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_ticket_comments_ticket_id'), table_name='ticket_comments')
    op.drop_index('ix_ticket_comments_ticket_created', table_name='ticket_comments')
    op.drop_index(op.f('ix_ticket_comments_organization_id'), table_name='ticket_comments')
    op.drop_index(op.f('ix_ticket_comments_author_id'), table_name='ticket_comments')
    op.drop_table('ticket_comments')
    op.drop_index(op.f('ix_ticket_attachments_uploaded_by'), table_name='ticket_attachments')
    op.drop_index(op.f('ix_ticket_attachments_ticket_id'), table_name='ticket_attachments')
    op.drop_index('ix_ticket_attachments_ticket_created', table_name='ticket_attachments')
    op.drop_index(op.f('ix_ticket_attachments_organization_id'), table_name='ticket_attachments')
    op.drop_table('ticket_attachments')
    op.drop_constraint(op.f('fk_tickets_assignee_id_users'), 'tickets', type_='foreignkey')
    op.drop_constraint('uq_tickets_org_id', 'tickets', type_='unique')
    op.drop_index('ix_tickets_assignee_id', table_name='tickets')
    op.alter_column(
        'tickets',
        'status',
        existing_type=sa.VARCHAR(length=40),
        server_default=sa.text("'open'::character varying"),
        existing_nullable=False,
    )
    op.alter_column(
        'tickets',
        'priority',
        existing_type=sa.VARCHAR(length=32),
        server_default=sa.text("'medium'::character varying"),
        existing_nullable=False,
    )
    op.alter_column(
        'tickets',
        'ticket_type',
        existing_type=sa.VARCHAR(length=32),
        server_default=sa.text("'feature'::character varying"),
        existing_nullable=False,
    )
    op.drop_column('tickets', 'due_date')
    op.drop_column('tickets', 'assignee_id')
