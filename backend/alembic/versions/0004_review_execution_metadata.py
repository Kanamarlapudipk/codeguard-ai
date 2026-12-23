"""add review execution metadata"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "reviews",
        sa.Column("execution_source", sa.String(length=32), nullable=False, server_default="mock"),
    )
    op.add_column("reviews", sa.Column("provider", sa.String(length=64)))
    op.add_column("reviews", sa.Column("model", sa.String(length=128)))
    op.add_column("reviews", sa.Column("duration_seconds", sa.Float()))
    op.add_column("reviews", sa.Column("token_usage", sa.Integer()))
    op.add_column("reviews", sa.Column("estimated_cost", sa.Float()))
    op.execute(
        """
        UPDATE reviews
        SET execution_source = 'mock-test',
            provider = 'mock',
            duration_seconds = NULL,
            token_usage = NULL
        WHERE author_id IN (
            SELECT id FROM users
            WHERE username LIKE 'worker-%' OR username LIKE 'api-%'
        )
        """
    )


def downgrade() -> None:
    op.drop_column("reviews", "estimated_cost")
    op.drop_column("reviews", "token_usage")
    op.drop_column("reviews", "duration_seconds")
    op.drop_column("reviews", "model")
    op.drop_column("reviews", "provider")
    op.drop_column("reviews", "execution_source")
