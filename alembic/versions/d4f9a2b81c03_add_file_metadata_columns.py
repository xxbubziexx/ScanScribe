"""add_file_metadata_columns

Revision ID: d4f9a2b81c03
Revises: c3e8f1a29b41
Create Date: 2026-12-05 18:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd4f9a2b81c03'
down_revision: Union[str, Sequence[str], None] = 'c3e8f1a29b41'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: add radio/system metadata columns and extra_metadata JSON on log_entries."""
    with op.batch_alter_table('log_entries', schema=None) as batch_op:
        batch_op.add_column(sa.Column('radio_id', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('radio_alias', sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column('system_name', sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column('tgid', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('frequency', sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column('extra_metadata', sa.Text(), nullable=True))
        batch_op.create_index('ix_log_entries_radio_id', ['radio_id'], unique=False)
        batch_op.create_index('ix_log_entries_system_name', ['system_name'], unique=False)
        batch_op.create_index('ix_log_entries_tgid', ['tgid'], unique=False)


def downgrade() -> None:
    """Downgrade schema: remove radio/system metadata columns and extra_metadata from log_entries."""
    with op.batch_alter_table('log_entries', schema=None) as batch_op:
        batch_op.drop_index('ix_log_entries_tgid')
        batch_op.drop_index('ix_log_entries_system_name')
        batch_op.drop_index('ix_log_entries_radio_id')
        batch_op.drop_column('extra_metadata')
        batch_op.drop_column('frequency')
        batch_op.drop_column('tgid')
        batch_op.drop_column('system_name')
        batch_op.drop_column('radio_alias')
        batch_op.drop_column('radio_id')
