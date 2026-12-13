"""Persist transfer-bound Shield assessment and detail confirmation metadata."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0015_shield_challenges"
down_revision = "0014_shield_rule_config"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shield_challenges",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("recipient_id", sa.Uuid(), nullable=False),
        sa.Column("beneficiary_id", sa.Uuid(), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("transfer_digest", sa.String(64), nullable=False),
        sa.Column("settings_digest", sa.String(64), nullable=False),
        sa.Column("policy_version", sa.String(32), nullable=False),
        sa.Column("signals", postgresql.JSONB(), nullable=False),
        sa.Column(
            "decision", sa.String(32), server_default="VERIFICATION_UNAVAILABLE", nullable=False
        ),
        sa.Column("status", sa.String(16), server_default="PENDING", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'CONFIRMED', 'INVALIDATED', 'EXPIRED')",
            name="ck_shield_challenges_valid_status",
        ),
        sa.CheckConstraint(
            "decision = 'VERIFICATION_UNAVAILABLE'",
            name="ck_shield_challenges_valid_decision",
        ),
        sa.CheckConstraint("currency = 'NGN'", name="ck_shield_challenges_ngn_only"),
        sa.CheckConstraint("amount > 0", name="ck_shield_challenges_positive_amount"),
        sa.CheckConstraint(
            "length(transfer_digest) = 64", name="ck_shield_challenges_valid_transfer_digest"
        ),
        sa.CheckConstraint(
            "length(settings_digest) = 64", name="ck_shield_challenges_valid_settings_digest"
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["transfer_workflows.id"],
            ondelete="CASCADE",
            name="fk_shield_challenges_workflow_id_transfer_workflows",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_shield_challenges_owner_id_users",
        ),
        sa.ForeignKeyConstraint(
            ["recipient_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_shield_challenges_recipient_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_shield_challenges"),
    )
    op.create_index("ix_shield_challenges_workflow_id", "shield_challenges", ["workflow_id"])


def downgrade() -> None:
    op.drop_index("ix_shield_challenges_workflow_id", table_name="shield_challenges")
    op.drop_table("shield_challenges")
