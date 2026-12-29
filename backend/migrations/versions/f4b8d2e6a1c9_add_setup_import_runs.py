"""add setup import runs

- setup_import_runs: every list read in on "Importera lagerdata", with the
  stock before and after.
- setup_import_changes: what each of them created and changed, so that an
  import can be undone.
- stock_movements: the kind opening_reversal, which takes back the opening
  balance of an undone import (the ledger is only added to).

Preflight: aborts without changes if the tables already exist.

Downgrade: aborts while there are imports or taken back opening balances,
since the history would be lost and the ledger no longer add up.

Revision ID: f4b8d2e6a1c9
Revises: e9c3a5f1b7d2
Create Date: 2026-12-29 18:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f4b8d2e6a1c9'
down_revision: Union[str, Sequence[str], None] = 'e9c3a5f1b7d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSONB = postgresql.JSONB()

OLD_KINDS = ('opening_balance', 'receipt', 'withdrawal', 'return', 'transfer_out', 'transfer_in',
             'count_adjustment', 'tracking_change', 'stock_count')
KINDS = (*OLD_KINDS, 'opening_reversal')
SIGN = (
    "(kind IN ('opening_balance', 'receipt', 'return', 'transfer_in') AND quantity > 0)"
    " OR (kind IN ({out}) AND quantity < 0)"
    " OR (kind IN ('count_adjustment', 'tracking_change', 'stock_count') AND quantity <> 0)"
)


def _replace_checks(kinds: tuple[str, ...], out: str) -> None:
    op.drop_constraint('ck_stock_movements_kind', 'stock_movements', type_='check')
    op.create_check_constraint('ck_stock_movements_kind', 'stock_movements',
                               "kind IN ({})".format(', '.join(f"'{kind}'" for kind in kinds)))
    op.drop_constraint('ck_stock_movements_quantity_sign', 'stock_movements', type_='check')
    op.create_check_constraint('ck_stock_movements_quantity_sign', 'stock_movements', SIGN.format(out=out))


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if existing & {'setup_import_runs', 'setup_import_changes'}:
        raise RuntimeError('One of the tables already exists; nothing was changed.')
    _replace_checks(KINDS, "'withdrawal', 'transfer_out', 'opening_reversal'")
    op.create_table(
        'setup_import_runs',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('tenant_id', sa.UUID(), nullable=False),
        sa.Column('entity', sa.String(length=20), nullable=False),
        sa.Column('system', sa.String(length=20), nullable=False),
        sa.Column('file_name', sa.String(length=255), nullable=False),
        sa.Column('file_size', sa.Integer(), nullable=False),
        sa.Column('file_sha256', sa.String(length=64), nullable=False),
        sa.Column('mapping', JSONB, nullable=False),
        sa.Column('counts', JSONB, nullable=False),
        sa.Column('control', JSONB, nullable=False),
        sa.Column('skipped', JSONB, nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('created_by', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('undone_by', sa.UUID(), nullable=True),
        sa.Column('undone_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("(status = 'done') = (undone_at IS NULL)", name='ck_setup_import_runs_undone'),
        sa.CheckConstraint("entity IN ('parts', 'customers', 'machines')", name='ck_setup_import_runs_entity'),
        sa.CheckConstraint("status IN ('done', 'partly_undone', 'undone')", name='ck_setup_import_runs_status'),
        sa.CheckConstraint("system IN ('pyramid', 'winbas', 'fortnox', 'other')", name='ck_setup_import_runs_system'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='fk_setup_import_runs_created_by_users'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_setup_import_runs_tenant_id_tenants'),
        sa.ForeignKeyConstraint(['undone_by'], ['users.id'], name='fk_setup_import_runs_undone_by_users'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('id', 'tenant_id', name='uq_setup_import_runs_id_tenant')
    )
    op.create_index('ix_setup_import_runs_tenant_created_at', 'setup_import_runs', ['tenant_id', 'created_at'], unique=False)
    op.create_index('ix_setup_import_runs_tenant_sha256', 'setup_import_runs', ['tenant_id', 'file_sha256'], unique=False)
    op.create_table(
        'setup_import_changes',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('tenant_id', sa.UUID(), nullable=False),
        sa.Column('run_id', sa.UUID(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('object_type', sa.String(length=10), nullable=False),
        sa.Column('object_id', sa.UUID(), nullable=False),
        sa.Column('label', sa.String(length=400), nullable=False),
        sa.Column('created', sa.Boolean(), nullable=False),
        sa.Column('fields', JSONB, nullable=False),
        sa.Column('outcome', sa.String(length=10), nullable=True),
        sa.Column('reason', sa.String(length=40), nullable=True),
        sa.CheckConstraint("object_type IN ('part', 'customer', 'machine', 'supplier', 'location', 'barcode', 'alias')", name='ck_setup_import_changes_object_type'),
        sa.CheckConstraint("outcome IS NULL OR outcome IN ('undone', 'zeroed', 'kept')", name='ck_setup_import_changes_outcome'),
        sa.ForeignKeyConstraint(['run_id', 'tenant_id'], ['setup_import_runs.id', 'setup_import_runs.tenant_id'], name='fk_setup_import_changes_run_same_tenant', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_setup_import_changes_tenant_id_tenants'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_setup_import_changes_run_id', 'setup_import_changes', ['run_id', 'position'], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    runs = bind.scalar(sa.text("SELECT count(*) FROM setup_import_runs"))
    reversals = bind.scalar(sa.text("SELECT count(*) FROM stock_movements WHERE kind = 'opening_reversal'"))
    if runs or reversals:
        raise RuntimeError(
            f'Downgrade refused: {runs} imports and {reversals} taken back opening balances would be lost. '
            'Nothing was changed.'
        )
    op.drop_index('ix_setup_import_changes_run_id', table_name='setup_import_changes')
    op.drop_table('setup_import_changes')
    op.drop_index('ix_setup_import_runs_tenant_sha256', table_name='setup_import_runs')
    op.drop_index('ix_setup_import_runs_tenant_created_at', table_name='setup_import_runs')
    op.drop_table('setup_import_runs')
    _replace_checks(OLD_KINDS, "'withdrawal', 'transfer_out'")
