"""add_modernbert_classification_columns

Revision ID: c3e8f1a29b41
Revises: b7d41c9e2a15
Create Date: 2026-12-05 17:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3e8f1a29b41'
down_revision: Union[str, Sequence[str], None] = 'b7d41c9e2a15'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: persist ModernBERT sequence classification, entity confidence, and char offsets."""
    with op.batch_alter_table('span_store', schema=None) as batch_op:
        batch_op.add_column(sa.Column('seq_label', sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column('seq_score', sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column('suppressed_by_noise', sa.Boolean(), nullable=False, server_default=sa.text('0'))
        )
        batch_op.create_index('ix_span_store_seq_label', ['seq_label'], unique=False)

    with op.batch_alter_table('entity_observations', schema=None) as batch_op:
        batch_op.add_column(sa.Column('confidence', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('start_char', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('end_char', sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema: remove ModernBERT sequence classification, entity confidence, and char offsets."""
    with op.batch_alter_table('entity_observations', schema=None) as batch_op:
        batch_op.drop_column('end_char')
        batch_op.drop_column('start_char')
        batch_op.drop_column('confidence')

    with op.batch_alter_table('span_store', schema=None) as batch_op:
        batch_op.drop_index('ix_span_store_seq_label')
        batch_op.drop_column('suppressed_by_noise')
        batch_op.drop_column('seq_score')
        batch_op.drop_column('seq_label')
