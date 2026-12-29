"""add deviations

- deviations: what does not add up in the stock or on an order, one row per
  thing whatever number of times it is found, with who handles it and what
  was decided.
- deviation_events: what happened to it.

Preflight: aborts without changes if the tables already exist.

Downgrade: aborts while somebody has decided, commented on or reported
anything. What the app found by itself is found again.

Revision ID: e9c3a5f1b7d2
Revises: d7a2f4c8e1b3
Create Date: 2026-12-29 17:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'e9c3a5f1b7d2'
down_revision: Union[str, Sequence[str], None] = 'd7a2f4c8e1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSONB = postgresql.JSONB()
UUID = postgresql.UUID(as_uuid=True)
TIME = sa.DateTime(timezone=True)


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if existing & {'deviations', 'deviation_events'}:
        raise RuntimeError('One of the tables already exists; nothing was changed.')
    op.create_table(
        'deviations',
        sa.Column('id', UUID, nullable=False),
        sa.Column('tenant_id', UUID, nullable=False),
        sa.Column('kind', sa.String(length=40), nullable=False),
        sa.Column('key', sa.String(length=200), nullable=False),
        sa.Column('signature', sa.String(length=200), nullable=False),
        sa.Column('title', sa.String(length=250), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('severity', sa.String(length=10), nullable=False),
        sa.Column('reasons', JSONB, nullable=False),
        sa.Column('status', sa.String(length=15), nullable=False),
        sa.Column('part_id', UUID, nullable=True),
        sa.Column('work_order_id', UUID, nullable=True),
        sa.Column('machine_id', UUID, nullable=True),
        sa.Column('location_id', UUID, nullable=True),
        sa.Column('quantity', sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('amount_basis', sa.String(length=10), nullable=True),
        sa.Column('confirmed_amount', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('confidence', sa.String(length=10), nullable=True),
        sa.Column('sources', JSONB, nullable=False),
        sa.Column('causes', JSONB, nullable=False),
        sa.Column('action', sa.Text(), nullable=True),
        sa.Column('assigned_to', UUID, nullable=True),
        sa.Column('cause', sa.String(length=20), nullable=True),
        sa.Column('decision', sa.String(length=20), nullable=True),
        sa.Column('decided_by', UUID, nullable=True),
        sa.Column('decided_at', TIME, nullable=True),
        sa.Column('created_by', UUID, nullable=True),
        sa.Column('detected_at', TIME, nullable=False),
        sa.Column('cleared_at', TIME, nullable=True),
        sa.Column('occurrences', sa.Integer(), server_default='1', nullable=False),
        sa.CheckConstraint("cause IS NULL OR cause IN ('damaged', 'expired', 'shrinkage', 'misplaced', 'registration_error', 'found', 'other')", name='ck_deviations_cause'),
        sa.CheckConstraint("confidence IS NULL OR confidence IN ('high', 'medium', 'low')", name='ck_deviations_confidence'),
        sa.CheckConstraint("decision IS NULL OR decision IN ('added', 'not_used', 'fixed_price', 'agreement', 'customer_supplied', 'other_order', 'rejected')", name='ck_deviations_decision'),
        sa.CheckConstraint("severity IN ('critical', 'high', 'medium', 'low', 'info')", name='ck_deviations_severity'),
        sa.CheckConstraint("status IN ('open', 'investigating', 'resolved', 'dismissed')", name='ck_deviations_status'),
        sa.CheckConstraint('occurrences >= 1', name='ck_deviations_occurrences'),
        sa.ForeignKeyConstraint(['assigned_to'], ['users.id'], name='fk_deviations_assigned_to_users'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='fk_deviations_created_by_users'),
        sa.ForeignKeyConstraint(['decided_by'], ['users.id'], name='fk_deviations_decided_by_users'),
        sa.ForeignKeyConstraint(['location_id', 'tenant_id'], ['stock_locations.id', 'stock_locations.tenant_id'], name='fk_deviations_location_same_tenant'),
        sa.ForeignKeyConstraint(['machine_id', 'tenant_id'], ['machines.id', 'machines.tenant_id'], name='fk_deviations_machine_same_tenant'),
        sa.ForeignKeyConstraint(['part_id', 'tenant_id'], ['parts.id', 'parts.tenant_id'], name='fk_deviations_part_same_tenant'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_deviations_tenant_id_tenants'),
        sa.ForeignKeyConstraint(['work_order_id', 'tenant_id'], ['work_orders.id', 'work_orders.tenant_id'], name='fk_deviations_work_order_same_tenant'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('id', 'tenant_id', name='uq_deviations_id_tenant'),
        sa.UniqueConstraint('tenant_id', 'key', name='uq_deviations_tenant_key')
    )
    op.create_index('ix_deviations_tenant_status', 'deviations', ['tenant_id', 'status'], unique=False)
    op.create_index('ix_deviations_work_order', 'deviations', ['work_order_id'], unique=False)
    op.create_table(
        'deviation_events',
        sa.Column('id', UUID, nullable=False),
        sa.Column('tenant_id', UUID, nullable=False),
        sa.Column('deviation_id', UUID, nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('comment', sa.Text(), nullable=True),
        sa.Column('details', JSONB, nullable=False),
        sa.Column('user_id', UUID, nullable=True),
        sa.Column('created_at', TIME, nullable=False),
        sa.CheckConstraint("kind IN ('found', 'changed', 'returned', 'cleared', 'comment', 'assigned', 'cause', 'investigating', 'resolved', 'dismissed', 'reopened', 'recount', 'material_added')", name='ck_deviation_events_kind'),
        sa.ForeignKeyConstraint(['deviation_id', 'tenant_id'], ['deviations.id', 'deviations.tenant_id'], name='fk_deviation_events_deviation_same_tenant'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_deviation_events_tenant_id_tenants'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_deviation_events_user_id_users'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_deviation_events_deviation', 'deviation_events', ['deviation_id', 'created_at'], unique=False)


def downgrade() -> None:
    rows = op.get_bind().scalar(sa.text('SELECT count(*) FROM deviation_events WHERE user_id IS NOT NULL'))
    if rows:
        raise RuntimeError(f'There are {rows} decisions and comments on deviations. '
                           'Export and delete them before downgrading; nothing was changed.')
    op.drop_table('deviation_events')
    op.drop_table('deviations')
