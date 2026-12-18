"""Optional owner-scoped celebration preferences and birthday month/day."""

import sqlalchemy as sa
from alembic import op

revision = "0018_celebration_preferences"
down_revision = "0017_liveness_attempts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "celebration_preferences",
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("events", sa.JSON(), nullable=False),
        sa.Column("onboarding_completed", sa.Boolean(), nullable=False),
        sa.Column("birthday_month", sa.Integer()),
        sa.Column("birthday_day", sa.Integer()),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "birthday_month BETWEEN 1 AND 12",
            name="ck_celebration_preferences_birthday_month_range",
        ),
        sa.CheckConstraint(
            "birthday_day BETWEEN 1 AND 31", name="ck_celebration_preferences_birthday_day_range"
        ),
        sa.CheckConstraint(
            "(birthday_month IS NULL) = (birthday_day IS NULL)",
            name="ck_celebration_preferences_birthday_parts_together",
        ),
    )


def downgrade() -> None:
    op.drop_table("celebration_preferences")
