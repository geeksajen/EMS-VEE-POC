"""Late data waiting for a decision (backfill_conflicts)."""
from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('backfill_conflicts',
    sa.Column('conflict_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('import_id', sa.String(length=36), nullable=False),
    sa.Column('meter_id', sa.String(length=64), nullable=False),
    sa.Column('metric_type', sa.String(length=32), nullable=False),
    sa.Column('time', sa.DateTime(timezone=True), nullable=False),
    sa.Column('current_value', sa.Float(), nullable=True),
    sa.Column('current_status', sa.String(length=24), nullable=False),
    sa.Column('incoming_value', sa.Float(), nullable=True),
    sa.Column('incoming_code', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('resolved_by', sa.String(length=64), nullable=True),
    sa.Column('comment', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['meter_id'], ['meters.meter_id'], ),
    sa.PrimaryKeyConstraint('conflict_id')
    )
    with op.batch_alter_table('backfill_conflicts', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_backfill_conflicts_status'), ['status'], unique=False)
        batch_op.create_index('ix_conflict_series_time', ['meter_id', 'metric_type', 'time'], unique=False)


def downgrade() -> None:
    raise NotImplementedError("restore the backup taken before the upgrade instead")
