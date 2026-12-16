"""ticket workflow engine

Revision ID: b81d4f7a2c93
Revises: 6004ecf39d0a
Create Date: 2026-12-10 23:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'b81d4f7a2c93'
down_revision: Union[str, Sequence[str], None] = '6004ecf39d0a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add workflow state, concurrency, notes, project rules, and transition audit."""
    op.add_column(
        'tickets',
        sa.Column('version', sa.Integer(), server_default=sa.text('1'), nullable=False),
    )
    op.add_column(
        'tickets',
        sa.Column('blocked_from_status', sa.String(length=40), nullable=True),
    )
    op.add_column('tickets', sa.Column('blocked_reason', sa.Text(), nullable=True))

    op.add_column(
        'ticket_comments',
        sa.Column(
            'visibility',
            sa.String(length=16),
            server_default=sa.text("'public'"),
            nullable=False,
        ),
    )
    op.add_column(
        'ticket_comments',
        sa.Column(
            'comment_type',
            sa.String(length=32),
            server_default=sa.text("'COMMENT'"),
            nullable=False,
        ),
    )

    op.add_column(
        'projects',
        sa.Column(
            'workflow_rules',
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )

    op.create_table(
        'ticket_status_transitions',
        sa.Column(
            'id',
            sa.UUID(),
            server_default=sa.text('gen_random_uuid()'),
            nullable=False,
        ),
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('ticket_id', sa.UUID(), nullable=False),
        sa.Column('actor_user_id', sa.UUID(), nullable=True),
        sa.Column('from_status', sa.String(length=40), nullable=True),
        sa.Column('to_status', sa.String(length=40), nullable=False),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ['actor_user_id'],
            ['users.id'],
            name=op.f('fk_ticket_status_transitions_actor_user_id_users'),
            ondelete='SET NULL',
        ),
        sa.ForeignKeyConstraint(
            ['organization_id', 'ticket_id'],
            ['tickets.organization_id', 'tickets.id'],
            name='fk_ticket_transitions_org_ticket',
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['organization_id'],
            ['organizations.id'],
            name=op.f('fk_ticket_status_transitions_organization_id_organizations'),
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['ticket_id'],
            ['tickets.id'],
            name=op.f('fk_ticket_status_transitions_ticket_id_tickets'),
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_ticket_status_transitions')),
    )
    op.create_index(
        op.f('ix_ticket_status_transitions_organization_id'),
        'ticket_status_transitions',
        ['organization_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_ticket_status_transitions_ticket_id'),
        'ticket_status_transitions',
        ['ticket_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_ticket_status_transitions_actor_user_id'),
        'ticket_status_transitions',
        ['actor_user_id'],
        unique=False,
    )
    op.create_index(
        'ix_ticket_transitions_ticket_created',
        'ticket_status_transitions',
        ['ticket_id', 'created_at'],
        unique=False,
    )
    op.create_index(
        'ix_ticket_transitions_org_created',
        'ticket_status_transitions',
        ['organization_id', 'created_at'],
        unique=False,
    )

    # Preserve a baseline activity entry for tickets created before this migration.
    op.execute(
        """
        INSERT INTO ticket_status_transitions
            (id, organization_id, ticket_id, actor_user_id, from_status, to_status, reason, created_at)
        SELECT
            gen_random_uuid(),
            tickets.organization_id,
            tickets.id,
            tickets.created_by,
            NULL,
            tickets.status,
            'Initial status recorded during workflow upgrade.',
            tickets.created_at
        FROM tickets
        WHERE NOT EXISTS (
            SELECT 1
            FROM ticket_status_transitions
            WHERE ticket_status_transitions.ticket_id = tickets.id
        )
        """
    )


def downgrade() -> None:
    """Remove workflow engine schema additions."""
    op.drop_index(
        'ix_ticket_transitions_org_created',
        table_name='ticket_status_transitions',
    )
    op.drop_index(
        'ix_ticket_transitions_ticket_created',
        table_name='ticket_status_transitions',
    )
    op.drop_index(
        op.f('ix_ticket_status_transitions_actor_user_id'),
        table_name='ticket_status_transitions',
    )
    op.drop_index(
        op.f('ix_ticket_status_transitions_ticket_id'),
        table_name='ticket_status_transitions',
    )
    op.drop_index(
        op.f('ix_ticket_status_transitions_organization_id'),
        table_name='ticket_status_transitions',
    )
    op.drop_table('ticket_status_transitions')

    op.drop_column('projects', 'workflow_rules')
    op.drop_column('ticket_comments', 'comment_type')
    op.drop_column('ticket_comments', 'visibility')
    op.drop_column('tickets', 'blocked_reason')
    op.drop_column('tickets', 'blocked_from_status')
    op.drop_column('tickets', 'version')
