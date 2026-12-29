"""lock approved prices, and correct an invoiced order traceably

- work_orders.approved_basis: what the office approved, with its prices, so
  that a price changed elsewhere cannot change an approved order.
- invoice_bases: version, kind, corrects_id and reason. An order may have
  several bases: an invoice, the row that takes it back (void or credit) and
  the corrected invoice. The existing bases become version 1, kind invoice;
  the trigger that refuses UPDATE and DELETE stays.
- integration_run_orders.basis_id: which basis was exported, so that a
  credit and a corrected invoice are exported as well.
- work_order_reviews: the step invoice_corrected.

Orders that are approved but not invoiced were approved without their prices
being kept. Their approval is withdrawn, with a row in the order's history
that says why, so that the office approves them once more. No order, time,
price or invoice basis is changed.

Preflight: aborts without changes if an exported order has no invoice basis.

Downgrade: refuses while an invoice has been taken back, since the older
schema holds one basis per order.

Revision ID: a4c8e2b6d0f3
Revises: f1b7d3e9a5c2
Create Date: 2026-12-29 05:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a4c8e2b6d0f3'
down_revision: Union[str, Sequence[str], None] = 'f1b7d3e9a5c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)
REVIEWS = "'submitted', 'returned', 'approved', 'approval_withdrawn', 'reopened'"
WHY = 'Appen låser nu priserna när en order godkänns. Godkänn ordern en gång till.'


def upgrade() -> None:
    bind = op.get_bind()
    missing = bind.scalar(sa.text(
        "SELECT count(*) FROM integration_run_orders o WHERE NOT EXISTS ("
        "SELECT 1 FROM invoice_bases b WHERE b.work_order_id = o.work_order_id AND b.tenant_id = o.tenant_id)"))
    if missing:
        raise RuntimeError(f'{missing} exported orders have no invoice basis; nothing was changed.')

    op.add_column('work_orders', sa.Column('approved_basis', postgresql.JSONB(), nullable=True))

    op.add_column('invoice_bases', sa.Column('version', sa.Integer(), nullable=False, server_default='1'))
    op.add_column('invoice_bases', sa.Column('kind', sa.String(length=10), nullable=False, server_default='invoice'))
    op.add_column('invoice_bases', sa.Column('corrects_id', UUID, nullable=True))
    op.add_column('invoice_bases', sa.Column('reason', sa.Text(), nullable=True))
    op.drop_constraint('uq_invoice_bases_work_order', 'invoice_bases', type_='unique')
    op.create_unique_constraint('uq_invoice_bases_work_order_version', 'invoice_bases', ['work_order_id', 'version'])
    op.create_unique_constraint('uq_invoice_bases_corrects', 'invoice_bases', ['corrects_id'])
    op.create_check_constraint('ck_invoice_bases_kind', 'invoice_bases', "kind IN ('invoice', 'void', 'credit')")
    op.create_check_constraint(
        'ck_invoice_bases_correction', 'invoice_bases',
        "(kind = 'invoice') = (corrects_id IS NULL)"
        " AND (kind = 'invoice' OR btrim(coalesce(reason, '')) <> '')")
    op.create_foreign_key('fk_invoice_bases_corrects_same_tenant', 'invoice_bases', 'invoice_bases',
                          ['corrects_id', 'tenant_id'], ['id', 'tenant_id'])

    op.add_column('integration_run_orders', sa.Column('basis_id', UUID, nullable=True))
    op.execute("UPDATE integration_run_orders o SET basis_id = b.id FROM invoice_bases b"
               " WHERE b.work_order_id = o.work_order_id AND b.tenant_id = o.tenant_id")
    op.alter_column('integration_run_orders', 'basis_id', nullable=False)
    op.drop_constraint('integration_run_orders_pkey', 'integration_run_orders', type_='primary')
    op.create_primary_key('integration_run_orders_pkey', 'integration_run_orders', ['run_id', 'basis_id'])
    op.create_foreign_key('fk_integration_run_orders_basis_same_tenant', 'integration_run_orders', 'invoice_bases',
                          ['basis_id', 'tenant_id'], ['id', 'tenant_id'])
    op.create_index('ix_integration_run_orders_basis', 'integration_run_orders', ['basis_id'])

    op.drop_constraint('ck_work_order_reviews_kind', 'work_order_reviews', type_='check')
    op.create_check_constraint('ck_work_order_reviews_kind', 'work_order_reviews',
                               f"kind IN ({REVIEWS}, 'invoice_corrected')")
    bind.execute(sa.text(
        "INSERT INTO work_order_reviews (id, tenant_id, work_order_id, kind, comment, user_id, created_at)"
        " SELECT gen_random_uuid(), tenant_id, id, 'approval_withdrawn', :why, approved_by, now()"
        " FROM work_orders WHERE status = 'completed' AND approved_at IS NOT NULL"), {'why': WHY})
    op.execute("UPDATE work_orders SET approved_at = NULL, approved_by = NULL"
               " WHERE status = 'completed' AND approved_at IS NOT NULL")


def downgrade() -> None:
    corrected = op.get_bind().scalar(sa.text("SELECT count(*) FROM invoice_bases WHERE kind <> 'invoice'"))
    if corrected:
        raise RuntimeError(f'{corrected} invoices have been taken back and are kept with their corrections, which '
                           'the older version cannot hold; nothing was changed.')
    op.execute("DELETE FROM work_order_reviews WHERE kind = 'invoice_corrected'")
    op.drop_constraint('ck_work_order_reviews_kind', 'work_order_reviews', type_='check')
    op.create_check_constraint('ck_work_order_reviews_kind', 'work_order_reviews', f"kind IN ({REVIEWS})")

    op.drop_index('ix_integration_run_orders_basis', table_name='integration_run_orders')
    op.drop_constraint('fk_integration_run_orders_basis_same_tenant', 'integration_run_orders', type_='foreignkey')
    op.drop_constraint('integration_run_orders_pkey', 'integration_run_orders', type_='primary')
    op.create_primary_key('integration_run_orders_pkey', 'integration_run_orders', ['run_id', 'work_order_id'])
    op.drop_column('integration_run_orders', 'basis_id')

    op.drop_constraint('fk_invoice_bases_corrects_same_tenant', 'invoice_bases', type_='foreignkey')
    op.drop_constraint('ck_invoice_bases_correction', 'invoice_bases', type_='check')
    op.drop_constraint('ck_invoice_bases_kind', 'invoice_bases', type_='check')
    op.drop_constraint('uq_invoice_bases_corrects', 'invoice_bases', type_='unique')
    op.drop_constraint('uq_invoice_bases_work_order_version', 'invoice_bases', type_='unique')
    op.create_unique_constraint('uq_invoice_bases_work_order', 'invoice_bases', ['work_order_id'])
    for column in ('reason', 'corrects_id', 'kind', 'version'):
        op.drop_column('invoice_bases', column)
    op.drop_column('work_orders', 'approved_basis')
