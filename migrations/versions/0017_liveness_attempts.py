"""Owner-scoped single-use passive liveness attempts."""

import sqlalchemy as sa
from alembic import op

revision = "0017_liveness_attempts"
down_revision = "0016_shield_settings_revision"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "liveness_attempts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(40)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'LIVE_LIKELY', 'SPOOF_LIKELY', 'INCONCLUSIVE')",
            name="ck_liveness_attempts_valid_status",
        ),
    )
    op.create_index("ix_liveness_attempts_owner_id", "liveness_attempts", ["owner_id"])


def downgrade() -> None:
    op.drop_index("ix_liveness_attempts_owner_id", table_name="liveness_attempts")
    op.drop_table("liveness_attempts")
