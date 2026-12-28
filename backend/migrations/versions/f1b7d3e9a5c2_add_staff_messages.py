"""add staff messages (Meddelanden)

- staff_messages: a message to one person, or to everyone at the workshop.
- staff_message_reads: how far each user has read each thread.

Downgrade: refuses while there are messages.

Revision ID: f1b7d3e9a5c2
Revises: e8a4c2f6d1b9
Create Date: 2026-12-27 23:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f1b7d3e9a5c2'
down_revision: Union[str, Sequence[str], None] = 'e8a4c2f6d1b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)
TIME = sa.DateTime(timezone=True)


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if existing & {'staff_messages', 'staff_message_reads'}:
        raise RuntimeError('staff_messages or staff_message_reads already exists; nothing was changed.')
    op.create_table(
        'staff_messages',
        sa.Column('id', UUID, nullable=False),
        sa.Column('tenant_id', UUID, nullable=False),
        sa.Column('sender_id', UUID, nullable=False),
        sa.Column('recipient_id', UUID, nullable=True),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('created_at', TIME, nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_staff_messages_tenant_id_tenants'),
        sa.ForeignKeyConstraint(['sender_id'], ['users.id'], name='fk_staff_messages_sender_id_users'),
        sa.ForeignKeyConstraint(['recipient_id'], ['users.id'], name='fk_staff_messages_recipient_id_users'),
        sa.CheckConstraint("btrim(text) <> ''", name='ck_staff_messages_text'),
        sa.CheckConstraint('recipient_id IS NULL OR recipient_id <> sender_id', name='ck_staff_messages_recipient'),
    )
    op.create_index('ix_staff_messages_tenant_created', 'staff_messages', ['tenant_id', 'created_at'])
    op.create_table(
        'staff_message_reads',
        sa.Column('tenant_id', UUID, nullable=False),
        sa.Column('user_id', UUID, nullable=False),
        sa.Column('thread', sa.String(length=36), nullable=False),
        sa.Column('read_at', TIME, nullable=False),
        sa.PrimaryKeyConstraint('tenant_id', 'user_id', 'thread'),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_staff_message_reads_tenant_id_tenants'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_staff_message_reads_user_id_users'),
    )


def downgrade() -> None:
    messages = op.get_bind().scalar(sa.text('SELECT count(*) FROM staff_messages'))
    if messages:
        raise RuntimeError(f'There are {messages} messages between the staff. '
                           'Export and delete them before downgrading; nothing was changed.')
    op.drop_table('staff_message_reads')
    op.drop_table('staff_messages')
