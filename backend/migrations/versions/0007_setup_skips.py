"""Steps of the guided setup that a person decided to skip (setup_skips)."""
from alembic import op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('setup_skips',
    sa.Column('step', sa.String(length=16), nullable=False),
    sa.Column('actor_id', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('step')
    )


def downgrade() -> None:
    raise NotImplementedError("restore the backup taken before the upgrade instead")
