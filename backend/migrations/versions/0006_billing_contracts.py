"""Taipower contract of each main meter (billing_contracts)."""
from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('billing_contracts',
    sa.Column('meter_id', sa.String(length=64), nullable=False),
    sa.Column('plan', sa.String(length=8), nullable=False),
    sa.Column('regular_kw', sa.Float(), nullable=False),
    sa.Column('semi_kw', sa.Float(), nullable=False),
    sa.Column('sat_kw', sa.Float(), nullable=False),
    sa.Column('offpeak_kw', sa.Float(), nullable=False),
    sa.Column('power_factor', sa.Float(), nullable=True),
    sa.Column('coefficient', sa.Float(), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['meter_id'], ['meters.meter_id'], ),
    sa.PrimaryKeyConstraint('meter_id')
    )


def downgrade() -> None:
    raise NotImplementedError("restore the backup taken before the upgrade instead")
