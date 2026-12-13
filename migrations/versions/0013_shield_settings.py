"""Add owner-scoped durable Shield settings."""

import sqlalchemy as sa
from alembic import op

revision = "0013_shield_settings"
down_revision = "0012_operations_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shield_settings",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("night_guard_enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "large_transaction_enabled", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column("double_check_enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("location_guard_enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("scam_alert_enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("adaptive_enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE", name="fk_shield_settings_user_id_users"
        ),
        sa.PrimaryKeyConstraint("user_id", name="pk_shield_settings"),
    )


def downgrade() -> None:
    op.drop_table("shield_settings")
