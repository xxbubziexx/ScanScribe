"""add_reprocess_jobs_table

Revision ID: e5a1b3c79d20
Revises: d4f9a2b81c03
Create Date: 2026-12-24 18:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5a1b3c79d20'
down_revision: Union[str, Sequence[str], None] = 'd4f9a2b81c03'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: add persistent reprocess_jobs table for idle-priority reprocessing."""
    op.create_table(
        'reprocess_jobs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('log_entry_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='queued'),
        sa.Column('refresh_ner', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('requested_by', sa.String(length=100), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('previous_transcript', sa.Text(), nullable=True),
        sa.Column('previous_confidence', sa.Float(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['log_entry_id'], ['log_entries.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_reprocess_jobs_id', 'reprocess_jobs', ['id'], unique=False)
    op.create_index('ix_reprocess_jobs_log_entry_id', 'reprocess_jobs', ['log_entry_id'], unique=False)
    op.create_index('ix_reprocess_jobs_status', 'reprocess_jobs', ['status'], unique=False)
    op.create_index('idx_reprocess_jobs_status_created', 'reprocess_jobs', ['status', 'created_at'], unique=False)
    op.create_index('idx_reprocess_jobs_log_status', 'reprocess_jobs', ['log_entry_id', 'status'], unique=False)


def downgrade() -> None:
    """Downgrade schema: remove reprocess_jobs table and its indexes."""
    op.drop_index('idx_reprocess_jobs_log_status', table_name='reprocess_jobs')
    op.drop_index('idx_reprocess_jobs_status_created', table_name='reprocess_jobs')
    op.drop_index('ix_reprocess_jobs_status', table_name='reprocess_jobs')
    op.drop_index('ix_reprocess_jobs_log_entry_id', table_name='reprocess_jobs')
    op.drop_index('ix_reprocess_jobs_id', table_name='reprocess_jobs')
    op.drop_table('reprocess_jobs')
