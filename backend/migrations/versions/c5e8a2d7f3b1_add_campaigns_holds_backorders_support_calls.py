"""add campaigns, invoice holds, parts on order and support calls

What a workshop does that the job flow did not cover:

- campaigns: a discount (percent, on labour and/or parts) for orders booked
  in a period; work_orders.campaign_id says which one an order has.
- work_order_invoice_holds: another company's invoice that the order's
  invoice waits for.
- work_order_backorders: parts ordered home for an order, not arrived yet.
- support calls: work_orders.kind ('job' for every order so far),
  customer_id (the customer of an order without a machine),
  interrupted_order_id (the job the call paused), and the status
  'no_charge' for a call closed without an invoice.
- the service van: customers.distance_km, work_order_charges.trip_date and
  workshop_settings.callout_radius_km (50).
- 'external' (another company's work billed on) among the kinds of
  work_order_charges and invoice_basis_lines.
- workshop_settings: parts_markup_percent (none), free_support_minutes (10)
  and auto_start_clock (on).

trip_date stays NULL on existing rows: only visits recorded from now on
count towards the one fee per customer and day. No other rows change.

Preflight: aborts without changes if an order's status, or a travel or
invoice row's kind, is outside those the new constraints allow.

Downgrade: aborts without changes while the old schema could not hold what
is stored: orders closed without an invoice, rows of external work, and
orders not invoiced yet that have a campaign, a supplier's invoice or a
part to wait for. Otherwise the new tables and columns are dropped with
their contents; invoiced orders keep their frozen basis.

Revision ID: c5e8a2d7f3b1
Revises: f1b7c3e9a2d4
Create Date: 2026-12-27 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'c5e8a2d7f3b1'
down_revision: Union[str, Sequence[str], None] = 'f1b7c3e9a2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_STATUSES = ('open', 'in_progress', 'paused', 'completed', 'invoiced')
NEW_STATUSES = OLD_STATUSES + ('no_charge',)
OLD_CHARGE_KINDS = ('travel_time', 'callout', 'mileage')
NEW_CHARGE_KINDS = OLD_CHARGE_KINDS + ('external',)

# (table, constraint, column, before, after)
CHECKS = (
    ('work_orders', 'ck_work_orders_status', 'status', OLD_STATUSES, NEW_STATUSES),
    ('work_order_charges', 'ck_work_order_charges_kind', 'kind', OLD_CHARGE_KINDS, NEW_CHARGE_KINDS),
    ('invoice_basis_lines', 'ck_invoice_basis_lines_kind', 'kind',
     ('labor',) + OLD_CHARGE_KINDS + ('part',), ('labor',) + NEW_CHARGE_KINDS + ('part',)),
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return "{} IN ({})".format(column, ", ".join(f"'{value}'" for value in values))


def _replace_checks(new: bool) -> None:
    for table, name, column, before, after in CHECKS:
        op.drop_constraint(name, table, type_='check')
        op.create_check_constraint(name, table, _in(column, after if new else before))


def _refuse(problems: list[str], intro: str) -> None:
    if problems:
        raise RuntimeError(f"{intro}: {'; '.join(problems)}. Nothing was changed.")


def upgrade() -> None:
    bind = op.get_bind()
    problems = []
    for table, _, column, _, after in CHECKS:
        count = bind.execute(sa.text(f"SELECT count(*) FROM {table} WHERE NOT ({_in(column, after)})")).scalar()
        if count:
            problems.append(f"{count} row(s) in {table} have an unknown {column}")
    _refuse(problems, "Preflight failed")

    _replace_checks(new=True)
    op.create_table('campaigns',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('percent', sa.Numeric(precision=5, scale=2), nullable=False),
    sa.Column('starts_on', sa.Date(), nullable=False),
    sa.Column('ends_on', sa.Date(), nullable=False),
    sa.Column('on_labor', sa.Boolean(), nullable=False),
    sa.Column('on_parts', sa.Boolean(), nullable=False),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("btrim(name) <> ''", name='ck_campaigns_name'),
    sa.CheckConstraint('ends_on >= starts_on', name='ck_campaigns_period'),
    sa.CheckConstraint('on_labor OR on_parts', name='ck_campaigns_applies'),
    sa.CheckConstraint('percent > 0 AND percent <= 100', name='ck_campaigns_percent'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='fk_campaigns_created_by_users'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_campaigns_tenant_id_tenants'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('id', 'tenant_id', name='uq_campaigns_id_tenant')
    )
    op.create_index('ix_campaigns_tenant', 'campaigns', ['tenant_id'], unique=False)
    op.create_table('work_order_backorders',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('work_order_id', sa.UUID(), nullable=False),
    sa.Column('part_id', sa.UUID(), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('received_quantity', sa.Numeric(precision=12, scale=3), server_default='0', nullable=False),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint('quantity > 0', name='ck_work_order_backorders_quantity'),
    sa.CheckConstraint('received_quantity >= 0 AND received_quantity <= quantity', name='ck_work_order_backorders_received'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='fk_work_order_backorders_created_by_users'),
    sa.ForeignKeyConstraint(['part_id', 'tenant_id'], ['parts.id', 'parts.tenant_id'], name='fk_work_order_backorders_part_same_tenant'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_work_order_backorders_tenant_id_tenants'),
    sa.ForeignKeyConstraint(['work_order_id', 'tenant_id'], ['work_orders.id', 'work_orders.tenant_id'], name='fk_work_order_backorders_work_order_same_tenant'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_work_order_backorders_part', 'work_order_backorders', ['part_id'], unique=False)
    op.create_index('ix_work_order_backorders_work_order', 'work_order_backorders', ['work_order_id'], unique=False)
    op.create_table('work_order_invoice_holds',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('work_order_id', sa.UUID(), nullable=False),
    sa.Column('supplier', sa.String(length=255), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('released_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('released_by', sa.UUID(), nullable=True),
    sa.CheckConstraint("btrim(supplier) <> ''", name='ck_work_order_invoice_holds_supplier'),
    sa.CheckConstraint('(released_at IS NULL) = (released_by IS NULL)', name='ck_work_order_invoice_holds_released'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='fk_work_order_invoice_holds_created_by_users'),
    sa.ForeignKeyConstraint(['released_by'], ['users.id'], name='fk_work_order_invoice_holds_released_by_users'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_work_order_invoice_holds_tenant_id_tenants'),
    sa.ForeignKeyConstraint(['work_order_id', 'tenant_id'], ['work_orders.id', 'work_orders.tenant_id'], name='fk_work_order_invoice_holds_work_order_same_tenant'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_work_order_invoice_holds_work_order', 'work_order_invoice_holds', ['work_order_id'], unique=False)
    op.add_column('customers', sa.Column('distance_km', sa.Numeric(precision=6, scale=1), nullable=True))
    op.add_column('work_order_charges', sa.Column('trip_date', sa.Date(), nullable=True))
    op.add_column('work_orders', sa.Column('customer_id', sa.UUID(), nullable=True))
    op.add_column('work_orders', sa.Column('kind', sa.String(length=20), server_default='job', nullable=False))
    op.add_column('work_orders', sa.Column('interrupted_order_id', sa.UUID(), nullable=True))
    op.add_column('work_orders', sa.Column('campaign_id', sa.UUID(), nullable=True))
    op.create_foreign_key('fk_work_orders_customer_same_tenant', 'work_orders', 'customers', ['customer_id', 'tenant_id'], ['id', 'tenant_id'])
    op.create_foreign_key('fk_work_orders_campaign_same_tenant', 'work_orders', 'campaigns', ['campaign_id', 'tenant_id'], ['id', 'tenant_id'])
    op.create_foreign_key('fk_work_orders_interrupted_same_tenant', 'work_orders', 'work_orders', ['interrupted_order_id', 'tenant_id'], ['id', 'tenant_id'])
    op.add_column('workshop_settings', sa.Column('callout_radius_km', sa.Numeric(precision=6, scale=1), server_default='50', nullable=False))
    op.add_column('workshop_settings', sa.Column('parts_markup_percent', sa.Numeric(precision=6, scale=2), nullable=True))
    op.add_column('workshop_settings', sa.Column('free_support_minutes', sa.Integer(), server_default='10', nullable=False))
    op.add_column('workshop_settings', sa.Column('auto_start_clock', sa.Boolean(), server_default='true', nullable=False))
    op.create_check_constraint('ck_customers_distance_km', 'customers', 'distance_km IS NULL OR distance_km > 0')
    op.create_check_constraint('ck_work_orders_kind', 'work_orders', _in('kind', ('job', 'phone_support')))
    op.create_check_constraint(
        'ck_workshop_settings_callout_radius_km', 'workshop_settings', 'callout_radius_km >= 0',
    )
    op.create_check_constraint(
        'ck_workshop_settings_parts_markup_percent', 'workshop_settings',
        'parts_markup_percent IS NULL OR parts_markup_percent >= 0',
    )
    op.create_check_constraint(
        'ck_workshop_settings_free_support_minutes', 'workshop_settings',
        'free_support_minutes >= 0 AND free_support_minutes <= 240',
    )


def downgrade() -> None:
    bind = op.get_bind()
    problems = [
        f"{count} {what}" for what, query in (
            ("order(s) closed without an invoice", "SELECT count(*) FROM work_orders WHERE status = 'no_charge'"),
            ("row(s) of external work", "SELECT count(*) FROM work_order_charges WHERE kind = 'external'"),
            ("invoiced row(s) of external work", "SELECT count(*) FROM invoice_basis_lines WHERE kind = 'external'"),
            ("order(s) with a campaign, not invoiced",
             "SELECT count(*) FROM work_orders WHERE campaign_id IS NOT NULL AND status <> 'invoiced'"),
            ("supplier's invoice(s) to wait for",
             "SELECT count(*) FROM work_order_invoice_holds WHERE released_at IS NULL"),
            ("part(s) on order", "SELECT count(*) FROM work_order_backorders "
                                 "WHERE cancelled_at IS NULL AND received_quantity < quantity"),
        ) if (count := bind.execute(sa.text(query)).scalar())
    ]
    _refuse(problems, "Cannot downgrade")

    op.drop_column('workshop_settings', 'auto_start_clock')
    op.drop_column('workshop_settings', 'free_support_minutes')
    op.drop_column('workshop_settings', 'parts_markup_percent')
    op.drop_column('workshop_settings', 'callout_radius_km')
    op.drop_constraint('fk_work_orders_interrupted_same_tenant', 'work_orders', type_='foreignkey')
    op.drop_constraint('fk_work_orders_campaign_same_tenant', 'work_orders', type_='foreignkey')
    op.drop_constraint('fk_work_orders_customer_same_tenant', 'work_orders', type_='foreignkey')
    op.drop_constraint('ck_work_orders_kind', 'work_orders', type_='check')
    op.drop_column('work_orders', 'campaign_id')
    op.drop_column('work_orders', 'interrupted_order_id')
    op.drop_column('work_orders', 'kind')
    op.drop_column('work_orders', 'customer_id')
    op.drop_column('work_order_charges', 'trip_date')
    op.drop_column('customers', 'distance_km')
    op.drop_index('ix_work_order_invoice_holds_work_order', table_name='work_order_invoice_holds')
    op.drop_table('work_order_invoice_holds')
    op.drop_index('ix_work_order_backorders_work_order', table_name='work_order_backorders')
    op.drop_index('ix_work_order_backorders_part', table_name='work_order_backorders')
    op.drop_table('work_order_backorders')
    op.drop_index('ix_campaigns_tenant', table_name='campaigns')
    op.drop_table('campaigns')
    _replace_checks(new=False)
