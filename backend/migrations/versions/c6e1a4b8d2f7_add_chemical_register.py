"""add chemical register

- chemicals: the articles that are chemical products, and what a person has
  read about them in a safety data sheet.
- chemical_sheets: every safety data sheet that has been given, with its
  date and where it was fetched. The files are in STORAGE_DIR/chemical-sheets.

Downgrade: aborts while there is a chemical in the register, since the
register and the sheets' history would be lost.

Revision ID: c6e1a4b8d2f7
Revises: b5d9f2a7c4e1
Create Date: 2026-12-29 21:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c6e1a4b8d2f7'
down_revision: Union[str, Sequence[str], None] = 'b5d9f2a7c4e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('chemicals',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('part_id', sa.UUID(), nullable=False),
    sa.Column('manufacturer', sa.String(length=255), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('review_due', sa.Date(), nullable=True),
    sa.Column('pictograms', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('storage_info', sa.Text(), nullable=True),
    sa.Column('protective_equipment', sa.Text(), nullable=True),
    sa.Column('verified_sheet_id', sa.UUID(), nullable=True),
    sa.Column('verified_by', sa.UUID(), nullable=True),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("verified_sheet_id IS NOT NULL OR (pictograms = '[]'::jsonb AND storage_info IS NULL AND protective_equipment IS NULL)", name='ck_chemicals_safety_from_sheet'),
    sa.CheckConstraint('(verified_sheet_id IS NULL) = (verified_by IS NULL) AND (verified_sheet_id IS NULL) = (verified_at IS NULL)', name='ck_chemicals_verified'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='fk_chemicals_created_by_users'),
    sa.ForeignKeyConstraint(['part_id', 'tenant_id'], ['parts.id', 'parts.tenant_id'], name='fk_chemicals_part_same_tenant'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_chemicals_tenant_id_tenants'),
    sa.ForeignKeyConstraint(['verified_by'], ['users.id'], name='fk_chemicals_verified_by_users'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('id', 'tenant_id', name='uq_chemicals_id_tenant'),
    sa.UniqueConstraint('tenant_id', 'part_id', name='uq_chemicals_tenant_part')
    )
    op.create_table('chemical_sheets',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('chemical_id', sa.UUID(), nullable=False),
    sa.Column('version_date', sa.Date(), nullable=False),
    sa.Column('source', sa.String(length=300), nullable=False),
    sa.Column('file_name', sa.String(length=255), nullable=False),
    sa.Column('stored_name', sa.String(length=100), nullable=False),
    sa.Column('file_size', sa.Integer(), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('uploaded_by', sa.UUID(), nullable=False),
    sa.Column('uploaded_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("btrim(source) <> ''", name='ck_chemical_sheets_source'),
    sa.ForeignKeyConstraint(['chemical_id', 'tenant_id'], ['chemicals.id', 'chemicals.tenant_id'], name='fk_chemical_sheets_chemical_same_tenant'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_chemical_sheets_tenant_id_tenants'),
    sa.ForeignKeyConstraint(['uploaded_by'], ['users.id'], name='fk_chemical_sheets_uploaded_by_users'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('chemical_id', 'sha256', name='uq_chemical_sheets_chemical_file')
    )
    # The two tables point at each other.
    op.create_foreign_key('fk_chemicals_verified_sheet_id_chemical_sheets', 'chemicals', 'chemical_sheets',
                          ['verified_sheet_id'], ['id'])


def downgrade() -> None:
    if op.get_bind().execute(sa.text('SELECT EXISTS (SELECT 1 FROM chemicals)')).scalar():
        raise RuntimeError('There are chemicals in the register; nothing was changed.')
    op.drop_constraint('fk_chemicals_verified_sheet_id_chemical_sheets', 'chemicals', type_='foreignkey')
    op.drop_table('chemical_sheets')
    op.drop_table('chemicals')
