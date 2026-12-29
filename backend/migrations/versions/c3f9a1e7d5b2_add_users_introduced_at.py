"""remember who has been shown around the app

- users.introduced_at: when the user finished or skipped the introduction;
  NULL for someone new, who is greeted and offered to be shown around.
  Everyone who has already signed in is not new.

Preflight: aborts without changes if the column already exists.

Downgrade: drops the column. Everyone is then greeted by device again.

Revision ID: c3f9a1e7d5b2
Revises: a4c8e2b6d0f3
Create Date: 2026-12-29 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'c3f9a1e7d5b2'
down_revision: Union[str, Sequence[str], None] = 'a4c8e2b6d0f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if 'introduced_at' in {column['name'] for column in sa.inspect(op.get_bind()).get_columns('users')}:
        raise RuntimeError('users.introduced_at already exists; nothing was changed.')
    op.add_column('users', sa.Column('introduced_at', sa.DateTime(timezone=True), nullable=True))
    op.execute('UPDATE users SET introduced_at = now()'
               ' WHERE EXISTS (SELECT 1 FROM refresh_tokens t WHERE t.user_id = users.id)')


def downgrade() -> None:
    op.drop_column('users', 'introduced_at')
