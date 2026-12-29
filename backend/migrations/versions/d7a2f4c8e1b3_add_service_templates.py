"""add service templates

- service_templates, service_template_parts: what a kind of job normally
  uses, takes and includes, and parts that may be used instead.
- work_orders.template_id: the template a job follows; NULL for every order
  there is.
- work_order_checks: the check points of a job, from its template.

Preflight: aborts without changes if the tables already exist.

Downgrade: aborts while there are templates or check points, since they
exist nowhere else.

Revision ID: d7a2f4c8e1b3
Revises: c3f9a1e7d5b2
Create Date: 2026-12-29 17:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'd7a2f4c8e1b3'
down_revision: Union[str, Sequence[str], None] = 'c3f9a1e7d5b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSONB = postgresql.JSONB()
UUID = postgresql.UUID(as_uuid=True)
TIME = sa.DateTime(timezone=True)


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if existing & {'service_templates', 'service_template_parts', 'work_order_checks'}:
        raise RuntimeError('One of the tables already exists; nothing was changed.')
    op.create_table(
        'service_templates',
        sa.Column('id', UUID, nullable=False),
        sa.Column('tenant_id', UUID, nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('interval_hours', sa.Integer(), nullable=True),
        sa.Column('keywords', JSONB, nullable=False),
        sa.Column('machines', JSONB, nullable=False),
        sa.Column('expected_hours', sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column('billing', sa.String(length=20), server_default='normal', nullable=False),
        sa.Column('checkpoints', JSONB, nullable=False),
        sa.Column('created_by', UUID, nullable=False),
        sa.Column('created_at', TIME, nullable=False),
        sa.Column('updated_at', TIME, nullable=False),
        sa.Column('archived_at', TIME, nullable=True),
        sa.CheckConstraint("billing IN ('normal', 'fixed_price', 'agreement')", name='ck_service_templates_billing'),
        sa.CheckConstraint("btrim(name) <> ''", name='ck_service_templates_name'),
        sa.CheckConstraint('expected_hours IS NULL OR expected_hours > 0', name='ck_service_templates_hours'),
        sa.CheckConstraint('interval_hours IS NULL OR interval_hours > 0', name='ck_service_templates_interval'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='fk_service_templates_created_by_users'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_service_templates_tenant_id_tenants'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('id', 'tenant_id', name='uq_service_templates_id_tenant')
    )
    op.create_index('uq_service_templates_active_name', 'service_templates', ['tenant_id', sa.literal_column('lower(name)')], unique=True, postgresql_where=sa.text('archived_at IS NULL'))
    op.create_table(
        'service_template_parts',
        sa.Column('id', UUID, nullable=False),
        sa.Column('tenant_id', UUID, nullable=False),
        sa.Column('template_id', UUID, nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('part_id', UUID, nullable=False),
        sa.Column('quantity', sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column('replaces_id', UUID, nullable=True),
        sa.CheckConstraint('quantity > 0', name='ck_service_template_parts_quantity'),
        sa.ForeignKeyConstraint(['part_id', 'tenant_id'], ['parts.id', 'parts.tenant_id'], name='fk_service_template_parts_part_same_tenant'),
        sa.ForeignKeyConstraint(['replaces_id', 'tenant_id', 'template_id'], ['service_template_parts.id', 'service_template_parts.tenant_id', 'service_template_parts.template_id'], name='fk_service_template_parts_replaces_same_template', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['template_id', 'tenant_id'], ['service_templates.id', 'service_templates.tenant_id'], name='fk_service_template_parts_template_same_tenant', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('id', 'tenant_id', 'template_id', name='uq_service_template_parts_id_tenant_template'),
        sa.UniqueConstraint('template_id', 'part_id', name='uq_service_template_parts_part')
    )
    op.create_table(
        'work_order_checks',
        sa.Column('id', UUID, nullable=False),
        sa.Column('tenant_id', UUID, nullable=False),
        sa.Column('work_order_id', UUID, nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('text', sa.String(length=200), nullable=False),
        sa.Column('done_at', TIME, nullable=True),
        sa.Column('done_by', UUID, nullable=True),
        sa.CheckConstraint("btrim(text) <> ''", name='ck_work_order_checks_text'),
        sa.CheckConstraint('(done_at IS NULL) = (done_by IS NULL)', name='ck_work_order_checks_done'),
        sa.ForeignKeyConstraint(['done_by'], ['users.id'], name='fk_work_order_checks_done_by_users'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_work_order_checks_tenant_id_tenants'),
        sa.ForeignKeyConstraint(['work_order_id', 'tenant_id'], ['work_orders.id', 'work_orders.tenant_id'], name='fk_work_order_checks_order_same_tenant'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_work_order_checks_order', 'work_order_checks', ['work_order_id', 'position'], unique=False)
    op.add_column('work_orders', sa.Column('template_id', UUID, nullable=True))
    op.create_foreign_key('fk_work_orders_template_same_tenant', 'work_orders', 'service_templates', ['template_id', 'tenant_id'], ['id', 'tenant_id'])


def downgrade() -> None:
    for table in ('service_templates', 'work_order_checks'):
        rows = op.get_bind().scalar(sa.text(f'SELECT count(*) FROM {table}'))
        if rows:
            raise RuntimeError(f'There are {rows} rows in {table}. '
                               'Export and delete them before downgrading; nothing was changed.')
    op.drop_constraint('fk_work_orders_template_same_tenant', 'work_orders', type_='foreignkey')
    op.drop_column('work_orders', 'template_id')
    op.drop_table('work_order_checks')
    op.drop_table('service_template_parts')
    op.drop_table('service_templates')
