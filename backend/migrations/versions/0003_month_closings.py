"""Closing a month with a second person's approval (month_closings)."""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

ACTIVE = sa.text("status IN ('SUBMITTED', 'LOCKED')")


def upgrade() -> None:
    op.create_table('month_closings',
    sa.Column('closing_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
    sa.Column('month', sa.String(length=7), nullable=False),
    sa.Column('start_time', sa.DateTime(timezone=True), nullable=False),
    sa.Column('end_time', sa.DateTime(timezone=True), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=True),
    sa.Column('snapshot', sa.JSON(), nullable=False),
    sa.Column('submitted_by', sa.String(length=64), nullable=False),
    sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('submitted_comment', sa.Text(), nullable=False),
    sa.Column('decided_by', sa.String(length=64), nullable=True),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('decided_comment', sa.Text(), nullable=True),
    sa.Column('reopened_by', sa.String(length=64), nullable=True),
    sa.Column('reopened_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('reopened_comment', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('closing_id')
    )
    op.create_index('ix_month_closings_month', 'month_closings', ['month'], unique=False)
    op.create_index('uq_month_closings_active', 'month_closings', ['month'], unique=True,
                    sqlite_where=ACTIVE, postgresql_where=ACTIVE)


def downgrade() -> None:
    raise NotImplementedError("restore the backup taken before the upgrade instead")
