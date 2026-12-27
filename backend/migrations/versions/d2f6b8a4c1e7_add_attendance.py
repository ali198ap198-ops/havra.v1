"""add attendance: days at work and breaks

- work_days: a person's day from Stämpla in to Stämpla ut, with what the
  clock said before a correction (clocked) and who corrected or added it.
- work_breaks: the breaks of a day, and the job whose clock one paused.
- workshop_settings.staff_report_enabled: false for every company.

Nothing in the work orders, their sessions or the invoice bases changes.

Downgrade: refuses while there are days, since they are the basis for
wages. Export and delete them first.

Revision ID: d2f6b8a4c1e7
Revises: b3e7d1f5a9c2
Create Date: 2026-12-27 22:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'd2f6b8a4c1e7'
down_revision: Union[str, Sequence[str], None] = 'b3e7d1f5a9c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)
TIME = sa.DateTime(timezone=True)


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if existing & {'work_days', 'work_breaks'}:
        raise RuntimeError('work_days or work_breaks already exists; nothing was changed.')
    op.create_table(
        'work_days',
        sa.Column('id', UUID, nullable=False),
        sa.Column('tenant_id', UUID, nullable=False),
        sa.Column('user_id', UUID, nullable=False),
        sa.Column('started_at', TIME, nullable=False),
        sa.Column('ended_at', TIME, nullable=True),
        sa.Column('clocked', postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column('adjusted_at', TIME, nullable=True),
        sa.Column('adjusted_by', UUID, nullable=True),
        sa.Column('added_by', UUID, nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('id', 'tenant_id', name='uq_work_days_id_tenant_id'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_work_days_tenant_id_tenants'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_work_days_user_id_users'),
        sa.ForeignKeyConstraint(['adjusted_by'], ['users.id'], name='fk_work_days_adjusted_by_users'),
        sa.ForeignKeyConstraint(['added_by'], ['users.id'], name='fk_work_days_added_by_users'),
        sa.CheckConstraint('ended_at IS NULL OR ended_at >= started_at', name='ck_work_days_order'),
        sa.CheckConstraint('(adjusted_at IS NULL) = (adjusted_by IS NULL)', name='ck_work_days_adjusted'),
    )
    op.create_index('uq_work_days_open_user', 'work_days', ['tenant_id', 'user_id'], unique=True,
                    postgresql_where=sa.text('ended_at IS NULL'))
    op.create_index('ix_work_days_tenant_started', 'work_days', ['tenant_id', 'started_at'])
    op.create_table(
        'work_breaks',
        sa.Column('id', UUID, nullable=False),
        sa.Column('tenant_id', UUID, nullable=False),
        sa.Column('work_day_id', UUID, nullable=False),
        sa.Column('started_at', TIME, nullable=False),
        sa.Column('ended_at', TIME, nullable=True),
        sa.Column('paused_order_id', UUID, nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_work_breaks_tenant_id_tenants'),
        sa.ForeignKeyConstraint(['work_day_id', 'tenant_id'], ['work_days.id', 'work_days.tenant_id'],
                                name='fk_work_breaks_work_day_same_tenant', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['paused_order_id', 'tenant_id'], ['work_orders.id', 'work_orders.tenant_id'],
                                name='fk_work_breaks_paused_order_same_tenant'),
        sa.CheckConstraint('ended_at IS NULL OR ended_at >= started_at', name='ck_work_breaks_order'),
    )
    op.create_index('uq_work_breaks_open_day', 'work_breaks', ['work_day_id'], unique=True,
                    postgresql_where=sa.text('ended_at IS NULL'))
    op.create_index('ix_work_breaks_work_day', 'work_breaks', ['work_day_id'])
    op.add_column('workshop_settings', sa.Column(
        'staff_report_enabled', sa.Boolean(), server_default='false', nullable=False))


def downgrade() -> None:
    days = op.get_bind().scalar(sa.text('SELECT count(*) FROM work_days'))
    if days:
        raise RuntimeError(f'There are {days} days of attendance, the basis for wages. '
                           'Export and delete them before downgrading; nothing was changed.')
    op.drop_column('workshop_settings', 'staff_report_enabled')
    op.drop_table('work_breaks')
    op.drop_table('work_days')
