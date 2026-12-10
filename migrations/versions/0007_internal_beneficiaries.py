"""Owner-scoped internal recipient references."""

import sqlalchemy as sa
from alembic import op

revision = "0007_internal_beneficiaries"
down_revision = "0006_core_onboarding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "beneficiaries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(), nullable=False),
        sa.Column("recipient_user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("owner_user_id <> recipient_user_id", name="ck_beneficiaries_not_self"),
        sa.ForeignKeyConstraint(
            ["owner_user_id"], ["users.id"], ondelete="CASCADE", name="fk_beneficiaries_owner_user"
        ),
        sa.ForeignKeyConstraint(
            ["recipient_user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_beneficiaries_recipient_user",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_user_id", "recipient_user_id", name="uq_beneficiaries_owner_recipient"
        ),
    )
    op.create_index("ix_beneficiaries_recipient_user_id", "beneficiaries", ["recipient_user_id"])


def downgrade() -> None:
    op.drop_index("ix_beneficiaries_recipient_user_id", table_name="beneficiaries")
    op.drop_table("beneficiaries")
