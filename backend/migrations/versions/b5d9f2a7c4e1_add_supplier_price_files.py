"""add supplier price files

- parts: the supplier's smallest order, whether the supplier has
  discontinued the article and which number the supplier names instead.
- setup_import_runs: the list "prices" (a supplier's price file) and which
  supplier it came from.

Downgrade: aborts while a price file has been read in, or an article has
one of the new values, since they would be lost.

Revision ID: b5d9f2a7c4e1
Revises: a7c1e9d3f5b2
Create Date: 2026-12-29 20:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b5d9f2a7c4e1'
down_revision: Union[str, Sequence[str], None] = 'a7c1e9d3f5b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD = "entity IN ('parts', 'customers', 'machines')"
NEW = "entity IN ('parts', 'customers', 'machines', 'prices')"


def upgrade() -> None:
    op.add_column('parts', sa.Column('min_order_quantity', sa.Numeric(precision=12, scale=3), nullable=True))
    op.add_column('parts', sa.Column('discontinued', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('parts', sa.Column('replacement_number', sa.String(length=100), nullable=True))
    op.create_check_constraint('ck_parts_min_order_quantity', 'parts',
                               'min_order_quantity IS NULL OR min_order_quantity > 0')
    op.create_check_constraint(
        'ck_parts_replacement_number', 'parts',
        "replacement_number IS NULL OR (replacement_number = btrim(replacement_number) AND replacement_number <> '')")
    op.add_column('setup_import_runs', sa.Column('supplier_name', sa.String(length=255), nullable=True))
    op.drop_constraint('ck_setup_import_runs_entity', 'setup_import_runs', type_='check')
    op.create_check_constraint('ck_setup_import_runs_entity', 'setup_import_runs', NEW)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM setup_import_runs WHERE entity = 'prices')")):
        raise RuntimeError('Price files have been read in; their history would be lost. Nothing was changed.')
    if bind.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM parts WHERE discontinued OR min_order_quantity IS NOT NULL "
                           "OR replacement_number IS NOT NULL)")):
        raise RuntimeError('Articles have purchasing values that would be lost. Nothing was changed.')
    op.drop_constraint('ck_setup_import_runs_entity', 'setup_import_runs', type_='check')
    op.create_check_constraint('ck_setup_import_runs_entity', 'setup_import_runs', OLD)
    op.drop_column('setup_import_runs', 'supplier_name')
    op.drop_constraint('ck_parts_replacement_number', 'parts', type_='check')
    op.drop_constraint('ck_parts_min_order_quantity', 'parts', type_='check')
    op.drop_column('parts', 'replacement_number')
    op.drop_column('parts', 'discontinued')
    op.drop_column('parts', 'min_order_quantity')
