"""Thresholds per meter (meter_rules) and the holiday calendar (calendar_days)."""
from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('meter_rules',
    sa.Column('meter_id', sa.String(length=64), nullable=False),
    sa.Column('flatline_min_intervals', sa.Integer(), nullable=True),
    sa.Column('spike_ratio', sa.Float(), nullable=True),
    sa.Column('kwh_range_tolerance', sa.Float(), nullable=True),
    sa.Column('max_linear_intervals', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.String(length=64), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['meter_id'], ['meters.meter_id'], ),
    sa.PrimaryKeyConstraint('meter_id')
    )
    op.create_table('calendar_days',
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('day_off', sa.Boolean(), nullable=False),
    sa.Column('name', sa.String(length=64), nullable=False),
    sa.PrimaryKeyConstraint('day')
    )


def downgrade() -> None:
    raise NotImplementedError("restore the backup taken before the upgrade instead")
