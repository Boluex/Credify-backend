"""Give every Shield settings change a monotonic revision."""

import sqlalchemy as sa
from alembic import op

revision = "0016_shield_settings_revision"
down_revision = "0015_shield_challenges"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "shield_settings", sa.Column("revision", sa.Integer(), server_default="1", nullable=False)
    )
    op.create_check_constraint(
        "ck_shield_settings_positive_revision", "shield_settings", "revision >= 1"
    )


def downgrade() -> None:
    op.drop_constraint("ck_shield_settings_positive_revision", "shield_settings", type_="check")
    op.drop_column("shield_settings", "revision")
