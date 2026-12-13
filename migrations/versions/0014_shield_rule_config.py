"""Store optional local Night Guard hours and exact NGN threshold."""

import sqlalchemy as sa
from alembic import op

revision = "0014_shield_rule_config"
down_revision = "0013_shield_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("shield_settings", sa.Column("night_start_local", sa.Time(), nullable=True))
    op.add_column("shield_settings", sa.Column("night_end_local", sa.Time(), nullable=True))
    op.add_column(
        "shield_settings", sa.Column("large_threshold_ngn", sa.Numeric(18, 2), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("shield_settings", "large_threshold_ngn")
    op.drop_column("shield_settings", "night_end_local")
    op.drop_column("shield_settings", "night_start_local")
