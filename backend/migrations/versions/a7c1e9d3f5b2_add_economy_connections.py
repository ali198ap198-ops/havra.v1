"""add economy connections

- economy_connections: the company's connection to Fortnox, with encrypted
  tokens.
- economy_invoices: the invoice bases sent there, one row per basis.
- economy_events: the history of the connection.

Preflight: aborts without changes if one of the tables already exists.

Downgrade: aborts while invoice bases have been sent, since they could then
be sent once more.

Revision ID: a7c1e9d3f5b2
Revises: f4b8d2e6a1c9
Create Date: 2026-12-29 19:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a7c1e9d3f5b2'
down_revision: Union[str, Sequence[str], None] = 'f4b8d2e6a1c9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if existing & {'economy_connections', 'economy_invoices', 'economy_events'}:
        raise RuntimeError('One of the tables already exists; nothing was changed.')
    op.create_table(
        'economy_connections',
        sa.Column('tenant_id', sa.UUID(), nullable=False),
        sa.Column('system', sa.String(length=20), nullable=False),
        sa.Column('pending_state', sa.String(length=64), nullable=True),
        sa.Column('pending_verifier', sa.Text(), nullable=True),
        sa.Column('pending_until', sa.DateTime(timezone=True), nullable=True),
        sa.Column('access_token', sa.Text(), nullable=True),
        sa.Column('refresh_token', sa.Text(), nullable=True),
        sa.Column('token_expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('company_name', sa.String(length=255), nullable=True),
        sa.Column('company_org_number', sa.String(length=30), nullable=True),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('connected_by', sa.UUID(), nullable=True),
        sa.Column('last_error', sa.String(length=20), nullable=True),
        sa.Column('last_error_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("system IN ('fortnox')", name='ck_economy_connections_system'),
        sa.CheckConstraint('(access_token IS NULL) = (refresh_token IS NULL)', name='ck_economy_connections_tokens'),
        sa.CheckConstraint('verified_at IS NULL OR access_token IS NOT NULL', name='ck_economy_connections_verified'),
        sa.ForeignKeyConstraint(['connected_by'], ['users.id'], name='fk_economy_connections_connected_by_users'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_economy_connections_tenant_id_tenants'),
        sa.PrimaryKeyConstraint('tenant_id', 'system')
    )
    op.create_table(
        'economy_events',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('tenant_id', sa.UUID(), nullable=False),
        sa.Column('system', sa.String(length=20), nullable=False),
        sa.Column('action', sa.String(length=30), nullable=False),
        sa.Column('error', sa.String(length=20), nullable=True),
        sa.Column('detail', sa.String(length=500), nullable=True),
        sa.Column('created_by', sa.UUID(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("system IN ('fortnox')", name='ck_economy_events_system'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='fk_economy_events_created_by_users'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_economy_events_tenant_id_tenants'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_economy_events_tenant_created_at', 'economy_events', ['tenant_id', 'created_at'], unique=False)
    op.create_table(
        'economy_invoices',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('tenant_id', sa.UUID(), nullable=False),
        sa.Column('system', sa.String(length=20), nullable=False),
        sa.Column('basis_id', sa.UUID(), nullable=False),
        sa.Column('order_number', sa.String(length=100), nullable=False),
        sa.Column('state', sa.String(length=15), nullable=False),
        sa.Column('number', sa.String(length=50), nullable=True),
        sa.Column('created_by', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("(state IN ('sending', 'uncertain')) = (number IS NULL)", name='ck_economy_invoices_number'),
        sa.CheckConstraint("state IN ('sending', 'uncertain', 'draft', 'booked', 'paid', 'cancelled')", name='ck_economy_invoices_state'),
        sa.CheckConstraint("system IN ('fortnox')", name='ck_economy_invoices_system'),
        sa.ForeignKeyConstraint(['basis_id', 'tenant_id'], ['invoice_bases.id', 'invoice_bases.tenant_id'], name='fk_economy_invoices_basis_same_tenant'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='fk_economy_invoices_created_by_users'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_economy_invoices_tenant_id_tenants'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('basis_id', name='uq_economy_invoices_basis_id')
    )
    op.create_index('ix_economy_invoices_tenant_created_at', 'economy_invoices', ['tenant_id', 'created_at'], unique=False)


def downgrade() -> None:
    sent = op.get_bind().scalar(sa.text('SELECT count(*) FROM economy_invoices'))
    if sent:
        raise RuntimeError(f'Downgrade refused: {sent} invoice bases have been sent. Nothing was changed.')
    op.drop_index('ix_economy_invoices_tenant_created_at', table_name='economy_invoices')
    op.drop_table('economy_invoices')
    op.drop_index('ix_economy_events_tenant_created_at', table_name='economy_events')
    op.drop_table('economy_events')
    op.drop_table('economy_connections')
