"""add corrected work session times

A work session's start and stop can be corrected until its order is
invoiced. The first correction keeps the clock's own times:

- work_sessions.original_started_at, original_ended_at
- work_sessions.adjusted_at, adjusted_by: the last correction

All four stay NULL on existing rows, which nobody has corrected.

Downgrade: drops the columns. The corrected times stay the session's times,
and the audit log keeps what they were.

Revision ID: b3e7d1f5a9c2
Revises: a9d4f7c2e6b8
Create Date: 2026-12-27 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'b3e7d1f5a9c2'
down_revision: Union[str, Sequence[str], None] = 'a9d4f7c2e6b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for column in ('original_started_at', 'original_ended_at', 'adjusted_at'):
        op.add_column('work_sessions', sa.Column(column, sa.DateTime(timezone=True), nullable=True))
    op.add_column('work_sessions', sa.Column('adjusted_by', postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key('fk_work_sessions_adjusted_by_users', 'work_sessions', 'users', ['adjusted_by'], ['id'])
    op.create_check_constraint(
        'ck_work_sessions_adjusted', 'work_sessions',
        "(adjusted_at IS NULL) = (adjusted_by IS NULL)"
        " AND (adjusted_at IS NULL) = (original_started_at IS NULL)"
        " AND (original_ended_at IS NULL OR original_started_at IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint('ck_work_sessions_adjusted', 'work_sessions', type_='check')
    op.drop_constraint('fk_work_sessions_adjusted_by_users', 'work_sessions', type_='foreignkey')
    for column in ('adjusted_by', 'adjusted_at', 'original_ended_at', 'original_started_at'):
        op.drop_column('work_sessions', column)
