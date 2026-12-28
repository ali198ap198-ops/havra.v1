"""add the office's review of work orders

- work_orders.approved_at/by: the office approved the order for invoicing.
  returned_at/by and return_comment: the order is back with the technician
  for what the comment asks for.
- work_order_reviews: every step (submitted, returned, approved, ...).
- work_sessions.adjust_reason, work_days.adjust_reason: why a time was
  corrected.
- work_order_invoice_holds: the expected amount and date of a supplier's
  invoice, and who follows it up.
- integration_runs: an import may keep a file as well, the rows it left out.

Existing completed orders are not approved: they show under "Att granska"
in the office until someone approves them. Invoiced orders are left as they
are. Nothing in times, prices or invoice bases changes.

Downgrade: refuses while there are reviews, which are the history of who
approved what.

Revision ID: e8a4c2f6d1b9
Revises: d2f6b8a4c1e7
Create Date: 2026-12-27 23:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'e8a4c2f6d1b9'
down_revision: Union[str, Sequence[str], None] = 'd2f6b8a4c1e7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)
TIME = sa.DateTime(timezone=True)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if 'work_order_reviews' in inspector.get_table_names():
        raise RuntimeError('work_order_reviews already exists; nothing was changed.')
    op.add_column('work_orders', sa.Column('approved_at', TIME, nullable=True))
    op.add_column('work_orders', sa.Column('approved_by', UUID, nullable=True))
    op.add_column('work_orders', sa.Column('returned_at', TIME, nullable=True))
    op.add_column('work_orders', sa.Column('returned_by', UUID, nullable=True))
    op.add_column('work_orders', sa.Column('return_comment', sa.Text(), nullable=True))
    op.create_foreign_key('fk_work_orders_approved_by_users', 'work_orders', 'users', ['approved_by'], ['id'])
    op.create_foreign_key('fk_work_orders_returned_by_users', 'work_orders', 'users', ['returned_by'], ['id'])
    op.create_check_constraint(
        'ck_work_orders_approved', 'work_orders',
        "(approved_at IS NULL) = (approved_by IS NULL)"
        " AND (approved_at IS NULL OR status IN ('completed', 'invoiced'))",
    )
    op.create_check_constraint(
        'ck_work_orders_returned', 'work_orders',
        "(returned_at IS NULL) = (returned_by IS NULL) AND (returned_at IS NULL) = (return_comment IS NULL)"
        " AND (returned_at IS NULL OR status IN ('open', 'in_progress', 'paused'))",
    )
    op.create_table(
        'work_order_reviews',
        sa.Column('id', UUID, nullable=False),
        sa.Column('tenant_id', UUID, nullable=False),
        sa.Column('work_order_id', UUID, nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('comment', sa.Text(), nullable=True),
        sa.Column('user_id', UUID, nullable=False),
        sa.Column('created_at', TIME, nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_work_order_reviews_tenant_id_tenants'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_work_order_reviews_user_id_users'),
        sa.ForeignKeyConstraint(['work_order_id', 'tenant_id'], ['work_orders.id', 'work_orders.tenant_id'],
                                name='fk_work_order_reviews_work_order_same_tenant'),
        sa.CheckConstraint(
            "kind IN ('submitted', 'returned', 'approved', 'approval_withdrawn', 'reopened')",
            name='ck_work_order_reviews_kind'),
        sa.CheckConstraint("kind <> 'returned' OR btrim(coalesce(comment, '')) <> ''",
                           name='ck_work_order_reviews_comment'),
    )
    op.create_index('ix_work_order_reviews_work_order', 'work_order_reviews', ['work_order_id', 'created_at'])
    op.add_column('work_sessions', sa.Column('adjust_reason', sa.Text(), nullable=True))
    op.add_column('work_days', sa.Column('adjust_reason', sa.Text(), nullable=True))
    op.add_column('work_order_invoice_holds', sa.Column('expected_amount', sa.Numeric(10, 2), nullable=True))
    op.add_column('work_order_invoice_holds', sa.Column('expected_date', sa.Date(), nullable=True))
    op.add_column('work_order_invoice_holds', sa.Column('responsible_id', UUID, nullable=True))
    op.create_foreign_key('fk_work_order_invoice_holds_responsible_id_users', 'work_order_invoice_holds', 'users',
                          ['responsible_id'], ['id'])
    op.create_check_constraint('ck_work_order_invoice_holds_expected_amount', 'work_order_invoice_holds',
                               'expected_amount IS NULL OR expected_amount >= 0')
    op.drop_constraint('ck_integration_runs_content', 'integration_runs', type_='check')
    op.create_check_constraint('ck_integration_runs_content', 'integration_runs',
                               "content IS NULL OR status = 'succeeded'")


def downgrade() -> None:
    reviews = op.get_bind().scalar(sa.text('SELECT count(*) FROM work_order_reviews'))
    if reviews:
        raise RuntimeError(f'There are {reviews} reviews of work orders: who submitted, returned and approved what. '
                           'Export and delete them before downgrading; nothing was changed.')
    files = op.get_bind().scalar(sa.text(
        "SELECT count(*) FROM integration_runs WHERE direction = 'import' AND content IS NOT NULL"))
    if files:
        raise RuntimeError(f'There are {files} imports with a file of the rows they left out. '
                           'Empty content and media_type on them before downgrading; nothing was changed.')
    op.drop_constraint('ck_integration_runs_content', 'integration_runs', type_='check')
    op.create_check_constraint('ck_integration_runs_content', 'integration_runs',
                               "content IS NULL OR (direction = 'export' AND status = 'succeeded')")
    op.drop_constraint('ck_work_order_invoice_holds_expected_amount', 'work_order_invoice_holds', type_='check')
    op.drop_constraint('fk_work_order_invoice_holds_responsible_id_users', 'work_order_invoice_holds',
                       type_='foreignkey')
    op.drop_column('work_order_invoice_holds', 'responsible_id')
    op.drop_column('work_order_invoice_holds', 'expected_date')
    op.drop_column('work_order_invoice_holds', 'expected_amount')
    op.drop_column('work_days', 'adjust_reason')
    op.drop_column('work_sessions', 'adjust_reason')
    op.drop_table('work_order_reviews')
    op.drop_constraint('ck_work_orders_returned', 'work_orders', type_='check')
    op.drop_constraint('ck_work_orders_approved', 'work_orders', type_='check')
    op.drop_constraint('fk_work_orders_returned_by_users', 'work_orders', type_='foreignkey')
    op.drop_constraint('fk_work_orders_approved_by_users', 'work_orders', type_='foreignkey')
    for column in ('return_comment', 'returned_by', 'returned_at', 'approved_by', 'approved_at'):
        op.drop_column('work_orders', column)
