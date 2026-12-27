"""add verification codes

verification_codes: one-time codes sent by e-mail, for choosing a new
password after forgetting it and for changing the sign-in address. Holds
only an HMAC of each code.

The table is new; no existing table changes. The preflight aborts if it
already exists.

Downgrade drops the table: codes that were sent but not used stop working.

Revision ID: a9d4f7c2e6b8
Revises: c5e8a2d7f3b1
Create Date: 2026-12-27 15:20:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a9d4f7c2e6b8'
down_revision: Union[str, Sequence[str], None] = 'c5e8a2d7f3b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if 'verification_codes' in sa.inspect(op.get_bind()).get_table_names():
        raise RuntimeError(
            "Preflight failed: table verification_codes already exists. Nothing was changed."
        )

    op.create_table(
        'verification_codes',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('purpose', sa.String(length=20), nullable=False),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=True),
        sa.Column('code_hash', sa.String(length=64), nullable=False),
        sa.Column('ip_address', sa.String(length=45), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "purpose IN ('password_reset', 'email_change')", name='ck_verification_codes_purpose',
        ),
        sa.ForeignKeyConstraint(
            ['user_id'], ['users.id'],
            name='fk_verification_codes_user_id_users', ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_verification_codes_email_created_at', 'verification_codes', ['email', 'created_at'])
    op.create_index('ix_verification_codes_user_id_created_at', 'verification_codes', ['user_id', 'created_at'])
    op.create_index('ix_verification_codes_ip_created_at', 'verification_codes', ['ip_address', 'created_at'])
    op.create_index('ix_verification_codes_created_at', 'verification_codes', ['created_at'])


def downgrade() -> None:
    op.drop_index('ix_verification_codes_created_at', table_name='verification_codes')
    op.drop_index('ix_verification_codes_ip_created_at', table_name='verification_codes')
    op.drop_index('ix_verification_codes_user_id_created_at', table_name='verification_codes')
    op.drop_index('ix_verification_codes_email_created_at', table_name='verification_codes')
    op.drop_table('verification_codes')
